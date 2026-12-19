#!/usr/bin/env python3
"""
daily_live_vs_backtest_check.py  (dnabot H76)

Einmal taeglich (UTC-Stunde aus settings.json "live_vs_backtest_check_settings": {"send_hour": ...}, vom Zeitplaner
verteilt) Trade fuer Trade: jede Buchung der H76-Simulation (src/dnabot/h76/system.py -- dieselbe Funktion, nach der
live gehandelt wird) der letzten N Tage gegen die Ausfuehrung an der Boerse (Tracker artifacts/h76/tracker.json):
  - eroeffnet / verpasst / fehlgeschlagen, Einstiegsschlupf gegen den Fill der Simulation
  - Ausstieg: Grund Boerse gegen Art der Simulation (Genom, Stopp, Panzer)
  - Kontowert Boerse gegen Simulation (realisiert + offene Trades zum letzten Kurs)
Dasselbe fuer den Papier-Zwilling. Ergebnis per Telegram und als artifacts/h76/berichte/tagesabgleich_latest.json.

Aufruf:
  python3 daily_live_vs_backtest_check.py                  # normale Pruefung (faellig?)
  python3 daily_live_vs_backtest_check.py --force          # sofort, nur Ausgabe
  python3 daily_live_vs_backtest_check.py --force --send   # sofort, mit Telegram
"""
import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(PROJECT_ROOT, 'src'))

try:
    sys.stdout.reconfigure(encoding='utf-8')
except (AttributeError, ValueError):
    pass

import numpy as np
import pandas as pd

LOG_DIR = os.path.join(PROJECT_ROOT, 'logs')
SETTINGS_FILE = os.path.join(PROJECT_ROOT, 'settings.json')
SECRET_FILE = os.path.join(PROJECT_ROOT, 'secret.json')
LAST_RUN_FILE = os.path.join(PROJECT_ROOT, 'artifacts', 'h76', '.last_live_vs_backtest_check')
REPORT_DIR = os.path.join(PROJECT_ROOT, 'artifacts', 'h76', 'berichte')
DEFAULT_SETTINGS = {'enabled': True, 'rolling_window_days': 7, 'send_hour': 6}
SCHLUPF_WARN_BP = 30          # Einstiegsschlupf ueber 0,30 % gegen die Simulation wird markiert


def _log(msg):
    os.makedirs(LOG_DIR, exist_ok=True)
    with open(os.path.join(LOG_DIR, 'daily_live_vs_backtest_check.log'), 'a', encoding='utf-8') as f:
        f.write(f"{datetime.now(timezone.utc).isoformat()} LIVE-VS-BACKTEST {msg}\n")


def _settings_roh():
    with open(SETTINGS_FILE, encoding='utf-8') as f:
        return json.load(f)


def einstellungen(s=None):
    s = s if s is not None else _settings_roh()
    return {**DEFAULT_SETTINGS, **(s.get('live_vs_backtest_check_settings') or {})}


def faellig(jetzt=None) -> bool:
    cfg = einstellungen()
    jetzt = jetzt or datetime.now(timezone.utc)
    if not cfg['enabled'] or jetzt.hour < int(cfg['send_hour']):
        return False
    if os.path.exists(LAST_RUN_FILE):
        with open(LAST_RUN_FILE) as f:
            if f.read().strip() == jetzt.strftime('%Y-%m-%d'):
                return False
    return True


def _set_last_run():
    os.makedirs(os.path.dirname(LAST_RUN_FILE), exist_ok=True)
    with open(LAST_RUN_FILE, 'w') as f:
        f.write(datetime.now(timezone.utc).strftime('%Y-%m-%d'))


def _secrets():
    try:
        with open(SECRET_FILE) as f:
            return json.load(f)
    except OSError:
        return {}


# ------------------------------------------------------------------ Vergleich
def zeilen(buch: pd.DataFrame, tracker: dict, von: pd.Timestamp) -> list:
    """Je gebuchtem Trade ab von: Simulation gegen Boerse."""
    from dnabot.h76.handel import soll_stopp
    T = tracker.get('trades', {})
    out = []
    for _, x in buch[buch.t_in >= von].iterrows() if len(buch) else []:
        t = T.get(x.id)
        z = dict(id=x.id, coin=x.coin, tf=x.tf, seite='long' if x.seite > 0 else 'short', t_in=str(x.t_in),
                 art_sim=x.art, pnl_sim=None if pd.isna(x.pnl) else round(float(x.pnl), 4), menge=float(x.menge),
                 fill_sim=float(x.fill), stopp_sim=soll_stopp(x), status=t.get('status') if t else 'fehlt',
                 grund=t.get('grund') if t else None)
        if t and t.get('fill_ist'):
            z['schlupf_bp'] = round(float(x.seite) * (float(t['fill_ist']) / float(x.fill) - 1) * 1e4, 1)
        out.append(z)
    return out


def konto_sim_mit_offenen(kv: dict, buch: pd.DataFrame, m5: dict) -> float:
    w = float(kv['gesamt'].iloc[-1])
    if not len(buch):
        return w
    for _, x in buch[buch.art.isin(['offen', 'faellig'])].iterrows():
        d = m5.get(x.coin)
        if d is not None and len(d):
            w += float(x.notional) * float(x.seite) * (float(d.close.iloc[-1]) / float(x.fill) - 1)
    return w


