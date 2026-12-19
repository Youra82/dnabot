#!/bin/bash
# show_results.sh -- dnabot H76: Backtest mit derselben Simulation wie live (Kerzen werden vorher nachgeladen)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
if [ -f .venv/bin/python3 ]; then PY=.venv/bin/python3; else PY=.venv/Scripts/python.exe; fi
read -p "Start-Datum [2026-01-01]: " VON; VON=${VON:-2026-01-01}
read -p "Startkapital USDT [100]: " KAP; KAP=${KAP:-100}
"$PY" run_backtest.py --aktualisieren --von "$VON" --start "$KAP"
