#!/usr/bin/env python3
# master_runner.py
"""
dnabot H76 -- ein Lauf (Cron alle 5 Minuten, 30 s nach dem 5m-Kerzenschluss, unter flock dnabot.lock):

  1. Kerzen aktualisieren: 5m der 14 Handels-Coins, 4h des weiten Pools (nur wenn eine neue 4h-Kerze faellig ist)
  2. H76-Simulation einmal rechnen (src/dnabot/h76/system.py) -- dieselbe Funktion wie Backtest und Tagesabgleich
  3. Echtgeld-Konto abgleichen (Bitget), danach der Papier-Zwilling (artifacts/papier) mit derselben Simulation
  4. Tagesabgleich starten, wenn faellig (daily_live_vs_backtest_check.py, eigene UTC-Stunde)

Schalter in settings.json:
  "h76":      {"start": Kontostart der Buchung (ISO, UTC), "startkapital": USDT, "einzahlungen": [[zeit, USDT], ...]}
  "echtgeld": {"aktiv": true = Echtgeld handeln, "zwilling": true = Papier-Zwilling mitlaufen lassen,
               "papier_startkapital": Startkapital des Zwillings}
Aufruf: master_runner.py [--nur-zwilling]   (--nur-zwilling: nur der Papier-Zwilling, z. B. zum Testen)
"""
import json
import logging
import os
import subprocess
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(SCRIPT_DIR, 'src'))

os.makedirs(os.path.join(SCRIPT_DIR, 'logs'), exist_ok=True)
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s',
                    handlers=[logging.FileHandler(os.path.join(SCRIPT_DIR, 'logs', 'master_runner.log')),
                              logging.StreamHandler()])
for laut in ('ccxt', 'urllib3'):
    logging.getLogger(laut).setLevel(logging.WARNING)
log = logging.getLogger('dnabot')

import pandas as pd  # noqa: E402

from dnabot.h76 import daten, handel, system  # noqa: E402
from dnabot.utils.telegram import send_message  # noqa: E402


def _json(name, standard=None):
    p = os.path.join(SCRIPT_DIR, name)
    if not os.path.exists(p) and standard is not None:
        return standard
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def _python():
    for p in (os.path.join(SCRIPT_DIR, '.venv', 'bin', 'python3'),
              os.path.join(SCRIPT_DIR, '.venv', 'Scripts', 'python.exe')):
        if os.path.exists(p):
            return p
    return sys.executable


def _tagesabgleich_starten():
    try:
        import daily_live_vs_backtest_check as d
        if not d.faellig():
            return
        with open(os.path.join(SCRIPT_DIR, 'logs', 'daily_live_vs_backtest_check.log'), 'a') as f:
            subprocess.Popen([_python(), os.path.join(SCRIPT_DIR, 'daily_live_vs_backtest_check.py')],
                             stdout=f, stderr=subprocess.STDOUT, cwd=SCRIPT_DIR)
        log.info('Tagesabgleich gestartet.')
    except Exception as e:
        log.warning(f'Tagesabgleich nicht gestartet: {e}')


def konten(settings, secrets, nur_zwilling=False):
    """[(zwilling, exchange)] in Reihenfolge Echtgeld -> Zwilling."""
    from dnabot.utils.exchange import Exchange, PapierExchange
    from dnabot.utils.papier_boerse import startkapital, zwilling_aktiv
    eg = settings.get('echtgeld') if isinstance(settings.get('echtgeld'), dict) else {}
    out = []
    if not nur_zwilling and eg.get('aktiv', True):
        acc = (secrets.get('dnabot') or [None])[0]
        if not acc:
            raise RuntimeError("Kein 'dnabot'-Konto in secret.json")
        out.append((False, Exchange(acc)))
    if nur_zwilling or zwilling_aktiv(settings):
        out.append((True, PapierExchange(os.path.join(SCRIPT_DIR, 'artifacts', 'papier'), startkapital(settings))))
    return out


