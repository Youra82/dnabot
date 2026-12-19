"""dnabot H76 -- Tests ohne Boerse (keine Schluessel, keine Orders an Bitget)."""
import json
import os
import sys

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from dnabot.h76 import handel, regeln as R, system  # noqa: E402

NS = 10**9
T0 = pd.Timestamp('2026-01-01', tz='UTC').value


def _pfad(preise_hlc):
    """5m-Pfad aus [(h, l)]-Paaren, Open = Close = Mitte."""
    T = np.array([T0 + i * 300 * NS for i in range(len(preise_hlc))], np.int64)
    H = np.array([h for h, _ in preise_hlc], float)
    L = np.array([l for _, l in preise_hlc], float)
    O = (H + L) / 2
    return T, O, H, L


def _kette(pfad, genom_kipp=None, gespalten=False, side=1, sl=95.0, ref=100.0, s_be=3.0):
    """Eine Signalkerze (Schluss = T0), danach der 5m-Pfad."""
    T, O, H, L = pfad
    start = np.array([T0 - 3600 * NS], np.int64); schluss = start + 3600 * NS
    o = np.array([ref - side]); c = np.array([ref])
    lo = np.array([sl if side == 1 else np.nan]); hi = np.array([np.nan if side == 1 else sl])
    filt = np.array([True]); g = np.array([gespalten])
    br = np.array([genom_kipp], np.int64) if genom_kipp is not None else np.zeros(0, np.int64)
    return system.kette(start, schluss, o, c, lo, hi, filt, g, g, T, O, H, L, 0, R.LIQ_SIM, R.VERZUG.value,
                        R.EIN_SLIP, R.SL_SLIP, br, br, br, br, R.SL_MIN, R.SL_MAX, s_be)


def test_kette_stopp():
    r = _kette(_pfad([(100.5, 99.5), (100, 96), (99, 94.9), (99, 98)]))
    assert system.ART[r[6][0]] == 'SL'
    assert r[1][0] == T0 + 2 * 300 * NS + 300 * NS - 1                 # Ende der Stopp-Kerze
    assert r[4][0] == pytest.approx(95.0 * (1 - R.SL_SLIP))


def test_kette_panzer_dann_einstieg():
    fill = 100 * (1 + R.EIN_SLIP)
    ziel = fill + 3 * (fill - 95)
    r = _kette(_pfad([(100.5, 99.5), (ziel + 0.1, 100), (ziel, fill + 0.5), (fill + 0.6, fill - 0.3)]))                 # Open ueber dem Einstieg
    assert system.ART[r[6][0]] == 'SL'                                  # Panzer-Stopp = Einstieg
    assert r[8][0] == T0 + 2 * 300 * NS - 1                             # Panzer ab Ende der Ziel-Kerze
    assert r[4][0] == pytest.approx(fill * (1 - R.SL_SLIP))


def test_kette_genom_ausstieg_und_offen():
    pfad = _pfad([(100.5, 99.5)] * 6)
    kipp = T0 + 2 * 300 * NS                                            # Genom kippt am Schluss der 2. Kerze
    r = _kette(pfad, genom_kipp=kipp)
    assert system.ART[r[6][0]] == 'Konsens'
    assert r[1][0] == pfad[0][np.searchsorted(pfad[0], kipp + R.VERZUG.value, side='right')]
    r = _kette(pfad)                                                    # noch kein Kippen -> offen
    assert system.ART[r[6][0]] == 'offen' and r[1][0] == -1
    r = _kette(pfad, genom_kipp=pfad[0][-1])                            # gekippt, Ausstiegskerze fehlt -> faellig
    assert system.ART[r[6][0]] == 'faellig'


