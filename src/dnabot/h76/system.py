# src/dnabot/h76/system.py
"""
dnabot H76 -- die EINE Simulation fuer Live, Zwilling, Backtest und Tagesabgleich.

simulation(m5, b4, ...) rechnet aus den 5m-Kerzen der 14 Coins (Bitget) und den 4h-Kerzen des weiten Pools alle
Trades aller Ketten (auch die virtuellen mit Risiko 0 und die noch offenen) und bucht sie in den 4 Unterkonten.
Der Live-Handel fuehrt genau die Trades aus, die diese Buchung ausfuehrt -- mit deren Menge und deren Stopps.
Formeln 1:1 aus der Forschung (e24 konsens_k, e27 markt_k, e43 merkmale/flags, e51 gedaechtnis, e55 gewichte,
e49 hebel_je_trade, e61 kette_be/trades_be, dlg.konto); Abweichungen nur fuer den Live-Betrieb:
  * Trades am Datenende werden nicht verworfen, sondern als offen (art 'offen') bzw. Ausstieg faellig ('faellig')
    geliefert; ein bereits erreichter Stopp schliesst sie wie im Verlauf.
  * Unvollstaendige (laufende) Kerzen werden nie verwendet.
  * Konto: Menge auf die Bitget-Schrittweite abgerundet (kontrakte), offene Positionen werden mitgeliefert.
"""
import math

import numpy as np
import pandas as pd

from dnabot.h76 import regeln as R

try:                                                    # optional: schneller, Ergebnis identisch
    from numba import njit
except Exception:                                       # pragma: no cover
    def njit(*a, **k):
        def deko(f):
            return f
        return deko(a[0]) if a and callable(a[0]) else deko

FUENF_MIN = 5 * 60 * 10**9
ART = {0: 'offen', 1: 'SL', 2: 'Konsens', 3: 'Liquidation', 4: 'faellig'}


def utc(t) -> pd.Timestamp:
    t = pd.Timestamp(t)
    return t.tz_localize('UTC') if t.tzinfo is None else t.tz_convert('UTC')


def _ns(idx) -> np.ndarray:
    return pd.DatetimeIndex(idx).values.astype('datetime64[ns]').astype(np.int64)


