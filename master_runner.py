#!/usr/bin/env python3
# master_runner.py
# Orchestriert alle aktiven dnabot-Strategien
# Wird per Cronjob aufgerufen (z.B. alle 15 Minuten für 15m/1h, alle 4h für 4h-Strategien)

import json
import subprocess
import sys
import os
import time
import logging

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = SCRIPT_DIR
sys.path.append(os.path.join(PROJECT_ROOT, 'src'))

os.makedirs(os.path.join(PROJECT_ROOT, 'logs'), exist_ok=True)
log_file = os.path.join(PROJECT_ROOT, 'logs', 'master_runner.log')
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_file),
        logging.StreamHandler()
    ]
)


def _resolve_python_exe():
    """Plattformuebergreifend: Unix-Layout zuerst pruefen (unveraendertes
    Verhalten auf dem Linux-VPS), Windows-Fallback fuer lokale Tests."""
    unix_python = os.path.join(SCRIPT_DIR, '.venv', 'bin', 'python3')
    if os.path.exists(unix_python):
        return unix_python
    return os.path.join(SCRIPT_DIR, '.venv', 'Scripts', 'python.exe')


def _run_auto_optimizer():
    """Startet den Auto-Optimizer-Scheduler (non-blocking, prüft nur ob fällig)."""
    scheduler = os.path.join(SCRIPT_DIR, 'auto_optimizer_scheduler.py')
    if not os.path.exists(scheduler):
        return
    python_exe = _resolve_python_exe()
    try:
        subprocess.Popen(
            [python_exe, scheduler],
            stdout=open(os.path.join(SCRIPT_DIR, 'logs', 'auto_optimizer_trigger.log'), 'a'),
            stderr=subprocess.STDOUT,
        )
        logging.info("Auto-Optimizer-Scheduler gestartet (prüft ob fällig).")
    except Exception as e:
        logging.warning(f"Auto-Optimizer-Scheduler konnte nicht gestartet werden: {e}")


def _record_team(strategies):
    """Teamhistorie: welches Portfolio ab wann live lief (fuer Live-vs-Backtest-Abgleich)."""
    try:
        from dnabot.utils.team_history import record_team, strategy_key
        keys = [strategy_key(s['symbol'], s['timeframe']) for s in strategies
                if isinstance(s, dict) and s.get('active') and s.get('symbol') and s.get('timeframe')]
        if record_team(keys, source='master_runner'):
            logging.info(f"Teamhistorie: neues Team aufgezeichnet ({len(keys)} Strategien).")
    except Exception as e:
        logging.warning(f"Teamhistorie nicht geschrieben: {e}")


def _speicher_frei_mb():
    """MemAvailable in MB (Linux); None, wenn unbekannt (dann keine Bremse)."""
    try:
        with open('/proc/meminfo') as f:
            for z in f:
                if z.startswith('MemAvailable:'):
                    return int(z.split()[1]) // 1024
    except Exception:
        return None
    return None


def _speicher_abwarten(log=print, mindest_mb=1000, max_warten_s=600):
    """Zwilling: nur starten, wenn genug Speicher frei ist (die Echtgeld-Spitze hat Vorrang). Wartet hoechstens
    max_warten_s; False = weiter knapp -> diese Strategie in diesem Lauf auslassen."""
    t0 = time.time()
    while True:
        frei = _speicher_frei_mb()
        if frei is None or frei >= mindest_mb:
            return True
        if time.time() - t0 >= max_warten_s:
            log(f"[ZWILLING] nur {frei} MB frei -- Strategie in diesem Lauf ausgelassen")
            return False
        time.sleep(10)


def _optimierung_laeuft(max_alter_h=12):
    """Name des Bots, dessen Optimierung gerade laeuft, sonst None. Sucht in allen Bot-Ordnern neben diesem (bis 3
    Ebenen tief, ohne versteckte Ordner wie .venv) nach frischen Marken ".*_in_progress" -- erkennt so auch neu
    hinzugekommene Bots. Aelter als 12 h = Rest eines abgebrochenen Laufs (z. B. OOM), zaehlt nicht. Laeuft eine
    Optimierung, setzt die Zwillingsrunde aus: Optimierer und Zwillinge sollen den MiniPC nie gleichzeitig belasten."""
    import glob
    import time as _t
    basis = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for muster in ('*', '*/*', '*/*/*'):
        for p in glob.glob(os.path.join(basis, muster, '.*_in_progress')):
            try:
                if _t.time() - os.path.getmtime(p) < max_alter_h * 3600:
                    return os.path.relpath(p, basis).split(os.sep)[0]
            except OSError:
                pass
    return None


def _zwilling_nacheinander(befehle, env_name, log=print, zeitlimit=300):
    """Papier-Zwilling: run.py je Strategie NACHEINANDER (immer nur ein Prozess, wartet aufs Ende) -- die
    Zwillingsrunde laeuft versetzt per eigenem Cron (master_runner.py --zwilling) und darf den MiniPC zur
    Viertelstunden-Spitze der Echtgeld-Laeufe nicht zusaetzlich belasten (OOM 09.12.2026)."""
    env = dict(os.environ, **{env_name: '1'})
    for name, cmd in befehle:
        log(f"[ZWILLING] {name}")
        if not _speicher_abwarten(log):
            continue
        try:
            subprocess.run(cmd, env=env, timeout=zeitlimit)
        except subprocess.TimeoutExpired:
            log(f"[ZWILLING] {name}: nach {zeitlimit}s abgebrochen")
        except Exception as e:
            log(f"[ZWILLING] {name}: Fehler {e}")


