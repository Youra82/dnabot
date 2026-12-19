#!/usr/bin/env python3
"""
dnabot H76 -- Backtest mit DERSELBEN Simulation wie live (src/dnabot/h76/system.py) auf den Bitget-Kerzen im Cache.

  python3 run_backtest.py                         # ab 01.01.2026, Start 100 USDT, Mengen auf Bitget-Schritte gerundet
  python3 run_backtest.py --von 2025-09-06 --start 400
  python3 run_backtest.py --aktualisieren         # vorher Kerzen nachladen (oeffentlich, kein Schluessel)
  python3 run_backtest.py --csv trades.csv        # gebuchte Trades als CSV
Frueheste Auswertung: ab regeln.EINGESCHWUNGEN_AB (vorher schwingen Genom, Ketten und Gedaechtnis noch ein).
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'src'))

import numpy as np
import pandas as pd

from dnabot.h76 import daten, handel, regeln as R, system


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--von', default='2026-01-01')
    ap.add_argument('--start', type=float, default=100.0)
    ap.add_argument('--ohne-rundung', action='store_true', help='Mengen ungerundet (wie die Forschung)')
    ap.add_argument('--aktualisieren', action='store_true')
    ap.add_argument('--csv')
    a = ap.parse_args()
    von = system.utc(a.von)
    if von < R.EINGESCHWUNGEN_AB:
        sys.exit(f'--von frühestens {R.EINGESCHWUNGEN_AB:%Y-%m-%d} (Datenvorlauf ab {R.DATEN_AB:%Y-%m-%d})')
    if a.aktualisieren:
        m5, b4, fehler = daten.alle_aktualisieren()
        for f in fehler:
            print('Kerzen:', f)
    else:
        m5, b4 = daten.alle_lesen()
    if any(not len(d) for d in m5.values()):
        sys.exit('Kerzen-Cache leer -- erst mit --aktualisieren laden')
    TR = system.alle_trades(system.Markt(m5, b4))
    bis = max(d.index[-1] for d in m5.values()) + pd.Timedelta(minutes=5)
    kv = system.buchen(TR, von, a.start, (), None if a.ohne_rundung else system.kontrakte_laden(), bis)
    b = handel.gebucht(kv['buchungen'])
    e = kv['gesamt']
    zu = b[b.pnl.notna()] if len(b) else b
    print(f"dnabot H76 | ab {von:%d.%m.%Y} bis {bis:%d.%m.%Y %H:%M} UTC | Start {a.start:.2f} USDT"
          f"{' | ungerundet' if a.ohne_rundung else ''}")
    print(f"Ende {e.iloc[-1]:.2f} USDT ({(e.iloc[-1] / a.start - 1) * 100:+.0f} %) | Minimum {e.min():.2f} | "
          f"max. Drawdown {np.max(1 - e / e.cummax()) * 100:.0f} %")
    print(f"Trades gebucht {len(b)} (geschlossen {len(zu)}, Gewinner {int((zu.pnl > 0).sum())}, offen {len(b) - len(zu)}) | "
          f"Long {int((b.seite > 0).sum()) if len(b) else 0} / Short {int((b.seite < 0).sum()) if len(b) else 0}")
    for tf, s in kv['kurven'].items():
        n = len(kv['buchungen'][tf])
        print(f"  Unterkonto {tf}: {s.iloc[-1]:.2f} USDT, {n} Trades")
    if len(zu):
        print('Je Monat (USDT):')
        m = zu.groupby(pd.DatetimeIndex(zu.t_out).strftime('%Y-%m')).pnl.agg(['sum', 'count'])
        for k, r in m.iterrows():
            print(f'  {k}: {r["sum"]:+9.2f}  ({int(r["count"])} Trades)')
    if a.csv and len(b):
        b.to_csv(a.csv, index=False)
        print('CSV:', a.csv)


if __name__ == '__main__':
    main()