def test_kette_signal_am_datenende_ist_offen():
    T, O, H, L = _pfad([(100.5, 99.5)])
    start = np.array([T[-1] - 3600 * NS + 300 * NS], np.int64)        # Kerze endet mit der letzten 5m-Kerze
    r = system.kette(start, start + 3600 * NS, np.array([99.0]), np.array([100.0]), np.array([95.0]),
                     np.array([np.nan]), np.array([True]), np.array([False]), np.array([False]), T, O, H, L, 0,
                     R.LIQ_SIM, R.VERZUG.value, R.EIN_SLIP, R.SL_SLIP, *(np.zeros(0, np.int64),) * 4,
                     R.SL_MIN, R.SL_MAX, 3.0)
    assert len(r[0]) == 1 and system.ART[r[6][0]] == 'offen'


def test_menge_runden():
    assert system.menge_runden(30.0, 3.0, {'schritt': 1.0, 'min': 1.0}) == 10.0
    assert system.menge_runden(29.9, 3.0, {'schritt': 1.0, 'min': 1.0}) == 9.0
    assert system.menge_runden(2.0, 3.0, {'schritt': 1.0, 'min': 1.0}) == 0.0
    assert system.menge_runden(10.0, 45000.0, {'schritt': 0.0001, 'min': 0.0001}) == pytest.approx(0.0002)
    assert R.hebel_je_trade(0.02) == 20 and R.hebel_je_trade(0.19) == 5 and R.hebel_je_trade(0.06) == 13


def _tr(rows):
    df = pd.DataFrame(rows)
    for c in ('t_in', 't_out', 'tbe'):
        df[c] = pd.to_datetime(df[c], utc=True)
    return df


def test_konto_membran_und_panzer():
    t = lambda h: pd.Timestamp('2026-02-01', tz='UTC') + pd.Timedelta(hours=h)
    basis = dict(coin='XRP', tf='4h', seite=1, sl_pct=0.05, fill=1.0, exit=1.0, r_brutto=0.0, art='Konsens',
                 budget_t=15.0, heb_t=10.0, N=True, W=True, gedaechtnis=True, gv=False, sl=0.95)
    rows = [dict(basis, t_in=t(0), t_out=t(10), tbe=None, risiko=8.0),
            dict(basis, t_in=t(1), t_out=t(10), tbe=None, risiko=8.0),         # Membran: nur noch 7 %
            dict(basis, t_in=t(2), t_out=t(10), tbe=None, risiko=8.0)]         # Budget voll -> kein Trade
    kv, b = system.konto(_tr(rows), 100.0)
    assert list(b.risiko_ist) == [8.0, 7.0]
    rows[0]['tbe'] = t(1.5)                                                     # Panzer gibt 8 % frei
    kv, b = system.konto(_tr(rows), 100.0)
    assert list(b.risiko_ist) == [8.0, 7.0, 8.0]
    kv, b = system.konto(_tr(rows), 100.0, kontrakte={'XRP': {'schritt': 1.0, 'min': 1.0}})
    assert list(b.menge) == [160.0, 140.0, 160.0]                               # 100 * 8 % / 5 % = 160 USDT


# ------------------------------------------------------------------ Abgleich mit Schein-Boerse
class ScheinBoerse:
    papier = True

    def __init__(self, kurs=1.0):
        self.pos = {}          # (coin, side) -> menge
        self.trig = {}         # id -> dict
        self.n = 0
        self.kurs = kurs
        self.log = []

    def fetch_all_positions(self):
        return [dict(symbol=R.symbol(c), side=s, contracts=m, marginMode='cross') for (c, s), m in self.pos.items() if m > 0]

    def fetch_open_trigger_orders_streng(self, sym):
        return [dict(id=i) for i, o in self.trig.items() if o['sym'] == sym]

    def fetch_ticker(self, sym):
        return {'last': self.kurs}

    def set_margin_mode(self, sym, m):
        self.log.append(('modus', sym, m))

    def set_leverage(self, sym, h, m):
        self.log.append(('hebel', sym, h))

    def place_market_order(self, sym, side, menge, reduce=False, margin_mode='cross', params={}):
        c = R.coin_von(sym)
        s = ('long' if side == 'buy' else 'short') if not reduce else ('long' if side == 'sell' else 'short')
        self.pos[(c, s)] = self.pos.get((c, s), 0) + (-menge if reduce else menge)
        self.n += 1
        self.log.append(('market', sym, side, menge, reduce))
        return {'id': f'm{self.n}', 'average': self.kurs}

    def place_trigger_market_order(self, sym, side, menge, preis, reduce=False, params={}):
        self.n += 1
        self.trig[f't{self.n}'] = dict(sym=sym, side=side, menge=menge, preis=preis)
        return {'id': f't{self.n}'}

    def cancel_trigger_order(self, i, sym):
        self.trig.pop(i, None)

    def ausloesen(self, i):
        o = self.trig.pop(i)
        c = R.coin_von(o['sym'])
        s = 'long' if o['side'] == 'sell' else 'short'
        self.pos[(c, s)] -= o['menge']


