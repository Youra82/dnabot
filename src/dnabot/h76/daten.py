# src/dnabot/h76/daten.py
"""
dnabot H76 -- Kerzenspeicher (oeffentliche Bitget-Daten, kein Schluessel).

  artifacts/cache/h76/m5/<COIN>.npz   5m-Kerzen der 14 Handels-Coins (daraus 6h/4h/2h/1h und das Genom)
  artifacts/cache/h76/b4/<COIN>.npz   4h-Kerzen der 69 Coins des weiten Pools (W-Merkmal)

Reine numpy-Arrays (zeit_ms = Kerzenbeginn UTC, ohlcv), nur ABGESCHLOSSENE Kerzen, ab regeln.DATEN_AB. Beim ersten Lauf
wird die Historie geladen, danach nur die neuen Kerzen (die letzte gespeicherte wird ueberlappend neu geholt).
Live, Zwilling, Backtest und Tagesabgleich lesen dieselben Dateien.
"""
import logging
import os
import time

import ccxt
import numpy as np
import pandas as pd

from dnabot.h76 import regeln as R

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
CACHE_DIR = os.path.join(PROJECT_ROOT, 'artifacts', 'cache', 'h76')
SPALTEN = ['open', 'high', 'low', 'close', 'volume']
TF_MS = {'5m': 300_000, '4h': 14_400_000}
ORDNER = {'5m': 'm5', '4h': 'b4'}
SEITE = 200                                   # Kerzen je Abruf (Bitget history-candles)
log = logging.getLogger(__name__)


def oeffentliche_boerse():
    ex = ccxt.bitget({'options': {'defaultType': 'swap'}, 'enableRateLimit': True})
    # ccxt 4.3.5 waehlt fuer manche Zeitraeume den 'candles'-Endpunkt, der fuer alte startTime leer antwortet
    # (Memory bugfix_ccxt435_bitget_recent_endpoint_empty) -> Werte von ccxt 4.5.35 erzwingen.
    ex.options.setdefault('fetchOHLCV', {})
    for name in ('maxDaysPerTimeframe', 'maxRecentDaysPerTimeframe'):
        ex.options['fetchOHLCV'][name] = {'1m': 1, '3m': 1, '5m': 1, '15m': 30, '30m': 30, '1h': 60, '2h': 120,
                                          '4h': 240, '6h': 360, '12h': 720, '1d': 1440, '3d': 1440, '1w': 1440,
                                          '1M': 1440}
    return ex


def _pfad(coin, tf, cache_dir):
    return os.path.join(cache_dir, ORDNER[tf], f'{coin}.npz')


def lesen(coin: str, tf: str = '5m', cache_dir: str = CACHE_DIR) -> pd.DataFrame:
    p = _pfad(coin, tf, cache_dir)
    if not os.path.exists(p):
        return pd.DataFrame(columns=SPALTEN, dtype=float, index=pd.DatetimeIndex([], tz='UTC'))
    with np.load(p, allow_pickle=False) as z:
        idx = pd.to_datetime(z['zeit_ms'], unit='ms', utc=True)
        return pd.DataFrame(z['ohlcv'], index=idx, columns=SPALTEN)


