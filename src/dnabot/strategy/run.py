# src/dnabot/strategy/run.py
# Entry Point für eine einzelne dnabot-Strategie (momentum_exit-System)
import os
import sys
import json
import logging
from logging.handlers import RotatingFileHandler
import argparse
import ccxt

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.append(os.path.join(PROJECT_ROOT, 'src'))

from dnabot.utils.exchange import Exchange, PapierExchange

# Papier-Zwilling: der master_runner startet run.py ein zweites Mal mit DNABOT_ZWILLING=1, wenn settings.json
# "echtgeld": {"aktiv": true, "zwilling": true} steht. Dann Papierkonto artifacts/papier statt Bitget-Orders,
# eigener Tracker (artifacts/tracker_zwilling), eigenes Log (*_zwilling.log), kein Telegram, kein Schluessel.
ZWILLING = os.environ.get('DNABOT_ZWILLING') == '1'
from dnabot.utils.telegram import send_message
from dnabot.utils.trade_manager import full_trade_cycle, get_tracker_file_path
from dnabot.utils.guardian import guardian_decorator
from dnabot.utils.strategy_overrides import find_strategy_overrides


def setup_logging(symbol: str, timeframe: str) -> logging.Logger:
    safe_filename = f"{symbol.replace('/', '').replace(':', '')}_{timeframe}" + ('_zwilling' if ZWILLING else '')
    log_dir = os.path.join(PROJECT_ROOT, 'logs')
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, f'dnabot_{safe_filename}.log')

    logger_name = f'dnabot_{safe_filename}'
    logger = logging.getLogger(logger_name)

    if not logger.handlers:
        logger.setLevel(logging.INFO)

        fh = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=3)
        fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
        logger.addHandler(fh)

        ch = logging.StreamHandler()
        ch.setFormatter(logging.Formatter(
            f'%(asctime)s [{safe_filename}] %(levelname)s: %(message)s', datefmt='%H:%M:%S'
        ))
        logger.addHandler(ch)
        logger.propagate = False

    return logger


def load_config(symbol: str, timeframe: str, settings: dict) -> dict:
    """
    Baut die Runtime-Config aus settings.json und Symbol/Timeframe.

    Globale Werte aus risk_settings / momentum_exit_settings werden durch
    per-Strategy-Overrides (risk_overrides / momentum_exit_overrides in
    active_strategies) überschrieben. rr_ratio/trailing/risk_pct kommen zur
    Laufzeit primaer aus dem aktiven Risiko-Gen der RiskGenomeDB (siehe
    momentum_exit_logic.py) -- die Werte hier sind nur der Fallback, falls
    (noch) kein aktives Gen fuer dieses Pair existiert.
    """
    global_risk = settings.get('risk_settings', {})
    global_mom = settings.get('momentum_exit_settings', {})
    overrides = find_strategy_overrides(symbol, timeframe, settings)
    risk_ov = overrides['risk']
    mom_ov = overrides.get('momentum_exit', {})

    return {
        "market": {
            "symbol": symbol,
            "timeframe": timeframe,
        },
        "momentum_exit": {
            "enabled": mom_ov.get('enabled', global_mom.get('enabled', False)),
            "seq_len": mom_ov.get('seq_len', global_mom.get('seq_len', 5)),
        },
        "risk": {
            "risk_per_entry_pct": risk_ov.get('risk_per_entry_pct',
                                   global_risk.get('risk_per_entry_pct', 1.0)),
            "leverage":           risk_ov.get('leverage',
                                   global_risk.get('leverage', 5)),
            "margin_mode":        risk_ov.get('margin_mode',
                                   global_risk.get('margin_mode', 'isolated')),
            "rr_ratio":           risk_ov.get('rr_ratio',
                                   global_risk.get('rr_ratio', 2.0)),
            "trailing_callback_rate_pct": risk_ov.get('trailing_callback_rate_pct',
                                           global_risk.get('trailing_callback_rate_pct', 1.0)),
        },
        "behavior": {
            "use_longs":  risk_ov.get('use_longs', True),
            "use_shorts": risk_ov.get('use_shorts', True),
        },
    }


@guardian_decorator
def run_for_account(account, telegram_config, params, logger):
    symbol = params['market']['symbol']
    timeframe = params['market']['timeframe']
    account_name = account.get('name', 'Standard-Account')

    logger.info(f"--- Starte dnabot (momentum_exit) für {symbol} ({timeframe}) auf Account '{account_name}' ---")

    try:
        if ZWILLING:
            from dnabot.utils.papier_boerse import startkapital
            with open(os.path.join(PROJECT_ROOT, 'settings.json'), 'r') as f:
                settings = json.load(f)
            exchange = PapierExchange(os.path.join(PROJECT_ROOT, 'artifacts', 'papier'), startkapital(settings))
        else:
            exchange = Exchange(account)
        full_trade_cycle(exchange, params, telegram_config, logger)
    except ccxt.AuthenticationError:
        logger.critical("Authentifizierungsfehler! API-Schlüssel prüfen!")
        raise
    except Exception as e:
        logger.error(f"Unerwarteter Fehler für {symbol}: {e}", exc_info=True)
        raise


def main():
    parser = argparse.ArgumentParser(description="dnabot momentum_exit Trading-Skript")
    parser.add_argument('--symbol', required=True, type=str, help="Handelspaar (z.B. BTC/USDT:USDT)")
    parser.add_argument('--timeframe', required=True, type=str, help="Zeitrahmen (z.B. 4h)")
    args = parser.parse_args()

    symbol = args.symbol
    timeframe = args.timeframe
    logger = setup_logging(symbol, timeframe)

    try:
        with open(os.path.join(PROJECT_ROOT, 'settings.json'), 'r') as f:
            settings = json.load(f)

        if ZWILLING:                       # Papier-Zwilling: kein Schluessel, kein Telegram
            secrets = {'dnabot': [{'name': 'Zwilling'}], 'telegram': {}}
        else:
            with open(os.path.join(PROJECT_ROOT, 'secret.json'), 'r') as f:
                secrets = json.load(f)

        params = load_config(symbol, timeframe, settings)
        logger.info(f"Config geladen für {symbol} ({timeframe}).")

        accounts_to_run = secrets.get('dnabot', [])
        telegram_config = secrets.get('telegram', {})

        if not accounts_to_run:
            logger.critical("Keine Account-Konfigurationen unter 'dnabot' in secret.json gefunden.")
            sys.exit(1)

    except FileNotFoundError as e:
        logger.critical(f"Kritische Datei nicht gefunden: {e}")
        sys.exit(1)
    except json.JSONDecodeError as e:
        logger.critical(f"JSON-Fehler: {e}")
        sys.exit(1)

    for account in accounts_to_run:
        try:
            run_for_account(account, telegram_config, params, logger)
        except Exception as e:
            logger.error(f"Schwerwiegender Fehler für Account {account.get('name', '?')}: {e}", exc_info=True)
            sys.exit(1)

    logger.info(f">>> dnabot-Lauf für {symbol} ({timeframe}) abgeschlossen <<<")


if __name__ == "__main__":
    main()