def _buch(art='offen', tbe=None, t_in=None, tf='4h', menge=100.0):
    t_in = t_in or pd.Timestamp('2026-12-20 04:00:54', tz='UTC')
    x = dict(coin='XRP', tf=tf, seite=1, t_in=t_in, t_out=pd.NaT, art=art, sl=0.95, fill=1.0, tbe=tbe, menge=menge,
             notional=menge, risiko_ist=8.0, heb_t=10, N=True, W=True, gv=False, konto_vor=25.0, pnl=np.nan,
             exit=np.nan, r_brutto=np.nan, sl_pct=0.05)
    b = pd.DataFrame([x])
    b['id'] = [handel.trade_id(r) for _, r in b.iterrows()]
    return b


@pytest.fixture
def stand_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(handel, 'STAND_DIR', str(tmp_path))
    monkeypatch.setattr(handel, '_tg', lambda tg, msg: None)
    return tmp_path


def test_abgleich_einstieg_panzer_genom(stand_tmp):
    ex = ScheinBoerse()
    jetzt = pd.Timestamp('2026-12-20 04:01:10', tz='UTC')
    erg = handel.abgleichen(ex, _buch(), jetzt, {}, zwilling=True)
    assert erg['eroeffnet'] == 1 and ex.pos[('XRP', 'long')] == 100.0
    (sl_id, o), = ex.trig.items()
    assert o['menge'] == 100.0 and o['preis'] == 0.95 and o['side'] == 'sell'
    assert ('hebel', 'XRP/USDT:USDT', 20) in ex.log and ('modus', 'XRP/USDT:USDT', 'cross') in ex.log
    # zweiter Lauf ohne Aenderung: nichts passiert
    erg = handel.abgleichen(ex, _buch(), jetzt + pd.Timedelta(minutes=5), {}, zwilling=True)
    assert erg['eroeffnet'] == 0 and len(ex.trig) == 1
    # Panzer: Stopp auf den Einstieg der Simulation
    ex.kurs = 1.2
    tbe = pd.Timestamp('2026-12-20 05:00', tz='UTC')
    erg = handel.abgleichen(ex, _buch(tbe=tbe), jetzt + pd.Timedelta(hours=1), {}, zwilling=True)
    assert erg['panzer'] == 1
    (_, o), = ex.trig.items()
    assert o['preis'] == 1.0
    # Genom kippt -> genau diese Menge schliessen, Stopp weg
    erg = handel.abgleichen(ex, _buch(art='faellig', tbe=tbe), jetzt + pd.Timedelta(hours=4), {}, zwilling=True)
    assert erg['geschlossen'] == 1 and ex.pos[('XRP', 'long')] == 0 and not ex.trig


