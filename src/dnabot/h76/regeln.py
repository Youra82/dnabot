# src/dnabot/h76/regeln.py
"""
dnabot H76 -- alle festen Regeln an EINER Stelle (Forschung: forschung/dnabot_livegenau_2026_12, PRAEREGISTRIERUNG.md
Phase 14, e62_panzer_marge.py; gewaehlt nur auf dem Anlernzeitraum 2022-01-01 .. 2025-06-30).

DNA-Konsens-System mit Gedaechtnis, Membran und Panzer:
  Genom eines Coins  k = Summe sign(C_t / C_{t-L} - 1) ueber L = 42/84/168/336 4h-Schluesse (-4 .. +4).
  Einstieg           Kerzenschluss eines Unterkonto-Timeframes (6h/4h/2h/1h), Coin-Genom k >= +4 (long) bzw. <= -4
                     (short), BTC-Genom gleichgerichtet (> 0 / < 0), Kerzenfarbe in Handelsrichtung.
  Stopp              Tief/Hoch der letzten SEQ Kerzen (6h/4h 5, 2h 10, 1h 20); Abstand 2 % .. 19 %, sonst kein Trade.
  Ausstieg           am 4h-Schluss, an dem das Coin-Genom kippt: k <= -2 (long) / >= +2 (short); war der 14er-Pool beim
                     Einstieg gespalten (irgendein Coin mit vollem Gegen-Genom), erst bei k = -4 / +4.
  Panzer             erreicht der Kurs Einstieg + 3 x Stopp-Abstand, liegt der Stopp ab der naechsten 5m-Kerze auf dem
                     Einstieg (Risiko 0, zaehlt nicht mehr fuers Membran-Budget).
  Kette              je Coin x Timeframe hoechstens eine Position; auch Trades mit Risiko 0 belegen die Kette (virtuell).
  N (Nachzuegler)    relatives Genom Coin/BTC NICHT in Handelsrichtung (long <= 0, short >= 0; BTC selbst nie N).
  W (weiter Pool)    Anteil der 69 Coins mit vollem Gegen-Genom (long: k = -4, short: k = +4) >= 2 %.
  Gedaechtnis        die letzten 2 abgeschlossenen N&W-Trades derselben Seite (alle Coins/Timeframes) waren Verluste.
  Risiko             mit Gedaechtnis: N&W 8 %, nur eines von N/W 2 %; sonst 0 (virtueller Trade).
  Membran            je Unterkonto hoechstens 15 % offenes Risiko; neuer Trade bekommt min(Risiko, 15 - offen).
  Hebel je Trade     max(5, min(20, floor(1 / (Stopp-Abstand + 0,5 % + 1 %)))) -> Liquidation immer hinter dem Stopp
                     (dient der Margen-Pruefung im Unterkonto; an der Boerse Cross-Margin, siehe handel.py).
  Konto              4 Unterkonten (je Timeframe) mit je 1/4 des Startkapitals; Groesse = Risiko % vom realisierten
                     Unterkonto / Stopp-Abstand; Marge muss ins freie Unterkonto passen; Notional >= 5 USDT;
                     Menge abgerundet auf die Bitget-Schrittweite.
"""
import pandas as pd

COINS = ['BTC', 'XRP', 'ETH', 'SOL', 'ADA', 'AAVE', 'DOGE', 'NEAR', 'ARB', 'AVAX', 'BNB', 'DOT', 'LINK', 'LTC']
TIMEFRAMES = {'6h': 5, '4h': 5, '2h': 10, '1h': 20}          # Unterkonto-Timeframe -> SEQ (Kerzen fuer den Stopp)
HORIZONTE = (42, 84, 168, 336)                               # Genom-Zeitskalen in 4h-Kerzen
EINSTIEG_K = 4
AUSSTIEG_K = 2
SL_MIN, SL_MAX = 0.02, 0.19
PANZER_R = 3.0
GEDAECHTNIS_N = 2
RISIKO_NW = 8.0
RISIKO_EINES = 2.0                                           # 8 % x 0,25
MEMBRAN_PCT = 15.0
W_SCHWELLE = 0.02
HEBEL_MIN, HEBEL_MAX = 5, 20
HEBEL_PUFFER = 0.005 + 0.01                                  # Wartungsmarge + 1 % Abstand Liquidation -> Stopp

# Ausfuehrungsmodell (gemessen an echten dnabot-Trades, Forschung Phase 1)
VERZUG = pd.Timedelta(seconds=54)                            # Einstieg/Ausstieg nach Kerzenschluss
EIN_SLIP = 0.00023
SL_SLIP = 0.00078
FEE = 0.0006
MMR = 0.005
MIN_NOTIONAL = 5.0
LIQ_SIM = 1.0 / 5 - MMR                                      # Liquidationsabstand im Kettenmodell (hinter jedem Stopp)

# Weiter Genpool (W): 69 Bitget-Perps mit 4h-Historie (enthaelt die 14 Handels-Coins)
BREIT = ['AAVE', 'ACE', 'ADA', 'AGLD', 'ALGO', 'APE', 'APT', 'AR', 'ARB', 'ATOM', 'AVAX', 'BAT', 'BCH', 'BIGTIME', 'BNB',
         'BSV', 'BTC', 'CKB', 'COMP', 'CRV', 'DASH', 'DOGE', 'DOT', 'ENS', 'ETC', 'ETH', 'FET', 'FIL', 'GALA', 'HBAR', 'ICP',
         'INJ', 'IOTA', 'IOTX', 'JASMY', 'JOE', 'JTO', 'KAS', 'LDO', 'LINK', 'LIT', 'LPT', 'LTC', 'MEME', 'MINA', 'NEAR',
         'NMR', 'OP', 'PENDLE', 'PYTH', 'QNT', 'RUNE', 'SAND', 'SEI', 'SOL', 'STX', 'SUI', 'SUSHI', 'TIA', 'TRB', 'TRX',
         'UNI', 'WLD', 'WOO', 'XLM', 'XMR', 'XRP', 'ZEC', 'ZEN']

# Datenvorlauf: Genom (336 4h-Kerzen), Ketten und Gedaechtnis schwingen ein. Gemessen (Forschung k38_vorlauf.py): mit
# Daten ab 2025-01-01 sind alle Trades ab 2025-09-06 identisch mit der vollen Historie ab 2022. Fester Beginn
# (kein gleitendes Fenster), damit der Live-Stand nie vom Abrufzeitpunkt abhaengt.
DATEN_AB = pd.Timestamp('2025-01-01', tz='UTC')
EINGESCHWUNGEN_AB = pd.Timestamp('2025-09-06', tz='UTC')


def symbol(coin: str) -> str:
    return f'{coin}/USDT:USDT'


def coin_von(sym: str) -> str:
    return sym.split('/')[0]


def hebel_je_trade(sl_pct: float) -> int:
    import math
    return int(max(HEBEL_MIN, min(HEBEL_MAX, math.floor(1.0 / (sl_pct + HEBEL_PUFFER)))))