def lauf(nur_zwilling=False):
    t0 = time.time()
    settings = _json('settings.json')
    secrets = _json('secret.json', {'dnabot': [], 'telegram': {}})
    tg = secrets.get('telegram', {})
    jetzt = pd.Timestamp.now(tz='UTC')

    # 1. Kerzen
    ex_pub = daten.oeffentliche_boerse()
    m5, b4, fehler = daten.alle_aktualisieren(int(jetzt.value // 10**6), ex_pub)
    grenze = jetzt.floor('5min')
    fehlt = daten.vollstaendig_bis(m5, b4, grenze)
    if fehlt:                                              # Bitget liefert die eben geschlossene Kerze manchmal spaet
        time.sleep(10)
        m5, b4, fehler2 = daten.alle_aktualisieren(int(pd.Timestamp.now(tz='UTC').value // 10**6), ex_pub)
        fehler += fehler2
        fehlt = daten.vollstaendig_bis(m5, b4, grenze)
    for f in fehler:
        log.error(f'Kerzen: {f}')
    if fehlt:
        log.warning(f"Kerzen bis {grenze:%H:%M} unvollstaendig ({', '.join(fehlt[:8])}) -- keine neuen Einstiege in "
                    f"diesem Lauf (Ausstiege/Stopps laufen weiter).")

    # 2. Simulation (einmal fuer beide Konten)
    TR = system.alle_trades(system.Markt(m5, b4))
    bis = max(d.index[-1] for d in m5.values() if len(d)) + pd.Timedelta(minutes=5)
    KO = system.kontrakte_laden()
    log.info(f'H76-Simulation bis {bis:%d.%m. %H:%M} UTC ({time.time() - t0:.1f}s)')

    # 3. Konten abgleichen
    for zwilling, ex in konten(settings, secrets, nur_zwilling):
        name = 'Zwilling' if zwilling else 'Echtgeld'
        try:
            ke = handel.konto_einstellungen(settings, zwilling)
            kv = system.buchen(TR, ke['start'], ke['startkapital'], ke['einzahlungen'], KO, bis)
            buch = handel.gebucht(kv['buchungen'])
            if not ex.markets:
                log.warning(f'{name}: Maerkte fehlen -- Einstiege erst im naechsten Lauf (innerhalb der Frist).')
            erg = handel.abgleichen(ex, buch, pd.Timestamp.now(tz='UTC'), tg, zwilling,
                                    not fehlt and bool(ex.markets), KO)
            handel.stand_schreiben(zwilling, kv['buchungen'], kv, erg, jetzt, bis)
            log.info(f"{name}: Buchung {kv['gesamt'].iloc[-1]:.2f} USDT | eroeffnet {erg['eroeffnet']} | "
                     f"geschlossen {erg['geschlossen']} | Panzer {erg['panzer']} | verpasst {erg['verpasst']}"
                     + (f" | Hinweise: {'; '.join(erg['warnungen'][:5])}" if erg['warnungen'] else ''))
        except Exception as e:
            log.critical(f'{name}: Abgleich fehlgeschlagen: {e}', exc_info=True)
            if not zwilling:
                send_message(tg.get('bot_token'), tg.get('chat_id'), f'🚨 dnabot H76 {name}: Lauf fehlgeschlagen: {e}')
    log.info(f'Lauf fertig ({time.time() - t0:.1f}s)')


def main():
    unbekannt = [a for a in sys.argv[1:] if a != '--nur-zwilling']
    if unbekannt:
        # z. B. der alte Zwillings-Aufruf aus der Zeitplaner-Kette: nie einen Echtgeld-Lauf ohne dnabot.lock starten
        log.warning(f"Unbekannte Argumente {unbekannt} -- kein Lauf (der Zwilling laeuft im Hauptlauf mit).")
        return
    nur_zwilling = '--nur-zwilling' in sys.argv
    try:
        lauf(nur_zwilling)
    except Exception as e:
        log.critical(f'dnabot H76: Lauf abgebrochen: {e}', exc_info=True)
        try:
            tg = _json('secret.json', {}).get('telegram', {})
            send_message(tg.get('bot_token'), tg.get('chat_id'), f'🚨 dnabot H76: Lauf abgebrochen: {e}')
        except Exception:
            pass
    if not nur_zwilling:
        _tagesabgleich_starten()


if __name__ == '__main__':
    main()
