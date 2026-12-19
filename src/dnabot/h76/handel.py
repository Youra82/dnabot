# src/dnabot/h76/handel.py
"""
dnabot H76 -- Live-Handel (Echtgeld und Papier-Zwilling, dieselbe Logik, dieselbe Simulation).

Ein Lauf (master_runner, alle 5 Minuten kurz nach dem 5m-Kerzenschluss):
  1. Kerzen aktualisieren (daten.py), H76-Simulation rechnen (system.py) -- die Simulation IST das Regelwerk: sie
     liefert je Unterkonto die gebuchten Trades mit Menge, Stopp, Panzer-Zeitpunkt und Ausstieg.
  2. abgleichen(): die Boerse folgt der Buchung.
       neuer gebuchter Trade (hoechstens MAX_VERSPAETUNG nach dem Einstiegszeitpunkt) -> Market-Order mit genau der
         gebuchten Menge, danach eigener Stopp (reduceOnly-Trigger ueber genau diese Menge, Ausloesung auf den letzten
         Kurs wie die Kerzen der Simulation);
       Panzer erreicht -> Stopp dieses Trades auf den Einstieg der Simulation;
       Genom-Ausstieg faellig -> genau diese Menge per Market schliessen, Stopp storniert;
       Stopp an der Boerse ausgeloest -> Trade zu (die Simulation sieht es mit der naechsten 5m-Kerze).
  Mehrere Trades desselben Coins und derselben Seite (verschiedene Unterkonten) liegen an der Boerse in EINER Position
  (Hedge-Modus, Cross-Margin): jeder Trade hat seinen eigenen Stopp ueber seine Menge.
Tracker: artifacts/h76/tracker(_zwilling).json -- welcher gebuchte Trade an der Boerse offen ist (Stopp-Order, Fill).
"""
import json
import logging
import os
import time

import numpy as np
import pandas as pd

from dnabot.h76 import regeln as R

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
STAND_DIR = os.path.join(PROJECT_ROOT, 'artifacts', 'h76')
MAX_VERSPAETUNG = pd.Timedelta(minutes=10)     # spaeter nach dem Einstiegszeitpunkt der Simulation kein Einstieg mehr
HEBEL_BOERSE = 20                              # Cross-Margin-Hebel je Symbol (>= jeder Trade-Hebel der Simulation)
MARGIN = 'cross'
TRIGGER = {'triggerType': 'fill_price'}        # Stopp loest auf den letzten Kurs aus (wie die 5m-Kerzen)
TOL = 1e-9
log = logging.getLogger(__name__)


# ------------------------------------------------------------------ Speicher
def _pfad(name, zwilling):
    return os.path.join(STAND_DIR, f"{name}{'_zwilling' if zwilling else ''}.json")