def test_abgleich_stopp_an_der_boerse_und_teilpositionen(stand_tmp):
    ex = ScheinBoerse()
    jetzt = pd.Timestamp('2026-12-20 04:01:10', tz='UTC')
    b = pd.concat([_buch(tf='4h', menge=100.0), _buch(tf='1h', menge=50.0)], ignore_index=True)
    handel.abgleichen(ex, b, jetzt, {}, zwilling=True)
    assert ex.pos[('XRP', 'long')] == 150.0 and len(ex.trig) == 2
    # Stopp des 1h-Trades loest aus (Order weg, Position -50)
    i1 = next(i for i, o in ex.trig.items() if o['menge'] == 50.0)
    ex.ausloesen(i1)
    erg = handel.abgleichen(ex, b, jetzt + pd.Timedelta(minutes=5), {}, zwilling=True)
    tr = handel.lesen('tracker', True, {})['trades']
    st = {t['tf']: t['status'] for t in tr.values()}
    assert st == {'4h': 'offen', '1h': 'zu'} and erg['geschlossen'] == 1 and not erg['mengen_gemeldet']
    # Stopp-Order verschwindet ohne Ausloesung -> wird neu gesetzt
    ex.trig.clear()
    handel.abgleichen(ex, b, jetzt + pd.Timedelta(minutes=10), {}, zwilling=True)
    assert len(ex.trig) == 1 and next(iter(ex.trig.values()))['menge'] == 100.0


def test_abgleich_zu_spaet_kein_einstieg(stand_tmp):
    ex = ScheinBoerse()
    erg = handel.abgleichen(ex, _buch(), pd.Timestamp('2026-12-20 04:20', tz='UTC'), {}, zwilling=True)
    assert erg['eroeffnet'] == 0 and erg['verpasst'] == 1 and not ex.pos


def test_abgleich_unvollstaendige_daten_warten(stand_tmp):
    ex = ScheinBoerse()
    erg = handel.abgleichen(ex, _buch(), pd.Timestamp('2026-12-20 04:01', tz='UTC'), {}, zwilling=True,
                            einstiege_erlaubt=False)
    assert erg['eroeffnet'] == 0 and erg['verpasst'] == 0
    erg = handel.abgleichen(ex, _buch(), pd.Timestamp('2026-12-20 04:06', tz='UTC'), {}, zwilling=True)
    assert erg['eroeffnet'] == 1


def test_konto_einstellungen():
    s = {'h76': {'start': '2026-12-20T00:00:00+00:00', 'startkapital': 80.0}, 'echtgeld': {'papier_startkapital': 90}}
    assert handel.konto_einstellungen(s, False)['startkapital'] == 80.0
    assert handel.konto_einstellungen(s, True)['startkapital'] == 90.0
    with pytest.raises(ValueError):
        handel.konto_einstellungen({'h76': {}}, False)


# ------------------------------------------------------------------ Papier-Boerse Cross-Margin
class _Kurs:
    def __init__(self):
        self.k = 100.0

    def fetch_ticker(self, s):
        return {'last': self.k}

    def fetch_ohlcv(self, s, tf, since, limit):
        return []


def test_papier_cross_keine_liquidation(tmp_path):
    from dnabot.utils.papier_boerse import PapierBoerse
    jetzt = [1_800_000_000_000]
    b = PapierBoerse(str(tmp_path), 100.0, _Kurs(), now_fn=lambda: jetzt[0], funding_fn=lambda s, t: [])
    b.setze_modus('XRP/USDT:USDT', 'cross')
    b.setze_hebel('XRP/USDT:USDT', 20)
    b.market('XRP/USDT:USDT', 'buy', 1.0)
    b.market('XRP/USDT:USDT', 'buy', 0.5)
    p = b.position('XRP/USDT:USDT', 'long')
    assert p['liq'] is None and p['modus'] == 'crossed' and p['margin'] == pytest.approx(150 * (1 + 0.0005) / 20)
    b.trigger('XRP/USDT:USDT', 'sell', 0.5, 90.0, reduce=True)
    b.trigger('XRP/USDT:USDT', 'sell', 1.0, 80.0, reduce=True)
    b._punkt('XRP/USDT:USDT', 85.0, False, jetzt[0] + 120_000, jetzt[0] + 180_000, [])   # unter Liq-Abstand 1/20
    p = b.position('XRP/USDT:USDT', 'long')
    assert p is not None and p['qty'] == pytest.approx(1.0)                  # nur der 0,5-Stopp loeste aus


# ------------------------------------------------------------------ Gleichheit mit der Forschung (nur lokal)
FORSCHUNG = 'D:/botprojekte/forschung/dnabot_livegenau_2026_12'