# ---------------------------------------------------------------------------------------------------------- Kerzen
def tf_kerzen(m5: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Timeframe-Kerzen aus 5m (wie c1.tf_aus_5m), nur abgeschlossene: Kerzenende <= Ende der letzten 5m-Kerze."""
    k = m5.resample(tf, label='left', closed='left').agg(
        {'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last'}).dropna()
    if len(m5):
        ende = m5.index[-1] + pd.Timedelta(minutes=5)
        k = k[k.index + pd.Timedelta(tf) <= ende]
    return k


def genom(C: pd.DataFrame) -> pd.DataFrame:
    return sum(np.sign(C / C.shift(L) - 1) for L in R.HORIZONTE).where(C.shift(max(R.HORIZONTE)).notna())


# ---------------------------------------------------------------------------------------------------------- Kette
@njit(cache=True)
def kette(start, schluss, o, c, lo_min, hi_max, filt, gvL, gvS, T, O, H, L, i_lo, lq, vz, ein, sls,
          brL, brS, brL2, brS2, slmin, slmax, s_be):
    """e61.kette_be + Live-Ende: art 0 offen, 4 Ausstieg faellig (Genom gekippt, Ausstiegskerze noch nicht da)."""
    n = len(start); m = max(n - i_lo, 1)
    ti = np.empty(m, np.int64); to = np.empty(m, np.int64); rn = np.empty(m); sp = np.empty(m); ex_ = np.empty(m)
    fi = np.empty(m); ar = np.empty(m, np.int8); gv = np.empty(m, np.int8); tb = np.empty(m, np.int64)
    sd = np.empty(m, np.int8); slp = np.empty(m); ts = np.empty(m, np.int64); tx = np.empty(m, np.int64)
    k, letzter = 0, -1
    nT = len(T)
    step = T[1] - T[0] if nT > 1 else 300 * 10**9
    for i in range(i_lo, n):
        if start[i] <= letzter or not filt[i]:
            continue
        side = 1 if c[i] >= o[i] else -1
        g = gvL[i] if side == 1 else gvS[i]
        ref = c[i]
        sl = lo_min[i] if side == 1 else hi_max[i]
        if (side == 1 and sl >= ref) or (side == -1 and sl <= ref):
            sl = ref * (0.98 if side == 1 else 1.02)
        fill = ref * (1 + side * ein)
        if abs(fill - sl) / fill < slmin or abs(fill - sl) / fill > slmax:
            continue
        t_in = schluss[i] + vz
        j0 = np.searchsorted(T, t_in, side='right')
        if g:
            br = brL2 if side == 1 else brS2
        else:
            br = brL if side == 1 else brS
        b = np.searchsorted(br, schluss[i], side='right')
        bekannt = b < len(br)                                   # Genom-Ausstieg bereits eingetreten?
        jx = nT
        if bekannt:
            jx = np.searchsorted(T, br[b] + vz, side='right')
        liq = fill * (1 - side * lq)
        liquid = (side == 1 and liq >= sl) or (side == -1 and liq <= sl)
        stop = liq if liquid else sl
        ziel = fill + side * s_be * abs(fill - sl)
        art = 2 if (bekannt and jx < nT) else (4 if bekannt else 0)
        j = jx if jx < nT else nT - 1
        px = O[jx] if jx < nT else np.nan
        be = False; tbe = -1
        for q in range(j0, min(jx, nT)):
            if side == 1 and L[q] <= stop:
                art = 1; j = q; px = min(O[q], stop); break
            if side == -1 and H[q] >= stop:
                art = 1; j = q; px = max(O[q], stop); break
            if not be and ((side == 1 and H[q] >= ziel) or (side == -1 and L[q] <= ziel)):
                be = True; stop = fill; tbe = T[q] + step - 1; liquid = False
        if art == 1 and liquid:
            a = 3; ex = liq; r = -0.2
        elif art == 1:
            a = 1; ex = px * (1 - side * sls); r = side * (ex - fill) / fill
        elif art == 2:
            a = 2; ex = px * (1 - side * ein); r = side * (ex - fill) / fill
        else:
            a = art; ex = np.nan; r = np.nan
        if a == 1 or a == 3:
            t_out = T[j] + step - 1
        elif a == 2:
            t_out = T[j]
        else:
            t_out = -1
        ti[k] = t_in; to[k] = t_out; rn[k] = r; sp[k] = abs(fill - sl) / fill; ex_[k] = ex; fi[k] = fill
        ar[k] = a; gv[k] = 1 if g else 0; sd[k] = side; slp[k] = sl; ts[k] = schluss[i]
        tx[k] = br[b] if bekannt else -1
        if t_out >= 0:
            tb[k] = tbe if (tbe >= 0 and tbe < t_out) else -1
        else:
            tb[k] = tbe
        k += 1
        if t_out < 0:                                           # offen/faellig: Kette belegt bis zum Datenende
            break
        letzter = t_out
    return ti[:k], to[:k], rn[:k], sp[:k], ex_[:k], fi[:k], ar[:k], gv[:k], tb[:k], sd[:k], slp[:k], ts[:k], tx[:k]


# ---------------------------------------------------------------------------------------------------------- Markt
class Markt:
    """Alle aus den Kerzen abgeleiteten Groessen (einmal je Lauf)."""

    def __init__(self, m5: dict, b4: dict):
        self.m5 = {c: m5[c] for c in R.COINS}
        self.K = {(c, tf): tf_kerzen(self.m5[c], tf) for c in R.COINS for tf in R.TIMEFRAMES}
        self.P = {c: (_ns(d.index), d.open.values.astype(float), d.high.values.astype(float),
                      d.low.values.astype(float), d.close.values.astype(float)) for c, d in self.m5.items()}
        if '4h' not in R.TIMEFRAMES:                       # pragma: no cover
            raise RuntimeError('4h-Unterkonto noetig fuer das Genom')
        C = pd.DataFrame({c: self.K[c, '4h'].close for c in R.COINS})
        C.index = C.index + pd.Timedelta('4h')             # Zeitstempel = Schluss der 4h-Kerze
        self.C = C
        self.k = genom(C)                                  # Coin-Genome (e24.konsens_k)
        kb = self.k['BTC']
        self.markt = (kb > 0, kb < 0)                      # BTC-Genom (e27.markt_k M1)
        self.gL = (self.k == -4).sum(1) >= 1               # Pool gespalten
        self.gS = (self.k == 4).sum(1) >= 1
        self.krel = genom(C.div(C['BTC'], axis=0))         # N: relatives Genom (e43.merkmale)
        B = {}
        for name, d in b4.items():
            if d is None or not len(d):
                continue
            s = d['close']; s = s[~s.index.duplicated()]
            s.index = s.index + pd.Timedelta('4h')
            B[name] = s
        KB = genom(pd.DataFrame(B).reindex(C.index)) if B else pd.DataFrame(index=C.index)
        nb = KB.notna().sum(1).clip(lower=1)
        self.aL = (KB == -4).sum(1) / nb                   # W: Anteil volles Gegen-Genom im weiten Pool
        self.aS = (KB == 4).sum(1) / nb
        self.breit_n = KB.notna().sum(1)


def trades(mk: Markt) -> dict:
    """Alle Ketten-Trades je Timeframe (e61.trades_be mit s_be = 3, plus offene am Datenende)."""
    out = {}
    for tf, s in R.TIMEFRAMES.items():
        alle = []
        for coin in R.COINS:
            kk = mk.k[coin]
            brL = kk.index[(kk <= -R.AUSSTIEG_K).values]; brS = kk.index[(kk >= R.AUSSTIEG_K).values]
            brL2 = kk.index[(kk == -4).values]; brS2 = kk.index[(kk == 4).values]
            oo = (kk >= R.EINSTIEG_K) & mk.markt[0].reindex(kk.index).fillna(False)
            uu = (kk <= -R.EINSTIEG_K) & mk.markt[1].reindex(kk.index).fillna(False)
            k = mk.K[coin, tf]
            if len(k) < 2:
                continue
            schluss = k.index + pd.Timedelta(tf); gruen = (k.close >= k.open).values
            o4 = oo.reindex(schluss, method='ffill').fillna(False).values.astype(bool)
            u4 = uu.reindex(schluss, method='ffill').fillna(False).values.astype(bool)
            filt = (gruen & o4) | (~gruen & u4)
            gl = mk.gL.reindex(schluss, method='ffill').fillna(False).values.astype(bool)
            gs = mk.gS.reindex(schluss, method='ffill').fillna(False).values.astype(bool)
            st = _ns(k.index); sc = st + pd.Timedelta(tf).value
            T, O, H, L, _ = mk.P[coin]
            if len(T) < 2:
                continue
            r = kette(st, sc, k.open.values.astype(float), k.close.values.astype(float),
                      k.low.rolling(s).min().values, k.high.rolling(s).max().values, filt, gl, gs,
                      T, O, H, L, max(s, 35) - 1, R.LIQ_SIM, R.VERZUG.value, R.EIN_SLIP, R.SL_SLIP,
                      _ns(brL), _ns(brS), _ns(brL2), _ns(brS2), R.SL_MIN, R.SL_MAX, float(R.PANZER_R))
            zeit = lambda a: pd.to_datetime(np.where(a >= 0, a, np.iinfo(np.int64).min), utc=True)
            df = pd.DataFrame(dict(t_in=pd.to_datetime(r[0], utc=True), t_out=zeit(r[1]), r_brutto=r[2], sl_pct=r[3],
                                   exit=r[4], fill=r[5], art=[ART[a] for a in r[6]], gv=r[7].astype(bool),
                                   tbe=zeit(r[8]), seite=r[9].astype(int), sl=r[10],
                                   t_sig=pd.to_datetime(r[11], utc=True), t_genom=zeit(r[12])))
            df['coin'], df['tf'] = coin, tf
            alle.append(df)
        out[tf] = (pd.concat(alle).sort_values('t_in', kind='stable').reset_index(drop=True) if alle
                   else pd.DataFrame())
    return out


# ---------------------------------------------------------------------------------------------------------- Gene
def rnet(t: pd.DataFrame) -> pd.Series:
    return (t.r_brutto - R.FEE - R.FEE * t.exit / t.fill) / t.sl_pct


def flags(t: pd.DataFrame, mk: Markt):
    """N und W je Trade (e43.flags; Seite direkt statt aus Ausstieg/Ertrag abgeleitet)."""
    idx4 = mk.C.index
    i = idx4.searchsorted(pd.DatetimeIndex(t.t_in), side='right') - 1
    lang = (t.seite.values == 1)
    kr = np.array([mk.krel[c].values[j] if (c != 'BTC' and j >= 0) else np.nan for c, j in zip(t.coin.values, i)])
    N = np.where(lang, kr <= 0, kr >= 0) & ~np.isnan(kr)
    aL = np.where(i >= 0, mk.aL.values[np.maximum(i, 0)], 0.0)
    aS = np.where(i >= 0, mk.aS.values[np.maximum(i, 0)], 0.0)
    W = np.where(lang, aL, aS) >= R.W_SCHWELLE
    return N, W


def gedaechtnis(TR: dict, F: dict, m: int = R.GEDAECHTNIS_N) -> dict:
    """True, wenn die letzten m ABGESCHLOSSENEN N&W-Trades derselben Seite (vor t_in) alle Verluste waren (e51)."""
    teile = [t.assign(_tf=tf, _i=np.arange(len(t)), _nw=F[tf][0] & F[tf][1]) for tf, t in TR.items() if len(t)]
    ok = {tf: np.zeros(len(t), bool) for tf, t in TR.items()}
    if not teile:
        return ok
    alle = pd.concat(teile).reset_index(drop=True)
    alle['_R'] = rnet(alle).values
    zu = alle.t_out.notna().values
    for s in (1, -1):
        M = alle[alle._nw.values & (alle.seite.values == s) & zu].sort_values('t_out', kind='stable')
        to = M.t_out.values; verl = (M._R.values < 0)
        X = alle[alle.seite.values == s]
        pos = np.searchsorted(to, X.t_in.values, side='left')
        for (tf, i, p) in zip(X._tf.values, X._i.values, pos):
            if p >= m and verl[p - m:p].all():
                ok[tf][i] = True
    return ok


def gewichte(TR: dict, F: dict, G: dict) -> dict:
    """Risiko je Trade (e55.gewichte r 8, e 0,25, B 15) und Hebel je Trade (e49.hebel_je_trade, Hmax 20)."""
    out = {}
    for tf, t in TR.items():
        if not len(t):
            out[tf] = t
            continue
        nw, ei = F[tf][0] & F[tf][1], F[tf][0] ^ F[tf][1]
        risiko = np.where(G[tf], np.where(nw, R.RISIKO_NW, np.where(ei, R.RISIKO_EINES, 0.0)), 0.0)
        heb = np.maximum(R.HEBEL_MIN, np.minimum(R.HEBEL_MAX, np.floor(1.0 / (t.sl_pct.values + R.HEBEL_PUFFER))))
        out[tf] = t.assign(N=F[tf][0], W=F[tf][1], gedaechtnis=G[tf], risiko=risiko, budget_t=float(R.MEMBRAN_PCT),
                           heb_t=heb)
    return out


# ---------------------------------------------------------------------------------------------------------- Konto
def menge_runden(notional: float, fill: float, spec: dict | None):
    """Menge in Coins, abgerundet auf die Schrittweite; None-spec = ungerundet (Forschung)."""
    if spec is None:
        return notional / fill
    step = float(spec['schritt'])
    q = math.floor(notional / fill / step + 1e-9) * step
    q = round(q, 10)
    return q if q >= float(spec.get('min', step)) - 1e-12 else 0.0


def konto(tr: pd.DataFrame, start: float, einzahlungen=(), kontrakte: dict | None = None, bis=None):
    """Ein Unterkonto (dlg.konto, basis 'konto', mit risiko/budget_t/heb_t/tbe).
    tr: Trades EINES Timeframes ab Kontostart (auch offene/faellige). kontrakte: {coin: {'schritt', 'min'}} oder None.
    bis: Zeitpunkt der Auswertung (Panzer-Ereignisse danach zaehlen noch nicht).
    -> (kurve Series, buchungen DataFrame: alle ausgefuehrten Trades, offene mit pnl NaN)."""
    tr = tr.sort_values('t_in', kind='stable').reset_index(drop=True)
    zu = tr.t_out.notna().values
    ev = [(t, 1, i) for i, t in enumerate(tr.t_in)] + [(t, 0, i) for i, t in enumerate(tr.t_out) if zu[i]]
    ev += [(pd.Timestamp(a), -1, b) for a, b in einzahlungen]
    ev += [(t, 0.5, i) for i, t in enumerate(tr.tbe) if pd.notna(t) and (bis is None or t <= bis)]
    ev.sort(key=lambda e: (e[0], e[1]))
    w, mg, ro, offen, kurve, done = float(start), 0.0, 0.0, {}, [], {}
    for t, typ, i in ev:
        if typ == -1:
            w += i
            kurve.append((t, w))
            continue
        if typ == 0.5:
            if i in offen:
                n_, m_, r_, q_ = offen[i]; ro -= r_; offen[i] = (n_, m_, 0.0, q_)
            continue
        x = tr.iloc[i]
        if typ == 1:
            frei = w - mg
            if frei <= 0:
                continue
            rp = min(float(x.risiko), float(x.budget_t) - ro)
            if rp <= 0:
                continue
            notional = w * rp / 100.0 / x.sl_pct
            spec = kontrakte.get(x.coin) if kontrakte is not None else None
            if kontrakte is not None:
                q = menge_runden(notional, x.fill, spec)
                notional = q * x.fill
            else:
                q = notional / x.fill
            m = notional / x.heb_t
            if notional < R.MIN_NOTIONAL or q <= 0 or m + notional * R.FEE > frei:
                continue
            offen[i] = (notional, m, rp, q)
            mg += m; ro += rp
            done[i] = {**x.to_dict(), 'notional': notional, 'menge': q, 'risiko_ist': rp, 'pnl': np.nan,
                       'konto_vor': w}
        elif i in offen:
            notional, m, rpo, q = offen.pop(i)
            mg -= m; ro -= rpo
            if x.art == 'Liquidation':
                p = -m - notional * R.FEE
            else:
                p = notional * x.r_brutto - notional * R.FEE - notional * (x.exit / x.fill) * R.FEE
            w += p
            kurve.append((t, w))
            done[i]['pnl'] = p
    s = pd.Series([v for _, v in kurve], index=pd.DatetimeIndex([a for a, _ in kurve]), dtype=float)
    b = pd.DataFrame([done[i] for i in sorted(done)])
    return s, b


# ---------------------------------------------------------------------------------------------------------- gesamt
def alle_trades(mk: Markt) -> dict:
    """Ketten + Gene + Risiko je Timeframe (alle virtuellen Trades mit risiko/heb_t)."""
    TR = trades(mk)
    F = {tf: flags(t, mk) if len(t) else (np.zeros(0, bool), np.zeros(0, bool)) for tf, t in TR.items()}
    G = gedaechtnis(TR, F)
    return gewichte(TR, F, G)


def simulation(m5: dict, b4: dict, von, startkapital: float, einzahlungen=(), kontrakte=None, bis=None):
    """Die H76-Simulation. von: Kontostart (Trades mit t_in >= von werden gebucht), startkapital: gesamt (4 Teile),
    einzahlungen: [(zeit, betrag gesamt)], kontrakte: Bitget-Schrittweiten (None = Forschung ungerundet).
    -> dict(trades=alle virtuellen Trades je tf, buchungen=gebuchte je tf, kurven=je tf, gesamt=Summenkurve, markt=mk)"""
    mk = Markt(m5, b4)
    TR = alle_trades(mk)
    if bis is None:
        bis = max(d.index[-1] for d in mk.m5.values() if len(d)) + pd.Timedelta(minutes=5)
    return dict(buchen(TR, von, startkapital, einzahlungen, kontrakte, bis), trades=TR, markt=mk, bis=bis)


def kontrakte_laden() -> dict:
    import json, os
    with open(os.path.join(os.path.dirname(__file__), 'kontrakte.json'), encoding='utf-8') as f:
        d = json.load(f)
    return {c: v for c, v in d.items() if not c.startswith('_')}


def buchen(TR: dict, von, startkapital: float, einzahlungen=(), kontrakte=None, bis=None):
    """Die 4 Unterkonten ab von buchen. -> dict(buchungen, kurven, gesamt)"""
    von = utc(von)
    bis = utc(bis) if bis is not None else None
    n = len(R.TIMEFRAMES)
    ez = [(utc(a), float(b) / n) for a, b in einzahlungen]
    buch, kurven = {}, {}
    for tf, t in TR.items():
        tt = t[t.t_in >= von] if len(t) else t
        if not len(tt):
            kurven[tf] = pd.Series([startkapital / n], index=[von]); buch[tf] = pd.DataFrame()
            continue
        kv, b = konto(tt, startkapital / n, ez, kontrakte, bis)
        s = pd.concat([pd.Series([startkapital / n], index=[von]), kv])
        kurven[tf] = s[~s.index.duplicated(keep='last')]
        buch[tf] = b
    idx = sorted(set().union(*[set(s.index) for s in kurven.values()]))
    gesamt = sum(s.reindex(idx).ffill() for s in kurven.values())
    return dict(buchungen=buch, kurven=kurven, gesamt=gesamt)