def zwilling_main():
    """Nur der Papier-Zwilling ("echtgeld": {"aktiv": true, "zwilling": true}) -- eigener, versetzter Cron
    (master_runner.py --zwilling), Strategien nacheinander. Kein Optimizer, kein Tagesabgleich, kein Schluessel."""
    with open(os.path.join(SCRIPT_DIR, 'settings.json'), 'r') as f:
        settings = json.load(f)
    eg = settings.get('echtgeld') if isinstance(settings.get('echtgeld'), dict) else {}
    if not (eg.get('aktiv', True) and eg.get('zwilling') is True):
        return
    python_exe = _resolve_python_exe()
    runner_script = os.path.join(SCRIPT_DIR, 'src', 'dnabot', 'strategy', 'run.py')
    befehle = []
    for strat in settings.get('live_trading_settings', {}).get('active_strategies', []):
        if isinstance(strat, dict) and strat.get('active', False) and strat.get('symbol') and strat.get('timeframe'):
            befehle.append((f"{strat['symbol']} ({strat['timeframe']})", strat['timeframe'],
                            [python_exe, runner_script, '--symbol', strat['symbol'], '--timeframe', strat['timeframe']]))
    opt = _optimierung_laeuft()
    if opt:
        # Waehrend einer Optimierung nur Strategien mit frischem Kerzenschluss (30 min: dnabot wertet sonst die letzte
        # Kerze verspaetet aus; die :22-Runde ist die zweite Chance, falls die Kette um :07 laenger braucht)
        from zwilling_takt import waehrend_optimierung
        befehle = waehrend_optimierung(befehle, 30)
        if not befehle:
            print(f"[ZWILLING] Optimierung von {opt} laeuft -- Zwillingsrunde ausgesetzt", flush=True)
            return
        print(f"[ZWILLING] Optimierung von {opt} laeuft -- nur {len(befehle)} Strategie(n) mit frischem "
              f"Kerzenschluss", flush=True)
    _zwilling_nacheinander([(n, c) for n, _tf, c in befehle], 'DNABOT_ZWILLING', log=logging.info)


def main():
    settings_file = os.path.join(SCRIPT_DIR, 'settings.json')
    secret_file = os.path.join(SCRIPT_DIR, 'secret.json')
    runner_script = os.path.join(SCRIPT_DIR, 'src', 'dnabot', 'strategy', 'run.py')

    python_exe = _resolve_python_exe()
    if not os.path.exists(python_exe):
        logging.critical(f"Python-Interpreter nicht gefunden: {python_exe}")
        return

    logging.info("=" * 55)
    logging.info("  dnabot Master Runner — momentum_exit")
    logging.info("=" * 55)

    _run_auto_optimizer()

    # Taeglicher Live-vs-Backtest-Abgleich im Hintergrund (prueft selbst, ob faellig)
    daily_check = os.path.join(SCRIPT_DIR, 'daily_live_vs_backtest_check.py')
    if os.path.exists(daily_check):
        os.makedirs(os.path.join(SCRIPT_DIR, 'logs'), exist_ok=True)
        with open(os.path.join(SCRIPT_DIR, 'logs', 'daily_live_vs_backtest_check.log'), 'a') as log_f:
            subprocess.Popen([python_exe, daily_check], stdout=log_f, stderr=subprocess.STDOUT)

    try:
        with open(settings_file, 'r') as f:
            settings = json.load(f)
        with open(secret_file, 'r') as f:
            secrets = json.load(f)

        if not secrets.get('dnabot'):
            logging.critical("Kein 'dnabot'-Account in secret.json.")
            return

        strategies = settings.get('live_trading_settings', {}).get('active_strategies', [])
        if not strategies:
            logging.warning("Keine aktiven Strategien in settings.json.")
            return
        _record_team(strategies)

        # Papier-Zwilling: NICHT hier, sondern versetzt per eigenem Cron (master_runner.py --zwilling)
        for zwilling in [False]:
            if zwilling:
                logging.info("--- Papier-Zwilling ---")
            env = dict(os.environ, DNABOT_ZWILLING='1' if zwilling else '0')
            for strat in strategies:
                if not isinstance(strat, dict) or not strat.get('active', False):
                    continue

                symbol = strat.get('symbol')
                timeframe = strat.get('timeframe')

                if not symbol or not timeframe:
                    logging.warning(f"Unvollständige Strategie-Info: {strat}")
                    continue

                logging.info(f"Starte{' [ZWILLING]' if zwilling else ''}: {symbol} ({timeframe})")
                cmd = [python_exe, runner_script, '--symbol', symbol, '--timeframe', timeframe]

                try:
                    proc = subprocess.Popen(cmd, env=env)
                    logging.info(f"PID {proc.pid}: {symbol} ({timeframe})")
                    time.sleep(2)
                except Exception as e:
                    logging.error(f"Fehler beim Starten für {symbol}: {e}")

    except FileNotFoundError as e:
        logging.critical(f"Datei nicht gefunden: {e}")
    except json.JSONDecodeError as e:
        logging.critical(f"JSON-Fehler: {e}")
    except Exception as e:
        logging.critical(f"Kritischer Fehler: {e}", exc_info=True)


if __name__ == "__main__":
    if '--zwilling' in sys.argv:
        zwilling_main()
    else:
        main()