@pytest.mark.skipif(not os.path.exists(f'{FORSCHUNG}/daten/e62_ergebnis.pkl'), reason='Forschungsdaten nur lokal')
def test_gleich_wie_forschung_h76():
    import glob
    import pickle
    sys.path.insert(0, FORSCHUNG)
    import dlg, e24_reiter as e24, e49_marge as e49, e55_kurze_leine as e55
    m5 = {c: dlg.m1(c, dlg.M5)[['open', 'high', 'low', 'close']] for c in R.COINS}
    b4 = {os.path.basename(f)[:-8]: pd.read_parquet(f) for f in sorted(glob.glob(f'{e24.D}/breit_4h/*.parquet'))}
    TR = system.alle_trades(system.Markt(m5, b4))
    E62 = pickle.load(open(f'{e24.D}/e62_ergebnis.pkl', 'rb'))
    REF = e49.hebel_je_trade(e55.gewichte(E62[3, 'TR'], E62[3, 'F'], E62[3, 'G'], 8, 0.25, 15), 20)
    # Die Forschung verwarf am Datenende Trades, deren Genom-Ausstieg noch ausstand (auch ausgestoppte) -- bis zum
    # ersten solchen Trade (17.10.2026) muessen beide Listen Trade fuer Trade gleich sein.
    grenze = pd.Timestamp('2026-10-17', tz='UTC')
    for tf in R.TIMEFRAMES:
        a = TR[tf][TR[tf].t_in < grenze].sort_values(['t_in', 'coin']).reset_index(drop=True)
        r = REF[tf][REF[tf].t_in < grenze].sort_values(['t_in', 'coin']).reset_index(drop=True)
        assert len(a) == len(r)
        assert (a.coin.values == r.coin.values).all() and (a.t_in.values == r.t_in.values).all()
        assert (a.t_out.values == r.t_out.values).all() and (a.art.values == r.art.values).all()
        for c in ('r_brutto', 'fill', 'exit', 'sl_pct', 'risiko', 'heb_t'):
            assert np.allclose(a[c].astype(float), r[c].astype(float), rtol=1e-12, atol=0), c


def test_abgleich_isolierte_altposition_blockiert_coin(stand_tmp):
    ex = ScheinBoerse()
    ex.pos[('XRP', 'short')] = 19.0                                      # alte isolierte Position, andere Seite
    alt = ex.fetch_all_positions
    ex.fetch_all_positions = lambda: [dict(p, marginMode='isolated') for p in alt()]
    erg = handel.abgleichen(ex, _buch(), pd.Timestamp('2026-12-20 04:01', tz='UTC'), {}, zwilling=True)
    assert erg['eroeffnet'] == 0 and ex.pos == {('XRP', 'short'): 19.0} and not ex.trig
    tr = handel.lesen('tracker', True, {})['trades']
    assert [t['status'] for t in tr.values()] == ['fehlgeschlagen']


def test_mengenwarnung_nur_einmal_per_telegram(stand_tmp, monkeypatch):
    meldungen = []
    monkeypatch.setattr(handel, '_tg', lambda tg, msg: meldungen.append(msg))
    ex = ScheinBoerse()
    ex.pos[('ADA', 'short')] = 120.0                                     # fremde Altposition
    leer = _buch().iloc[0:0]
    jetzt = pd.Timestamp('2026-12-20 04:01', tz='UTC')
    for i in range(3):
        erg = handel.abgleichen(ex, leer, jetzt + pd.Timedelta(minutes=5 * i), {}, zwilling=True)
        handel.schreiben('stand', True, dict(letzter_lauf=erg))          # wie stand_schreiben
    assert len(meldungen) == 1 and 'ADA short' in meldungen[0]
    ex.pos[('ADA', 'short')] = 60.0                                      # Aenderung -> neue Meldung
    erg = handel.abgleichen(ex, leer, jetzt + pd.Timedelta(minutes=20), {}, zwilling=True)
    assert len(meldungen) == 2