def pruefen(zwilling, settings, secrets, TR, m5, KO, bis, tage):
    from dnabot.h76 import handel, system
    ke = handel.konto_einstellungen(settings, zwilling)
    kv = system.buchen(TR, ke['start'], ke['startkapital'], ke['einzahlungen'], KO, bis)
    buch = handel.gebucht(kv['buchungen'])
    tracker = handel.lesen('tracker', zwilling, {'trades': {}})
    von = max(ke['start'], pd.Timestamp.now(tz='UTC') - pd.Timedelta(days=tage))
    z = zeilen(buch, tracker, von)
    sim_w = konto_sim_mit_offenen(kv, buch, m5)
    ist_w = None
    try:
        if zwilling:
            from dnabot.utils.exchange import PapierExchange
            from dnabot.utils.papier_boerse import startkapital
            ex = PapierExchange(os.path.join(PROJECT_ROOT, 'artifacts', 'papier'), startkapital(settings))
        else:
            from dnabot.utils.exchange import Exchange
            acc = (secrets.get('dnabot') or [None])[0]
            ex = Exchange(acc) if acc else None
        if ex is not None:
            ist_w = ex.konto_usdt()['gesamt']
    except Exception as e:
        _log(f"Kontowert {'Zwilling' if zwilling else 'Echtgeld'} nicht abrufbar: {e}")
    return dict(name='Zwilling' if zwilling else 'Echtgeld', start=str(ke['start']), startkapital=ke['startkapital'],
                konto_sim=round(sim_w, 2), konto_ist=None if ist_w is None else round(ist_w, 2), trades=z)


def nachricht(teile, tage) -> str:
    zeilen_ = [f"📊 dnabot H76 Live-vs-Simulation (letzte {tage} Tage)"]
    for p in teile:
        z = p['trades']
        n = len(z)
        auf = sum(1 for t in z if t['status'] in ('offen', 'zu'))
        verp = [t for t in z if t['status'] in ('verpasst', 'fehlgeschlagen', 'fehlt')]
        schl = [t['schlupf_bp'] for t in z if t.get('schlupf_bp') is not None]
        diff = '' if p['konto_ist'] is None else f" | Boerse {p['konto_ist']:.2f} ({p['konto_ist'] - p['konto_sim']:+.2f})"
        zeilen_.append(f"\n{p['name']}: Simulation {p['konto_sim']:.2f} USDT{diff}")
        zeilen_.append(f"  Buchungen {n} | an der Boerse {auf} | verpasst/fehlgeschlagen {len(verp)}"
                       + (f" | Schlupf Mittel {np.mean(schl):+.1f} bp" if schl else ''))
        for t in verp[:6]:
            zeilen_.append(f"  ⚠️ {t['coin']} {t['tf']} {t['seite']} {t['t_in'][:16]}: {t['status']} ({t['grund']})")
        for t in [t for t in z if abs(t.get('schlupf_bp') or 0) > SCHLUPF_WARN_BP][:6]:
            zeilen_.append(f"  ⚠️ {t['coin']} {t['tf']} Schlupf {t['schlupf_bp']:+.1f} bp")
        for t in [t for t in z if t['status'] == 'zu' and t['art_sim'] in ('Konsens', 'faellig')
                  and str(t.get('grund', '')).startswith('Stopp')][:6]:
            zeilen_.append(f"  ⚠️ {t['coin']} {t['tf']}: Boerse Stopp, Simulation Genom-Ausstieg")
    return '\n'.join(zeilen_)


def run_check(tage, send):
    from dnabot.h76 import daten, system
    settings, secrets = _settings_roh(), _secrets()
    m5, b4 = daten.alle_lesen()
    TR = system.alle_trades(system.Markt(m5, b4))
    bis = max(d.index[-1] for d in m5.values() if len(d)) + pd.Timedelta(minutes=5)
    KO = system.kontrakte_laden()
    eg = settings.get('echtgeld') or {}
    teile = []
    if eg.get('aktiv', True):
        teile.append(pruefen(False, settings, secrets, TR, m5, KO, bis, tage))
    if eg.get('zwilling') is True:
        teile.append(pruefen(True, settings, secrets, TR, m5, KO, bis, tage))
    text = nachricht(teile, tage)
    print(text)
    os.makedirs(REPORT_DIR, exist_ok=True)
    with open(os.path.join(REPORT_DIR, 'tagesabgleich_latest.json'), 'w', encoding='utf-8') as f:
        json.dump(dict(stand=datetime.now(timezone.utc).isoformat(), daten_bis=str(bis), teile=teile), f, indent=1,
                  ensure_ascii=False, default=str)
    if send:
        from dnabot.utils.telegram import send_message
        tg = secrets.get('telegram', {})
        send_message(tg.get('bot_token'), tg.get('chat_id'), text)
    _log(f"OK {len(teile)} Konten")
    return teile


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--send', action='store_true')
    args = ap.parse_args()
    logging.disable(logging.WARNING)
    cfg = einstellungen()
    if not args.force:
        if not faellig():
            return 0
        _set_last_run()
    try:
        run_check(int(cfg['rolling_window_days']), send=args.send or not args.force)
    except Exception as e:
        _log(f"FEHLER {type(e).__name__}: {e}")
        if not args.force:
            from dnabot.utils.telegram import send_message
            tg = _secrets().get('telegram', {})
            send_message(tg.get('bot_token'), tg.get('chat_id'), f"❌ dnabot H76 Live-vs-Simulation fehlgeschlagen: {e}")
        raise
    return 0


if __name__ == '__main__':
    sys.exit(main())
