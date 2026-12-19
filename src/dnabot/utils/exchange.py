# src/dnabot/utils/exchange.py
# Adaptiert aus dbot — nur Namespace geändert
import ccxt
import pandas as pd
from datetime import datetime, timezone
import logging
import time
from typing import Optional
import os
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.append(os.path.join(PROJECT_ROOT, 'src'))

logger = logging.getLogger(__name__)


class Exchange:
    def __init__(self, account_config):
        self.account = account_config
        self.exchange = getattr(ccxt, 'bitget')({
            'apiKey': self.account.get('apiKey'),
            'secret': self.account.get('secret'),
            'password': self.account.get('password'),
            'options': {'defaultType': 'swap'},
            'enableRateLimit': True,
        })
        # Swap-Maerkte brauchen keine Spot-Waehrungsliste (GET spot/public/coins): faellt sie aus, scheiterte
        # sonst das ganze load_markets (Mini-PC 19.12.2026 18:36 UTC).
        self.exchange.has['fetchCurrencies'] = False
        self.markets = {}
        for versuch in range(3):
            try:
                self.markets = self.exchange.load_markets()
                logger.info("Märkte geladen.")
                break
            except Exception as e:
                logger.critical(f"Märkte konnten nicht geladen werden (Versuch {versuch + 1}/3): {e}")
                time.sleep(2)

    def fetch_recent_ohlcv(self, symbol, timeframe, limit=1000):
        """Laedt die letzten `limit` Kerzen ueber Vorwaerts-Paginierung ab einem berechneten Startzeitpunkt.

        Frueher wurde rueckwaerts paginiert und dabei angenommen, dass jeder `since`-Call
        BATCH=1000 Kerzen zurueckliefert. Bitget liefert pro Call aber oft nur ~90-100 Kerzen,
        wodurch der Rueckwaerts-Sprung `oldest_ts - timeframe_ms * BATCH` stillschweigend
        Luecken von Monaten/Jahren in die Historie riss (betraf u.a. trade_manager.py's
        Live-Signalberechnung mit FETCH_LIMIT=200 -- ATR und Gen-Sequenz liefen auf
        luecken behafteten Daten). Vorwaerts-Paginierung ist unabhaengig von der
        tatsaechlichen Chunk-Groesse korrekt, weil `since` immer exakt an die zuletzt
        erhaltene Kerze anschliesst.
        """
        if not self.markets:
            return pd.DataFrame()

        timeframe_ms = self.exchange.parse_timeframe(timeframe) * 1000
        since = self.exchange.milliseconds() - timeframe_ms * limit
        all_ohlcv = []
        fetch_limit = 200

        while since < self.exchange.milliseconds():
            try:
                ohlcv = self.exchange.fetch_ohlcv(symbol, timeframe, since, fetch_limit)
                if not ohlcv:
                    logger.warning(
                        f"fetch_recent_ohlcv {symbol} ({timeframe}): leere Antwort ab "
                        f"{pd.Timestamp(since, unit='ms', tz='UTC')} — breche ab "
                        f"({len(all_ohlcv)} Kerzen bereits geladen)."
                    )
                    break
                all_ohlcv.extend(ohlcv)
                # +1ms statt +timeframe_ms: Bitgets `since` ist exklusiv (timestamp > since),
                # ein voller Timeframe-Schritt trifft exakt die naechste Kerze und ueberspringt sie.
                since = ohlcv[-1][0] + 1
                time.sleep(self.exchange.rateLimit / 1000)
            except ccxt.RateLimitExceeded:
                time.sleep(5)
            except Exception as e:
                logger.error(f"Fehler beim Laden von OHLCV für {symbol}: {e}")
                time.sleep(1)
                break

        if not all_ohlcv:
            return pd.DataFrame()

        df = pd.DataFrame(all_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms', utc=True)
        df.set_index('timestamp', inplace=True)
        df.sort_index(inplace=True)
        df = df[~df.index.duplicated(keep='last')]
        if len(df) > limit:
            df = df.iloc[-limit:]
        return df

    def _probe_next_available_ts(self, symbol, timeframe, from_ts, upper_bound_ts, tf_ms):
        """Sucht den naechsten Zeitpunkt >= from_ts, an dem Bitget wieder Kerzen liefert.

        Erst exponentiell wachsende Schritte vorwaerts tasten, bis irgendwo wieder Daten
        auftauchen, dann per Bisektion zwischen letztem leeren und erstem gefundenen Punkt
        die genaue Grenze eingrenzen. Praeziser und mit weniger Requests als ein blindes
        Ueberspringen in festen Schritten. Gibt None zurueck, wenn bis upper_bound_ts nirgends
        mehr Daten zu finden sind.
        """
        lo = from_ts
        hi = from_ts
        step = tf_ms * 200
        found_hi = None
        while hi < upper_bound_ts:
            hi = min(hi + step, upper_bound_ts)
            try:
                probe = self.exchange.fetch_ohlcv(symbol, timeframe, hi, 5)
            except Exception:
                probe = None
            time.sleep(0.5)
            if probe:
                found_hi = hi
                break
            lo = hi
            step *= 2
        if found_hi is None:
            return None
        for _ in range(12):
            if found_hi - lo <= tf_ms:
                break
            mid = lo + (found_hi - lo) // 2
            try:
                probe = self.exchange.fetch_ohlcv(symbol, timeframe, mid, 5)
            except Exception:
                probe = None
            time.sleep(0.5)
            if probe:
                found_hi = mid
            else:
                lo = mid
        return found_hi

    def fetch_historical_ohlcv(self, symbol, timeframe, start_date_str, end_date_str, quiet=False):
        """
        quiet=True unterdrueckt die routinemaessigen Fortschritts-Logs (nicht
        die Fehler-Logs) -- fuer backtester.py::LazyFineData, das diese
        Funktion pro Kalendertag einzeln aufruft (potenziell hunderte Male
        pro Backtest fuer die Intrabar-Trailing-Simulation) und sonst die
        Konsole mit hunderten Zeilen fuer triviale 1-Tages-Fenster zuspammt.
        Der normale Mehrtage-Bulk-Download (scan_and_learn.py etc.) bleibt
        unveraendert sichtbar -- dort ist jede Zeile echter Fortschritt.
        """
        if not self.markets:
            return pd.DataFrame()
        start_ts = int(self.exchange.parse8601(start_date_str + 'T00:00:00Z'))
        end_ts = int(self.exchange.parse8601(end_date_str + 'T23:59:59Z'))
        tf_ms = self.exchange.parse_timeframe(timeframe) * 1000
        all_ohlcv = []
        current_ts = start_ts
        if not quiet:
            logger.info(f"Historischer Download: {symbol} ({timeframe}) | {start_date_str} → {end_date_str}")

        # Schutz gegen Endlosschleife (uebernommen von ltbbot/titanbot exchange.py):
        # manche Exchange-Fehler (z.B. Bitget 40017 bei der noch nicht abgeschlossenen
        # aktuellsten Kerze) kommen als Exception statt als leere Antwort und wuerden
        # sonst auf demselben current_ts ewig retryt werden. Zaehler wird bei jedem
        # erfolgreichen Chunk zurueckgesetzt.
        max_retries = 5
        retries = 0

        while current_ts < end_ts and retries < max_retries:
            try:
                ohlcv = self.exchange.fetch_ohlcv(symbol, timeframe, current_ts, 200)
                if not ohlcv:
                    # Kein Datenloch, sondern schlicht die Gegenwart erreicht (die aktuelle
                    # Kerze ist noch nicht abgeschlossen / es gibt keine Zukunfts-Kerzen) -
                    # sauber beenden statt sinnlos in die Zukunft zu "ueberspringen".
                    now_ms = self.exchange.milliseconds()
                    if current_ts >= now_ms - tf_ms:
                        if not quiet:
                            logger.info(
                                f"Historischer Download {symbol} ({timeframe}) erreicht Gegenwart bei "
                                f"{pd.Timestamp(current_ts, unit='ms', tz='UTC').date()} — keine weiteren Kerzen verfuegbar."
                            )
                        break
                    # Bitget hat manche Fenster in der eigenen Historie schlicht nicht gespeichert
                    # (bestaetigt per Tages-Sweep: BTC 1h fehlt komplett vom 2026-04-18 bis
                    # 2026-05-10, exakt 23 Tage - davor und danach sind Daten regulaer abrufbar).
                    # Statt blind in festen Schritten zu springen: aktiv nach dem naechsten
                    # verfuegbaren Datenpunkt suchen (exponentiell + Bisektion).
                    skip_from = pd.Timestamp(current_ts, unit='ms', tz='UTC').date()
                    if not quiet:
                        logger.warning(
                            f"Leere Antwort {symbol} ({timeframe}) ab {skip_from} — "
                            f"suche naechsten verfuegbaren Zeitpunkt..."
                        )
                    next_ts = self._probe_next_available_ts(
                        symbol, timeframe, current_ts, min(end_ts, now_ms), tf_ms
                    )
                    if next_ts is None:
                        if not quiet:
                            logger.warning(
                                f"Historischer Download {symbol} ({timeframe}) vorzeitig beendet bei "
                                f"{skip_from} (Ziel: {end_date_str}) — keine weiteren Daten bis Zieldatum gefunden."
                            )
                        break
                    current_ts = next_ts
                    if not quiet:
                        logger.info(
                            f"{symbol} ({timeframe}): Daten wieder verfuegbar ab "
                            f"{pd.Timestamp(current_ts, unit='ms', tz='UTC').date()}."
                        )
                    continue
                ohlcv = [c for c in ohlcv if c[0] <= end_ts]
                if not ohlcv:
                    if not quiet:
                        logger.warning(
                            f"Historischer Download {symbol} ({timeframe}) vorzeitig beendet bei "
                            f"{pd.Timestamp(current_ts, unit='ms', tz='UTC').date()} (Ziel: {end_date_str}) "
                            f"— Antwort sprang über Zieldatum hinaus."
                        )
                    break
                all_ohlcv.extend(ohlcv)
                # +1ms statt +tf_ms: Bitgets `since` ist exklusiv (timestamp > since),
                # ein voller Timeframe-Schritt trifft exakt die naechste Kerze und
                # ueberspringt sie -- derselbe Off-by-one wie in fetch_recent_ohlcv()
                # oben (dort bereits gefixt), hier bisher unangetastet.
                current_ts = ohlcv[-1][0] + 1
                retries = 0
                time.sleep(self.exchange.rateLimit / 1000)
            except ccxt.RateLimitExceeded:
                retries += 1
                time.sleep(10)
            except ccxt.BadSymbol as e:
                logger.error(f"Symbol nicht auf Bitget verfügbar: {e}")
                return None
            except Exception as e:
                if 'does not have market symbol' in str(e):
                    logger.error(f"Symbol nicht auf Bitget verfügbar: {e}")
                    return None
                retries += 1
                logger.error(f"Fehler beim historischen Download ({retries}/{max_retries}): {e}")
                time.sleep(5)

        if retries >= max_retries:
            logger.error(
                f"Abbruch: {max_retries}x hintereinander fehlgeschlagen bei current_ts={current_ts} "
                f"({pd.Timestamp(current_ts, unit='ms', tz='UTC')}). Gebe bisher geladene Daten zurück (falls vorhanden)."
            )

        if all_ohlcv:
            df = pd.DataFrame(all_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms', utc=True)
            df.set_index('timestamp', inplace=True)
        else:
            df = pd.DataFrame(columns=['open', 'high', 'low', 'close', 'volume'])
            df.index = pd.DatetimeIndex([], tz='UTC', name='timestamp')

        if df.empty:
            return pd.DataFrame()
        df.sort_index(inplace=True)
        df = df[~df.index.duplicated(keep='last')]
        if not quiet:
            logger.info(f"Geladen: {len(df)} Kerzen für {symbol}")
        return df

    def fetch_ticker(self, symbol):
        if not self.markets:
            return None
        try:
            return self.exchange.fetch_ticker(symbol)
        except Exception as e:
            logger.error(f"Ticker-Fehler {symbol}: {e}")
            raise

    def fetch_min_amount_tradable(self, symbol: str) -> float:
        if not self.markets:
            return 0.0
        try:
            if symbol not in self.markets:
                self.markets = self.exchange.load_markets()
            min_amount = self.markets[symbol].get('limits', {}).get('amount', {}).get('min')
            return float(min_amount) if min_amount is not None else 0.0
        except Exception as e:
            logger.error(f"Fehler min_amount {symbol}: {e}")
            return 0.0

    def amount_to_precision(self, symbol: str, amount: float) -> str:
        try:
            return self.exchange.amount_to_precision(symbol, amount)
        except Exception:
            return str(amount)

    def price_to_precision(self, symbol: str, price: float) -> str:
        try:
            return self.exchange.price_to_precision(symbol, price)
        except Exception:
            return str(price)

    def fetch_balance_usdt(self) -> float:
        if not self.markets:
            return 0.0
        try:
            params = {'marginCoin': 'USDT', 'productType': 'USDT-FUTURES'}
            balance = self.exchange.fetch_balance(params=params)
            usdt = 0.0
            if 'USDT' in balance and balance['USDT'].get('free') is not None:
                usdt = float(balance['USDT']['free'])
            elif 'info' in balance and isinstance(balance['info'], list):
                for a in balance['info']:
                    if a.get('marginCoin') == 'USDT':
                        usdt = float(a.get('available', 0.0))
                        break
            logger.info(f"USDT-Guthaben: {usdt:.2f}")
            return usdt
        except Exception as e:
            logger.error(f"Fehler beim Abrufen des Guthabens: {e}", exc_info=True)
            return 0.0

    def fetch_open_positions(self, symbol):
        if not self.markets:
            return []
        try:
            params = {'productType': 'USDT-FUTURES', 'marginCoin': 'USDT'}
            positions = self.exchange.fetch_positions([symbol], params=params)
            open_pos = []
            for p in positions:
                try:
                    size_key = 'contracts' if 'contracts' in p else 'contractSize'
                    contracts = p.get(size_key)
                    if contracts is not None and abs(float(contracts)) > 1e-9:
                        open_pos.append(p)
                    elif p.get('initialMargin', 0) > 0:
                        open_pos.append(p)
                except Exception:
                    continue
            return open_pos
        except Exception as e:
            logger.error(f"Fehler bei offenen Positionen {symbol}: {e}", exc_info=True)
            return []

    def fetch_all_positions(self):
        """Alle offenen Positionen des Kontos (H76-Abgleich). Wirft bei API-Fehler."""
        params = {'productType': 'USDT-FUTURES', 'marginCoin': 'USDT'}
        return [p for p in self.exchange.fetch_positions(None, params=params)
                if abs(float(p.get('contracts') or 0)) > 1e-12]

    def fetch_open_trigger_orders_streng(self, symbol: str):
        """Offene Trigger-Orders (normal_plan) eines Symbols. Wirft bei API-Fehler: der H76-Abgleich darf eine
        fehlende Antwort nie als 'keine Stopps mehr da' lesen."""
        return self.exchange.fetch_open_orders(symbol, params={'stop': True, 'productType': 'USDT-FUTURES'})

    def konto_usdt(self) -> dict:
        """{'frei', 'gesamt'} (gesamt = Kontowert inkl. offener Gewinne/Verluste). Wirft bei API-Fehler."""
        b = self.exchange.fetch_balance(params={'marginCoin': 'USDT', 'productType': 'USDT-FUTURES'})
        u = b.get('USDT') or {}
        return {'frei': float(u.get('free') or 0.0), 'gesamt': float(u.get('total') or 0.0)}

    def fetch_open_orders(self, symbol: str):
        if not self.markets:
            return []
        try:
            return self.exchange.fetch_open_orders(symbol, params={'stop': False, 'productType': 'USDT-FUTURES'})
        except Exception as e:
            logger.error(f"Fehler open orders {symbol}: {e}")
            return []

    def fetch_open_trigger_orders(self, symbol: str):
        if not self.markets:
            return []
        try:
            orders = self.exchange.fetch_open_orders(symbol, params={'stop': True, 'productType': 'USDT-FUTURES'})
        except Exception as e:
            logger.error(f"Fehler trigger orders {symbol}: {e}")
            return []

        # Trailing-Stop-Orders (planType=track_plan) werden von Bitget getrennt verwaltet
        # und erscheinen möglicherweise nicht im generischen stop=True Aufruf.
        try:
            trailing = self.exchange.fetch_open_orders(
                symbol, params={'stop': True, 'productType': 'USDT-FUTURES', 'planType': 'track_plan'}
            )
            seen_ids = {o['id'] for o in orders}
            for o in trailing:
                if o['id'] not in seen_ids:
                    orders.append(o)
        except Exception:
            pass

        return orders

    def fetch_recent_closed_market_orders(self, symbol: str, limit: int = 10):
        """Holt zuletzt ausgeführte Market-Orders (OHNE stop=True).
        Bitget Trailing Stop führt eine Market-Order aus — diese erscheint hier."""
        if not self.markets:
            return []
        try:
            return self.exchange.fetchClosedOrders(
                symbol, limit=limit,
                params={'stop': False, 'productType': 'USDT-FUTURES'}
            )
        except Exception as e:
            logger.error(f"Fehler fetch closed market orders {symbol}: {e}")
            return []

    def cancel_order(self, id: str, symbol: str):
        if not self.markets:
            return None
        try:
            return self.exchange.cancel_order(id, symbol, params={'stop': False, 'productType': 'USDT-FUTURES'})
        except ccxt.OrderNotFound:
            return None
        except Exception as e:
            logger.error(f"Fehler cancel order {id}: {e}")
            raise

    def cancel_trigger_order(self, id: str, symbol: str):
        if not self.markets:
            return None
        try:
            return self.exchange.cancel_order(id, symbol, params={'stop': True, 'productType': 'USDT-FUTURES'})
        except ccxt.OrderNotFound:
            return None
        except Exception as e:
            logger.error(f"Fehler cancel trigger {id}: {e}")
            raise

    def cancel_all_orders_for_symbol(self, symbol):
        if not self.markets:
            return 0
        count = 0
        # Phase 1: Batch-Cancel (normal + trigger)
        for stop_flag in [False, True]:
            try:
                self.exchange.cancel_all_orders(symbol, params={'productType': 'USDT-FUTURES', 'stop': stop_flag})
                count += 1
                time.sleep(0.5)
            except ccxt.ExchangeError as e:
                if any(x in str(e) for x in ['Order not found', 'no order to cancel', '22001']):
                    pass
                else:
                    logger.error(f"Fehler cancel_all (stop={stop_flag}): {e}")
            except Exception as e:
                logger.error(f"Unerwarteter Fehler cancel_all: {e}")
        # Phase 2: Zombie-Killer — einzelne verbleibende Trigger-Orders gezielt löschen
        try:
            open_triggers = self.fetch_open_trigger_orders(symbol)
            for order in open_triggers:
                try:
                    self.exchange.cancel_order(order['id'], symbol, params={'stop': True, 'productType': 'USDT-FUTURES'})
                    count += 1
                    time.sleep(0.1)
                except ccxt.OrderNotFound:
                    pass
                except Exception as e:
                    logger.warning(f"Zombie-Killer: Konnte Order {order['id']} nicht löschen: {e}")
        except Exception as e:
            logger.error(f"Zombie-Killer Fehler beim Abrufen der Trigger-Orders: {e}")
        return count

    def set_margin_mode(self, symbol, margin_mode='isolated'):
        if not self.markets: return
        margin_mode_lower = margin_mode.lower()
        if margin_mode_lower not in ['isolated', 'cross']:
            logger.error(f"Ungültiger Margin-Modus: {margin_mode}.")
            return
        try:
            params = {'productType': 'USDT-FUTURES', 'marginCoin': 'USDT'}
            self.exchange.set_margin_mode(margin_mode_lower, symbol, params=params)
            logger.info(f"Margin-Modus für {symbol} auf '{margin_mode_lower}' gesetzt.")
        except ccxt.ExchangeError as e:
            if 'Margin mode is the same' in str(e) or 'margin mode is not changed' in str(e).lower() or '40051' in str(e):
                logger.debug(f"Margin-Modus für {symbol} ist bereits '{margin_mode_lower}'.")
            else:
                logger.error(f"Fehler beim Setzen des Margin-Modus für {symbol}: {e}")
        except Exception as e:
            logger.error(f"Unerwarteter Fehler beim Setzen des Margin-Modus für {symbol}: {e}")

    def set_leverage(self, symbol, leverage, margin_mode='isolated'):
        if not self.markets: return
        try:
            leverage = int(leverage)
            params = {'productType': 'USDT-FUTURES', 'marginCoin': 'USDT', 'marginMode': margin_mode.lower()}
            self.exchange.set_leverage(leverage, symbol, params=params)
            logger.info(f"Hebel für {symbol} ({margin_mode}) auf {leverage}x gesetzt.")
        except ccxt.ExchangeError as e:
            if 'Leverage not changed' in str(e) or 'leverage is not modified' in str(e).lower() or '40052' in str(e):
                logger.debug(f"Hebel für {symbol} ist bereits {leverage}x.")
            else:
                logger.error(f"Fehler beim Setzen des Hebels für {symbol}: {e}")
        except Exception as e:
            logger.error(f"Unerwarteter Fehler beim Setzen des Hebels für {symbol}: {e}")

    def place_market_order(self, symbol: str, side: str, amount: float, reduce: bool = False, margin_mode: str = 'isolated', params={}):
        if not self.markets:
            return None
        try:
            p = {'reduceOnly': reduce, 'productType': 'USDT-FUTURES', 'marginCoin': 'USDT', 'marginMode': margin_mode, **params}
            amount_str = self.amount_to_precision(symbol, amount)
            logger.info(f"Market Order: {side.upper()} {amount_str} {symbol}")
            return self.exchange.create_order(symbol, 'market', side, float(amount_str), params=p)
        except Exception as e:
            logger.error(f"Fehler market order {symbol}: {e}", exc_info=True)
            raise

    def place_trigger_market_order(self, symbol: str, side: str, amount: float,
                                    trigger_price: float, reduce: bool = False, params={}):
        if not self.markets:
            return None
        try:
            amount_str = self.amount_to_precision(symbol, amount)
            trigger_str = self.price_to_precision(symbol, trigger_price)
            p = {'triggerPrice': trigger_str, 'reduceOnly': reduce, 'productType': 'USDT-FUTURES', **params}
            logger.info(f"Trigger Market: {side.upper()} {amount_str} {symbol} @ trigger {trigger_str}")
            return self.exchange.create_order(symbol, 'market', side, float(amount_str), params=p)
        except Exception as e:
            logger.error(f"Fehler trigger market {symbol}: {e}", exc_info=True)
            raise

    def place_trailing_stop_order(self, symbol: str, side: str, amount: float,
                                   activation_price: float, callback_rate_decimal: float, params={}):
        """Bitget nativer Trailing Stop. callback_rate_decimal: z.B. 0.01 = 1%."""
        if not self.markets:
            return None
        try:
            amount_str = self.amount_to_precision(symbol, amount)
            activation_str = self.price_to_precision(symbol, activation_price)
            callback_pct = round(callback_rate_decimal * 100, 4)
            p = {
                'trailingTriggerPrice': activation_str,
                'trailingPercent': callback_pct,
                'reduceOnly': True,
                'productType': 'USDT-FUTURES',
                **params
            }
            logger.info(f"Trailing Stop: {side.upper()} {amount_str} {symbol} | Aktivierung @ {activation_str} | Callback {callback_pct:.2f}%")
            return self.exchange.create_order(symbol, 'market', side, float(amount_str), params=p)
        except Exception as e:
            logger.error(f"Fehler trailing stop {symbol}: {e}", exc_info=True)
            raise

    def place_trigger_limit_order(self, symbol: str, side: str, amount: float,
                                   trigger_price: float, price: float, reduce: bool = False, params={}):
        if not self.markets:
            return None
        try:
            amount_str = self.amount_to_precision(symbol, amount)
            trigger_str = self.price_to_precision(symbol, trigger_price)
            price_str = self.price_to_precision(symbol, price)
            p = {'triggerPrice': trigger_str, 'reduceOnly': reduce, 'productType': 'USDT-FUTURES', **params}
            logger.info(f"Trigger Limit: {side.upper()} {amount_str} {symbol} @ trigger {trigger_str} limit {price_str}")
            return self.exchange.create_order(symbol, 'limit', side, float(amount_str), float(price_str), params=p)
        except Exception as e:
            logger.error(f"Fehler trigger limit {symbol}: {e}", exc_info=True)
            raise

    def close_position(self, symbol: str):
        if not self.markets:
            return None
        try:
            positions = self.fetch_open_positions(symbol)
            if not positions:
                return None
            pos = positions[0]
            close_side = 'sell' if pos['side'] == 'long' else 'buy'
            size_key = 'contracts' if 'contracts' in pos else 'contractSize'
            amount = float(pos.get(size_key, 0))
            return self.place_market_order(symbol, close_side, amount, reduce=True)
        except Exception as e:
            logger.error(f"Fehler close_position {symbol}: {e}")
            raise


class PapierExchange(Exchange):
    """Papier-Zwilling (settings.json "echtgeld": {"aktiv": true, "zwilling": true}): gleiche Schnittstelle wie
    Exchange, Kerzen/Kurse/Maerkte oeffentlich von Bitget, Buchung in artifacts/papier (utils/papier_boerse.py:
    Konto + Orderbuch, SL-Trigger und Trailing-Stopp wie an der Boerse, abgerechnet ueber 1m-Kerzen).
    Es geht nie eine Order an Bitget -- kein Schluessel noetig."""
    papier = True

    def __init__(self, ordner, start):
        super().__init__({})
        from dnabot.utils.papier_boerse import PapierBoerse
        self.boerse = PapierBoerse(ordner, start, self.exchange)

    def _menge(self, symbol, amount):
        return float(self.amount_to_precision(symbol, amount))

    def _preis(self, symbol, price):
        return float(self.price_to_precision(symbol, price))

    def fetch_balance_usdt(self) -> float:
        usdt = self.boerse.frei()
        logger.info(f"PAPIER USDT-Guthaben: {usdt:.2f}")
        return usdt

    def fetch_open_positions(self, symbol):
        out = []
        for p in self.boerse.positionen(symbol):
            try:
                kurs = self.boerse.kurs(symbol)
            except Exception:
                kurs = None
            out.append(self.boerse.ccxt_position(p, kurs))
        return out

    def fetch_all_positions(self):
        out = []
        for p in self.boerse.positionen(None):
            try:
                kurs = self.boerse.kurs(p['symbol'])
            except Exception:
                kurs = None
            out.append(self.boerse.ccxt_position(p, kurs))
        return out

    def fetch_open_trigger_orders_streng(self, symbol: str):
        return self.fetch_open_trigger_orders(symbol)

    def konto_usdt(self) -> dict:
        return {'frei': float(self.boerse.frei()), 'gesamt': float(self.boerse.kontowert())}

    def fetch_open_orders(self, symbol: str):
        return [self.boerse.ccxt_order(x) for x in self.boerse.offene_orders(symbol) if x['typ'] == 'limit']

    def fetch_open_trigger_orders(self, symbol: str):
        return [self.boerse.ccxt_order(x) for x in self.boerse.offene_orders(symbol)
                if x['typ'] in ('trigger', 'trigger_limit', 'trailing')]

    def fetch_recent_closed_market_orders(self, symbol: str, limit: int = 10):
        """Ausgefuehrte Orders (auch ausgeloeste Stopps/Trailing, wie Bitget sie als Market-Order fuehrt);
        timestamp = Ausfuehrungszeit."""
        with self.boerse.tx():
            self.boerse.abrechnen(symbol)
            fertig = [x for x in self.boerse.o['orders'] if x['symbol'] == symbol and x['status'] == 'closed']
        fertig.sort(key=lambda x: x.get('ende_ms') or 0)
        out = []
        for x in fertig[-limit:]:
            o = self.boerse.ccxt_order(x)
            o['type'], o['timestamp'] = 'market', x.get('ende_ms')
            out.append(o)
        return out

    def cancel_order(self, id: str, symbol: str):
        return {'id': id} if self.boerse.stornieren(id) else None

    def cancel_trigger_order(self, id: str, symbol: str):
        return {'id': id} if self.boerse.stornieren(id) else None

    def cancel_all_orders_for_symbol(self, symbol):
        return self.boerse.stornieren_alle(symbol)

    def set_margin_mode(self, symbol, margin_mode='isolated'):
        self.boerse.setze_modus(symbol, margin_mode)

    def set_leverage(self, symbol, leverage, margin_mode='isolated'):
        self.boerse.setze_hebel(symbol, leverage)

    def place_market_order(self, symbol: str, side: str, amount: float, reduce: bool = False,
                           margin_mode: str = 'isolated', params={}):
        try:
            menge = self._menge(symbol, amount)
            x = self.boerse.market(symbol, side, menge, reduce=reduce)
            logger.info(f"PAPIER Market Order: {side.upper()} {menge} {symbol} @ {x['fill_px']:.6g} reduce={reduce}")
            return self.boerse.ccxt_order(x)
        except ValueError as e:
            if 'Guthaben' in str(e):
                raise ccxt.InsufficientFunds(str(e))
            raise ccxt.InvalidOrder(str(e))

    def place_trigger_market_order(self, symbol: str, side: str, amount: float,
                                   trigger_price: float, reduce: bool = False, params={}):
        try:
            x = self.boerse.trigger(symbol, side, self._menge(symbol, amount), self._preis(symbol, trigger_price),
                                    reduce=reduce)
            logger.info(f"PAPIER Trigger Market: {side.upper()} {x['amount']} {symbol} @ trigger {x['trigger']}")
            return self.boerse.ccxt_order(x)
        except ValueError as e:
            raise ccxt.InvalidOrder(str(e))

    def place_trailing_stop_order(self, symbol: str, side: str, amount: float,
                                  activation_price: float, callback_rate_decimal: float, params={}):
        try:
            x = self.boerse.trailing(symbol, side, self._menge(symbol, amount), self._preis(symbol, activation_price),
                                     float(callback_rate_decimal))
            logger.info(f"PAPIER Trailing Stop: {side.upper()} {x['amount']} {symbol} | Aktivierung @ "
                        f"{x['aktivierung']} | Callback {x['rueckzug'] * 100:.2f}%")
            return self.boerse.ccxt_order(x)
        except ValueError as e:
            raise ccxt.InvalidOrder(str(e))

    def place_trigger_limit_order(self, symbol: str, side: str, amount: float,
                                  trigger_price: float, price: float, reduce: bool = False, params={}):
        try:
            x = self.boerse.trigger(symbol, side, self._menge(symbol, amount), self._preis(symbol, trigger_price),
                                    reduce=reduce, limit_preis=self._preis(symbol, price))
            return self.boerse.ccxt_order(x)
        except ValueError as e:
            raise ccxt.InvalidOrder(str(e))