def schreiben(coin, tf, df, cache_dir=CACHE_DIR):
    p = _pfad(coin, tf, cache_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + '.tmp.npz'
    zeit_ms = df.index.values.astype('datetime64[ms]').astype(np.int64)
    np.savez(tmp, zeit_ms=zeit_ms, ohlcv=df[SPALTEN].to_numpy(dtype=np.float64))
    os.replace(tmp, p)


def _abrufen(ex, coin, tf, seit_ms, jetzt_ms):
    """Kerzen ab seit_ms bis zur letzten ABGESCHLOSSENEN Kerze (ueberlappend paginiert)."""
    step = TF_MS[tf]
    rows, since, letzte, fehler = [], seit_ms, None, 0
    while since < jetzt_ms:
        try:
            # eine Kerze frueher anfragen: Bitgets 'candles'-Endpunkt behandelt startTime mit endTime exklusiv
            # (Memory infra_bitget_v2_candles_last_1000) -- gefiltert wird auf >= since
            o = ex.fetch_ohlcv(R.symbol(coin), tf, since - step, SEITE)
        except (ccxt.NetworkError, ccxt.ExchangeNotAvailable) as e:
            fehler += 1
            if fehler > 5:
                raise
            log.warning(f'Kerzen {coin} {tf}: {type(e).__name__} -- Versuch {fehler}/5')
            time.sleep(2 * fehler)
            continue
        fehler = 0
        o = [c for c in o if c[0] >= since and (letzte is None or c[0] > letzte)]
        if not o:
            if letzte is None and since + SEITE * step < jetzt_ms:   # vor der Listung: Fenster weiterschieben
                since += SEITE * step
                continue
            break
        rows += o
        letzte = o[-1][0]
        since = letzte
        if letzte + step >= jetzt_ms:
            break
    rows = [r for r in rows if r[0] + step <= jetzt_ms]                 # laufende Kerze weg
    df = pd.DataFrame(rows, columns=['ts'] + SPALTEN)
    df.index = pd.to_datetime(df.pop('ts'), unit='ms', utc=True)
    return df.astype(float)


def aktualisieren(coin: str, tf: str, ex=None, jetzt_ms: int | None = None, cache_dir: str = CACHE_DIR) -> pd.DataFrame:
    ex = ex or oeffentliche_boerse()
    jetzt_ms = jetzt_ms or ex.milliseconds()
    alt = lesen(coin, tf, cache_dir)
    if len(alt) and int(alt.index[-1].value // 10**6) + 2 * TF_MS[tf] > jetzt_ms:
        return alt                                                       # keine neue abgeschlossene Kerze moeglich
    seit = int(alt.index[-1].value // 10**6) if len(alt) else int(R.DATEN_AB.value // 10**6)
    neu = _abrufen(ex, coin, tf, seit, jetzt_ms)
    df = pd.concat([alt, neu]) if len(alt) else neu
    df = df[~df.index.duplicated(keep='last')].sort_index()
    df = df[df.index >= R.DATEN_AB]
    if len(neu) or not len(alt):
        schreiben(coin, tf, df, cache_dir)
    return df


def luecken(df: pd.DataFrame, tf: str) -> int:
    """Anzahl fehlender Kerzen innerhalb der Reihe (Bitget-Wartung kann echte Luecken haben)."""
    if len(df) < 2:
        return 0
    d = np.diff(df.index.values.astype('datetime64[ms]').astype(np.int64))
    return int(((d // TF_MS[tf]) - 1).clip(min=0).sum())


def alle_aktualisieren(jetzt_ms=None, ex=None, cache_dir=CACHE_DIR, breit=True):
    """-> (m5 {coin: df}, b4 {coin: df}, fehler [str]). Ein Coin mit Abruffehler kommt mit altem Stand + Meldung."""
    ex = ex or oeffentliche_boerse()
    jetzt_ms = jetzt_ms or ex.milliseconds()
    m5, b4, fehler = {}, {}, []
    for c in R.COINS:
        try:
            m5[c] = aktualisieren(c, '5m', ex, jetzt_ms, cache_dir)
        except Exception as e:
            fehler.append(f'{c} 5m: {e}')
            m5[c] = lesen(c, '5m', cache_dir)
    for c in R.BREIT:
        if not breit:
            b4[c] = lesen(c, '4h', cache_dir)
            continue
        try:
            b4[c] = aktualisieren(c, '4h', ex, jetzt_ms, cache_dir)
        except Exception as e:
            fehler.append(f'{c} 4h: {e}')
            b4[c] = lesen(c, '4h', cache_dir)
    return m5, b4, fehler


def alle_lesen(cache_dir=CACHE_DIR):
    return ({c: lesen(c, '5m', cache_dir) for c in R.COINS}, {c: lesen(c, '4h', cache_dir) for c in R.BREIT})


def vollstaendig_bis(m5: dict, b4: dict, grenze: pd.Timestamp) -> list:
    """Coins, deren Kerzen nicht bis zur Grenze reichen (5m: letzte Kerze endet an der Grenze; 4h-Pool: die zur letzten
    4h-Grenze <= grenze gehoerende Kerze ist da -- nur Coins, die schon Kerzen haben)."""
    fehlt = []
    for c, d in m5.items():
        if not len(d) or d.index[-1] + pd.Timedelta(minutes=5) < grenze:
            fehlt.append(c)
    g4 = grenze.floor('4h')
    for c, d in b4.items():
        if len(d) and d.index[-1] + pd.Timedelta(hours=4) < g4 and d.index[-1] > g4 - pd.Timedelta(days=3):
            fehlt.append(f'{c}(4h)')
    return fehlt