def lesen(name, zwilling, leer):
    try:
        with open(_pfad(name, zwilling), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return leer


def schreiben(name, zwilling, daten):
    p = _pfad(name, zwilling)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(daten, f, indent=1, ensure_ascii=False, default=str)
    os.replace(tmp, p)


def trade_id(x) -> str:
    return f"{x['coin']}|{x['tf']}|{pd.Timestamp(x['t_in']):%Y-%m-%dT%H:%M:%S}"


def _tg(tg, msg):
    if tg and tg.get('bot_token') and tg.get('chat_id'):
        try:
            from dnabot.utils.telegram import send_message
            send_message(tg.get('bot_token'), tg.get('chat_id'), msg)
        except Exception as e:                                   # Telegram darf nie den Handel stoppen
            log.warning(f'Telegram: {e}')


def _seite_txt(s):
    return 'long' if s > 0 else 'short'


# ------------------------------------------------------------------ Konto-Einstellungen
def konto_einstellungen(settings: dict, zwilling: bool) -> dict:
    """Kontostart, Startkapital und Einzahlungen der Buchung (Echtgeld: h76, Zwilling: echtgeld.papier_startkapital)."""
    h = settings.get('h76') if isinstance(settings.get('h76'), dict) else {}
    if not h.get('start'):
        raise ValueError('settings.json: h76.start fehlt (Kontostart der H76-Buchung)')
    if zwilling:
        eg = settings.get('echtgeld') if isinstance(settings.get('echtgeld'), dict) else {}
        kap = eg.get('papier_startkapital')
        ez = h.get('einzahlungen_zwilling') or []
    else:
        kap = h.get('startkapital')
        ez = h.get('einzahlungen') or []
    if kap is None or float(kap) <= 0:
        raise ValueError(f"settings.json: Startkapital fuer {'Zwilling' if zwilling else 'Echtgeld'} fehlt")
    return dict(start=pd.Timestamp(h['start']).tz_convert('UTC') if pd.Timestamp(h['start']).tzinfo
                else pd.Timestamp(h['start'], tz='UTC'), startkapital=float(kap),
                einzahlungen=[(pd.Timestamp(a), float(b)) for a, b in ez])


def gebucht(buchungen: dict) -> pd.DataFrame:
    teile = [b for b in buchungen.values() if len(b)]
    if not teile:
        return pd.DataFrame()
    b = pd.concat(teile, ignore_index=True).sort_values(['t_in', 'tf'], kind='stable').reset_index(drop=True)
    b['id'] = [trade_id(x) for _, x in b.iterrows()]
    return b


def soll_stopp(x) -> float:
    """Stopp der Simulation zum jetzigen Stand: nach dem Panzer der Einstieg (Fill der Simulation), sonst der Stopp."""
    return float(x.fill) if pd.notna(x.tbe) else float(x.sl)


# ------------------------------------------------------------------ Boerse lesen
def _positionen(ex) -> dict:
    """{(coin, 'long'|'short'): (menge, position)} -- wirft bei API-Fehler (dann kein Abgleich in diesem Lauf)."""
    out = {}
    for p in ex.fetch_all_positions():
        menge = abs(float(p.get('contracts') or 0))
        if menge <= TOL:
            continue
        out[(R.coin_von(p['symbol']), p.get('side'))] = (menge, p)
    return out


def _trigger_ids(ex, symbole) -> dict:
    """{symbol: set(offene Trigger-Order-IDs)} -- wirft bei API-Fehler."""
    return {s: {str(o['id']) for o in ex.fetch_open_trigger_orders_streng(s)} for s in symbole}


# ------------------------------------------------------------------ Abgleich
def abgleichen(ex, buch: pd.DataFrame, jetzt: pd.Timestamp, tg: dict, zwilling=False, einstiege_erlaubt=True,
               kontrakte=None) -> dict:
    """Boerse folgt der Buchung. -> Zusammenfassung (fuer Log/Stand)."""
    name = 'dnabot H76' + (' Zwilling' if zwilling else '')
    tr = lesen('tracker', zwilling, {'trades': {}})
    T = tr.setdefault('trades', {})
    pos = _positionen(ex)
    symbole = sorted({R.symbol(t['coin']) for t in T.values() if t.get('status') == 'offen'})
    trig = _trigger_ids(ex, symbole)
    erg = dict(eroeffnet=0, geschlossen=0, panzer=0, verpasst=0, warnungen=[])
    sim = {x.id: x for _, x in buch.iterrows()} if len(buch) else {}

    # --- 1. Stopps, die an der Boerse ausgeloest haben (Order weg, Position kleiner)
    _ausgeloeste_stopps(T, pos, trig, sim, tg, name, erg)

    # --- 2. Ausstiege und Panzer offener Trades
    for i in [i for i, t in T.items() if t.get('status') == 'offen']:
        t = T[i]
        x = sim.get(i)
        if x is None:
            _schliessen(ex, t, 'nicht mehr gebucht', tg, name, erg)
            erg['warnungen'].append(f"{i}: offen an der Boerse, aber nicht mehr in der Buchung -> geschlossen")
            continue
        if x.art in ('Konsens', 'faellig'):
            _schliessen(ex, t, 'Genom gekippt', tg, name, erg, x)
        elif x.art in ('SL', 'Liquidation'):
            _schliessen(ex, t, 'Stopp laut Simulation (Boerse hatte nicht ausgeloest)', tg, name, erg, x)
            erg['warnungen'].append(f"{i}: Simulation sah den Stopp, die Boerse nicht -> per Market geschlossen")
        else:
            soll = soll_stopp(x)
            if not t.get('sl_id') or abs(soll - float(t['stopp'])) > abs(soll) * 1e-9:
                _stopp_versetzen(ex, t, soll, x, tg, name, erg)

    # --- 3. Neue Einstiege
    for i, x in sim.items():
        if i in T or x.art != 'offen':
            if i not in T and x.art != 'offen' and x.t_in >= jetzt - pd.Timedelta(days=2):
                T[i] = _eintrag(x, status='verpasst', grund=f'Simulation schon {x.art} beim ersten Sehen')
                erg['verpasst'] += 1
            continue
        if jetzt - x.t_in > MAX_VERSPAETUNG:
            T[i] = _eintrag(x, status='verpasst', grund=f'zu spaet gesehen ({(jetzt - x.t_in).total_seconds() / 60:.0f} min)')
            erg['verpasst'] += 1
            erg['warnungen'].append(f"{i}: Einstieg verpasst (zu spaet)")
            _tg(tg, f"⚠️ {name}: Einstieg {x.coin} {x.tf} {_seite_txt(x.seite)} verpasst "
                    f"({(jetzt - x.t_in).total_seconds() / 60:.0f} min nach dem Signal).")
            continue
        if not einstiege_erlaubt:
            continue                                     # Daten unvollstaendig -> naechster Lauf (innerhalb der Frist)
        T[i] = _einstieg(ex, x, pos, tg, name, erg, kontrakte)
    tr['aktualisiert'] = jetzt.isoformat()
    schreiben('tracker', zwilling, tr)
    _mengen_pruefen(T, _positionen(ex), erg, name, tg, zwilling)
    return erg


def _eintrag(x, **kw):
    d = dict(coin=x.coin, tf=x.tf, seite=int(x.seite), t_in=pd.Timestamp(x.t_in).isoformat(), menge=float(x.menge),
             sl=float(x.sl), fill_sim=float(x.fill), risiko=float(x.risiko_ist), notional=float(x.notional),
             hebel_sim=int(x.heb_t), N=bool(x.N), W=bool(x.W))
    d.update(kw)
    return d


def _ausgeloeste_stopps(T, pos, trig, sim, tg, name, erg):
    """Fehlt die Stopp-Order eines offenen Trades: Position kleiner um seine Menge -> ausgeloest (zu);
    Position unveraendert -> Order verschwunden, wird in _stopp_versetzen neu gesetzt."""
    je_pos = {}
    for i, t in T.items():
        if t.get('status') == 'offen':
            je_pos.setdefault((t['coin'], _seite_txt(t['seite'])), []).append(i)
    for key, ids in je_pos.items():
        ist = pos.get(key, (0.0, None))[0]
        soll = sum(T[i]['menge'] for i in ids)
        fehlt = [i for i in ids if str(T[i].get('sl_id')) not in trig.get(R.symbol(key[0]), set())]
        defizit = soll - ist
        # die Trades, deren Stopp am naechsten am Kurs lag, zuerst als ausgeloest werten
        fehlt.sort(key=lambda i: -T[i]['stopp'] * T[i]['seite'])
        for i in fehlt:
            t = T[i]
            if defizit > t['menge'] * 0.5:
                t.update(status='zu', grund='Stopp (Boerse)', zu=pd.Timestamp.now(tz='UTC').isoformat())
                defizit -= t['menge']
                erg['geschlossen'] += 1
                x = sim.get(i)
                art = 'Panzer (Einstieg)' if pd.notna(getattr(x, 'tbe', None)) else 'Stopp'
                log.info(f"{name} {i}: {art} an der Boerse ausgeloest @ {t['stopp']:.6g}")
                _tg(tg, f"🛑 {name}: {t['coin']} {t['tf']} {_seite_txt(t['seite']).upper()} -- {art} ausgeloest "
                        f"@ {t['stopp']:.6g} (Menge {t['menge']:g})")
            else:
                t['sl_id'] = None                         # Order fehlt, Position da -> neu setzen
    return erg


def _stopp_setzen(ex, t, preis):
    sym = R.symbol(t['coin'])
    o = ex.place_trigger_market_order(sym, 'sell' if t['seite'] > 0 else 'buy', t['menge'], preis, reduce=True,
                                      params=dict(TRIGGER))
    return str(o['id']) if o else None


def _stopp_versetzen(ex, t, soll, x, tg, name, erg):
    sym = R.symbol(t['coin'])
    panzer = pd.notna(x.tbe) and abs(soll - float(x.fill)) <= abs(soll) * 1e-9
    try:
        kurs = float(ex.fetch_ticker(sym)['last'])
    except Exception:
        kurs = None
    if kurs is not None and (kurs - soll) * t['seite'] <= 0:      # Kurs schon jenseits des neuen Stopps
        _schliessen(ex, t, 'Stopp-Kurs schon erreicht', tg, name, erg, x)
        return
    alt = t.get('sl_id')
    try:
        neu = _stopp_setzen(ex, t, soll)
    except Exception as e:
        log.error(f"{name} {t['coin']} {t['tf']}: neuer Stopp nicht gesetzt ({e}) -- alter bleibt")
        erg['warnungen'].append(f"{t['coin']} {t['tf']}: Stopp nicht versetzt: {e}")
        return
    if alt:
        try:
            ex.cancel_trigger_order(alt, sym)
        except Exception as e:
            log.warning(f"{name} {t['coin']} {t['tf']}: alter Stopp {alt} nicht storniert: {e}")
    t.update(sl_id=neu, stopp=soll)
    if panzer and not t.get('panzer'):
        t['panzer'] = pd.Timestamp(x.tbe).isoformat()
        erg['panzer'] += 1
        log.info(f"{name} {t['coin']} {t['tf']}: Panzer -> Stopp auf Einstieg {soll:.6g}")
        _tg(tg, f"🛡️ {name}: {t['coin']} {t['tf']} {_seite_txt(t['seite']).upper()} -- Panzer: Stopp auf Einstieg "
                f"{soll:.6g} (Risiko 0)")
    elif not panzer:
        log.info(f"{name} {t['coin']} {t['tf']}: Stopp neu gesetzt @ {soll:.6g}")


def _schliessen(ex, t, grund, tg, name, erg, x=None):
    sym = R.symbol(t['coin'])
    if t.get('sl_id'):
        try:
            ex.cancel_trigger_order(t['sl_id'], sym)
        except Exception as e:
            log.warning(f"{name} {t['coin']} {t['tf']}: Stopp {t['sl_id']} nicht storniert: {e}")
    try:
        o = ex.place_market_order(sym, 'sell' if t['seite'] > 0 else 'buy', t['menge'], reduce=True, margin_mode=MARGIN)
    except Exception as e:
        log.error(f"{name} {t['coin']} {t['tf']}: Schliessen fehlgeschlagen: {e}")
        _tg(tg, f"🚨 {name}: {t['coin']} {t['tf']} liess sich nicht schliessen ({grund}): {e}")
        erg['warnungen'].append(f"{t['coin']} {t['tf']}: Schliessen fehlgeschlagen: {e}")
        return
    px = float((o or {}).get('average') or 0) or None
    t.update(status='zu', grund=grund, zu=pd.Timestamp.now(tz='UTC').isoformat(), exit_ist=px)
    erg['geschlossen'] += 1
    sim_txt = ''
    if x is not None and pd.notna(getattr(x, 'pnl', np.nan)):
        sim_txt = f" | Simulation {x.pnl:+.2f} USDT"
    log.info(f"{name} {t['coin']} {t['tf']}: geschlossen ({grund}) @ {px}{sim_txt}")
    _tg(tg, f"✅ {name}: {t['coin']} {t['tf']} {_seite_txt(t['seite']).upper()} geschlossen -- {grund}\n"
            f"Einstieg {t.get('fill_ist') or t['fill_sim']:.6g} | Ausstieg {px if px else '?'}{sim_txt}")


def _einstieg(ex, x, pos, tg, name, erg, kontrakte):
    sym, seite = R.symbol(x.coin), int(x.seite)
    titel = f"{x.coin} {x.tf} {_seite_txt(seite)}"
    # Eine isolierte Position (nicht H76, z. B. aus der alten Strategie) auf DIESEM Symbol -- egal welche Seite --
    # verhindert Cross-Margin (Bitget stellt den Modus nur ohne Positionen um) -> kein Einstieg, Position bleibt unberuehrt.
    fremd = [p for (c, _s), (_m, p) in pos.items()
             if c == x.coin and str(p.get('marginMode', MARGIN)).lower() not in ('cross', 'crossed')]
    if fremd:
        seiten = ', '.join(sorted(str(p.get('side')) for p in fremd))
        log.error(f"{name} {titel}: isolierte Fremdposition ({seiten}) auf {sym} -- kein Einstieg")
        _tg(tg, f"⚠️ {name} {titel}: isolierte Position ({seiten}, nicht H76) auf {sym} blockiert den Einstieg "
                f"(Cross-Margin nicht moeglich). Die Position wird nicht angefasst.")
        erg['warnungen'].append(f"{titel}: isolierte Fremdposition")
        return _eintrag(x, status='fehlgeschlagen', grund='isolierte Fremdposition')
    max_h = int((kontrakte or {}).get(x.coin, {}).get('max_hebel', HEBEL_BOERSE))
    hebel = min(HEBEL_BOERSE, max_h)
    ex.set_margin_mode(sym, MARGIN)
    ex.set_leverage(sym, hebel, MARGIN)
    try:
        o = ex.place_market_order(sym, 'buy' if seite > 0 else 'sell', float(x.menge), margin_mode=MARGIN)
    except Exception as e:
        log.error(f"{name} {titel}: Einstieg fehlgeschlagen: {e}")
        _tg(tg, f"❌ {name} {titel}: Einstieg fehlgeschlagen: {e}")
        erg['warnungen'].append(f"{titel}: Einstieg fehlgeschlagen: {e}")
        return _eintrag(x, status='fehlgeschlagen', grund=str(e)[:200])
    fill = _fill(ex, o, sym) or float(x.fill)
    t = _eintrag(x, status='offen', fill_ist=fill, eroeffnet=pd.Timestamp.now(tz='UTC').isoformat(), stopp=float(x.sl),
                 sl_id=None, order_id=str((o or {}).get('id')), hebel_boerse=hebel)
    try:
        t['sl_id'] = _stopp_setzen(ex, t, float(x.sl))
    except Exception as e:
        log.critical(f"{name} {titel}: Stopp nicht gesetzt ({e}) -> Teilposition wird geschlossen")
        _schliessen(ex, t, f'Stopp liess sich nicht setzen: {e}', tg, name, erg)
        return t
    erg['eroeffnet'] += 1
    sl_p = abs(fill - x.sl) / fill * 100
    gene = '+'.join(n for n, v in (('N', x.N), ('W', x.W)) if v) or '-'
    log.info(f"{name} {titel}: eroeffnet {x.menge:g} @ {fill:.6g} (Sim {x.fill:.6g}) | Stopp {x.sl:.6g} | "
             f"Risiko {x.risiko_ist:g} % | Gene {gene} | Unterkonto {x.konto_vor:.2f}")
    _tg(tg, f"🚀 {name} {'🟢 LONG' if seite > 0 else '🔴 SHORT'} {x.coin} ({x.tf})\n"
            f"Einstieg {fill:.6g} | Stopp {x.sl:.6g} (-{sl_p:.2f} %) | Panzer ab "
            f"{x.fill + seite * R.PANZER_R * abs(x.fill - x.sl):.6g}\n"
            f"Menge {x.menge:g} ({x.notional:.2f} USDT) | Risiko {x.risiko_ist:g} % von {x.konto_vor:.2f} USDT "
            f"(Unterkonto {x.tf}) | Gene {gene}, Gedaechtnis aktiv\n"
            f"Ausstieg: Genom {x.coin} {'<= -2' if seite > 0 else '>= +2'}" + (' (Pool gespalten: erst ±4)' if x.gv else ''))
    return t


def _fill(ex, o, sym):
    try:
        if o and o.get('average'):
            return float(o['average'])
        if o and o.get('id'):
            time.sleep(1.0)
            f = ex.exchange.fetch_order(o['id'], sym) if hasattr(ex, 'exchange') and not getattr(ex, 'papier', False) else None
            if f and f.get('average'):
                return float(f['average'])
    except Exception as e:
        log.warning(f'Fill {sym} nicht abrufbar: {e}')
    return None


def _mengen_pruefen(T, pos, erg, name, tg, zwilling):
    """Boersenposition je Coin/Seite == Summe der offenen Trades? Abweichungen nur melden (einmal je Zustand)."""
    soll = {}
    for t in T.values():
        if t.get('status') == 'offen':
            k = (t['coin'], _seite_txt(t['seite']))
            soll[k] = soll.get(k, 0.0) + t['menge']
    bad = []
    for k in set(soll) | set(pos):
        a, b = soll.get(k, 0.0), pos.get(k, (0.0, None))[0]
        if abs(a - b) > max(a, b) * 1e-6 + TOL:
            bad.append(f"{k[0]} {k[1]}: Boerse {b:g}, H76 {a:g}")
    if bad:
        erg['warnungen'] += bad
        z = lesen('stand', zwilling, {}).get('letzter_lauf') or {}        # stand_schreiben legt erg dort ab
        if sorted(bad) != sorted(z.get('mengen_gemeldet', [])):
            log.warning(f"{name}: Mengen weichen ab: {'; '.join(bad)}")
            _tg(tg, f"⚠️ {name}: Positionsmengen weichen ab (nicht von H76: wird nicht angefasst):\n" + '\n'.join(bad))
        erg['mengen_gemeldet'] = sorted(bad)
    else:
        erg['mengen_gemeldet'] = []


# ------------------------------------------------------------------ Stand fuer Cockpit/Tagesabgleich
def stand_schreiben(zwilling, sim_b, kv, erg, jetzt, daten_bis):
    b = gebucht(sim_b)
    offen = b[b.art.isin(['offen', 'faellig'])] if len(b) else b
    z = dict(aktualisiert=jetzt.isoformat(), daten_bis=str(daten_bis),
             konto_sim=round(float(kv['gesamt'].iloc[-1]), 4),
             unterkonten={tf: round(float(s.iloc[-1]), 4) for tf, s in kv['kurven'].items()},
             offene_trades=[dict(id=x.id, coin=x.coin, tf=x.tf, seite=_seite_txt(x.seite), menge=x.menge,
                                 fill=x.fill, stopp=soll_stopp(x), panzer=pd.notna(x.tbe), art=x.art)
                            for _, x in offen.iterrows()],
             trades_gebucht=int(len(b)), letzter_lauf=erg)
    schreiben('stand', zwilling, z)
    return z
