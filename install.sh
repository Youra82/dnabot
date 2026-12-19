#!/bin/bash
# install.sh — Erstinstallation des dnabot auf dem VPS
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "============================================================"
echo "  dnabot — Installation"
echo "============================================================"

# Python venv erstellen
if [ ! -d ".venv" ]; then
    echo "Erstelle virtuelle Umgebung..."
    python3 -m venv .venv
fi

echo "Installiere Abhängigkeiten..."
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

# Ordner anlegen
mkdir -p artifacts/h76 artifacts/cache/h76 logs

# Skripte ausführbar machen
chmod +x *.sh

# secret.json prüfen
if [ ! -f "secret.json" ]; then
    cp secret.json.example secret.json
    echo ""
    echo "WICHTIG: secret.json wurde erstellt."
    echo "         Bitte mit echten API-Keys befüllen!"
fi

echo ""
echo "Installation abgeschlossen!"
echo ""
echo "Nächste Schritte:"
echo "  1. secret.json mit API-Keys befüllen"
echo "  2. settings.json: h76.start (Kontostart, UTC) und h76.startkapital (Kontostand) setzen"
echo "  3. Kerzen laden (einmalig, dauert): .venv/bin/python3 run_backtest.py --aktualisieren"
echo "  4. Cronjob einrichten (alle 5 Minuten, 30 s nach dem Kerzenschluss):"
echo "     */5 * * * * /usr/bin/flock -n $SCRIPT_DIR/dnabot.lock /bin/sh -c \"sleep 30; cd $SCRIPT_DIR && .venv/bin/python3 master_runner.py >> logs/cron.log 2>&1\""
