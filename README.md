# dnabot — H76: DNA-Konsens mit Gedächtnis, Membran und Panzer

Ein Trading-Bot für 14 Bitget-USDT-Perpetuals, der nur eine Sache tut: er liest das **Genom** des Marktes
(Kursrichtung auf vier Zeitskalen) und handelt, wenn Coin- und BTC-Genom einig sind. Alle Regeln sind fest
(`src/dnabot/h76/regeln.py`), es gibt **keine Strategie-Auswahl, keinen Optimierer und keinen Untermodus**.
Live, Papier-Zwilling, Backtest und Tagesabgleich rechnen mit **derselben Funktion** (`src/dnabot/h76/system.py`).

> **Disclaimer:** Experimentelle Software. Krypto-Handel mit Hebel kann zum Totalverlust führen.
> Backtest-Ergebnisse sind keine Garantie für die Zukunft.

## Regeln (H76, gewählt nur auf dem Anlernzeitraum 2022-01-01 … 2025-06-30)

| Baustein | Regel |
|---|---|
| Coins | BTC, XRP, ETH, SOL, ADA, AAVE, DOGE, NEAR, ARB, AVAX, BNB, DOT, LINK, LTC |
| Genom | k = Σ sign(C<sub>t</sub>/C<sub>t−L</sub> − 1), L = 42/84/168/336 4h-Schlüsse → −4 … +4 |
| Unterkonten | 6h (Stopp aus 5 Kerzen), 4h (5), 2h (10), 1h (20) – je ¼ des Kapitals |
| Einstieg | Kerzenschluss des Unterkonto-Timeframes, Coin-Genom ≥ +4 (long) / ≤ −4 (short), BTC-Genom gleichgerichtet, Kerzenfarbe in Handelsrichtung |
| Stopp | Tief/Hoch der letzten 5/5/10/20 Kerzen; Abstand 2 % … 19 %, sonst kein Trade |
| Ausstieg | 4h-Schluss mit Coin-Genom ≤ −2 (long) / ≥ +2 (short); war der 14er-Pool beim Einstieg **gespalten** (irgendein Coin mit vollem Gegen-Genom): erst bei ∓4 |
| Panzer | Kurs erreicht Einstieg ± 3 × Stopp-Abstand → Stopp auf den Einstieg ab der nächsten 5m-Kerze (Risiko 0) |
| Kette | je Coin × Timeframe höchstens eine Position; auch Trades mit Risiko 0 belegen die Kette (virtuell) |
| N – Nachzügler | relatives Genom Coin/BTC **nicht** in Handelsrichtung (BTC selbst nie N) |
| W – weiter Pool | ≥ 2 % der 69 Pool-Coins mit vollem Gegen-Genom |
| Gedächtnis | die letzten 2 abgeschlossenen N&W-Trades derselben Seite waren Verluste |
| Risiko | mit Gedächtnis: N&W 8 %, nur N oder nur W 2 %; sonst 0 (virtuell) |
| Membran | je Unterkonto ≤ 15 % offenes Risiko (gepanzerte Trades zählen nicht) |
| Hebel/Marge | Trade-Hebel max(5, min(20, ⌊1/(Stopp + 1,5 %)⌋)) für die Margenprüfung im Unterkonto; an der Börse Cross-Margin 20× |
| Größe | Risiko % vom realisierten Unterkonto / Stopp-Abstand, abgerundet auf die Bitget-Mengenschritte (`kontrakte.json`), Notional ≥ 5 USDT |

Ausführungsmodell der Simulation (an echten dnabot-Trades gemessen): Einstieg 54 s nach Kerzenschluss mit
0,023 % Schlupf, Stopp-Ausführung 0,078 % Schlupf, Gebühr 0,06 % je Seite, Kursweg auf Bitget-5m-Kerzen.

## Ergebnis (Bitget-Kerzen, Mengen gerundet, Stand 19.12.2026)

| Start 100 USDT | Ende | Minimum | max. DD | Trades |
|---|---|---|---|---|
| ab 01.01.2026 | 544 | 61 | 39 % | 177 |
| ab 01.07.2025 | 2.157 | 89 | 45 % | 419 |
| ungesehen 07–12/2025 | 456 | – | – | – |

Hinweis: Die Forschung hatte am Datenende Trades verworfen, deren Genom-Ausstieg noch ausstand (auch
ausgestoppte). Das Live-Modul bucht sie richtig; dadurch sank „ab 2026“ ungerundet von 571 auf 448
(H50 zum Vergleich 208 → 194). Bis zum 17.10.2026 sind Forschung und Live-Modul Trade für Trade gleich
(`tests/test_h76.py::test_gleich_wie_forschung_h76`, nur lokal mit Forschungsdaten).

## Ablauf live

`master_runner.py` läuft alle **5 Minuten** (30 s nach dem 5m-Kerzenschluss, `flock dnabot.lock`):

1. Kerzen nachladen (`artifacts/cache/h76/m5` 5m der 14 Coins, `b4` 4h des 69er-Pools; öffentlich).
2. H76-Simulation ab dem Datenstart 01.01.2025 rechnen (eingeschwungen ab 06.09.2025) – ~3–5 s.
3. **Echtgeld abgleichen**: die Börse folgt der Buchung (`src/dnabot/h76/handel.py`)
   * neuer gebuchter Trade (≤ 10 min nach dem Signal) → Market-Order mit genau der gebuchten Menge,
     danach eigener Stopp (reduceOnly-Trigger über genau diese Menge, Auslösung auf den letzten Kurs);
   * Panzer erreicht → Stopp dieses Trades auf den Einstieg;
   * Genom gekippt → genau diese Menge per Market schließen;
   * Stopp an der Börse ausgelöst → Trade zu.
   Mehrere Trades desselben Coins/derselben Seite (verschiedene Unterkonten) liegen in **einer** Bitget-Position
   (Hedge-Modus, Cross-Margin), jeder mit eigenem Stopp.
4. **Papier-Zwilling** (`artifacts/papier`, Papier-Börse mit Cross-Margin) mit derselben Simulation.
5. Tagesabgleich (`daily_live_vs_backtest_check.py`, UTC-Stunde vom Zeitplaner) Trade für Trade:
   Buchung gegen Börse (eröffnet/verpasst, Schlupf, Ausstieg, Kontowert) → Telegram +
   `artifacts/h76/berichte/tagesabgleich_latest.json`.

Zustand: `artifacts/h76/tracker(_zwilling).json` (welcher gebuchte Trade an der Börse offen ist, Stopp-Order-ID,
Fill), `artifacts/h76/stand(_zwilling).json` (Buchung, Unterkonten, offene Trades – fürs Cockpit).

## settings.json

```json
"h76": {"start": "Kontostart (ISO, UTC)", "startkapital": 82.93, "einzahlungen": [], "einzahlungen_zwilling": []},
"echtgeld": {"aktiv": true, "zwilling": true, "papier_startkapital": 82.93},
"live_vs_backtest_check_settings": {"send_hour": 6, "rolling_window_days": 7}
```

* `start`: ab hier wird gebucht und gehandelt (Trades davor laufen nur virtuell für Ketten und Gedächtnis).
* `startkapital`: Kontostand zum Start; die Größen kommen aus der Buchung (4 Unterkonten), nicht aus dem
  Börsenguthaben – so handeln Live und Backtest dieselben Mengen.
* Ein-/Auszahlung: `[Zeit, USDT]` in `einzahlungen` eintragen (Auszahlung negativ).

## Befehle

```bash
.venv/bin/python3 run_backtest.py --von 2026-01-01 --start 100     # gleiche Simulation wie live
.venv/bin/python3 run_backtest.py --aktualisieren --csv trades.csv
./show_results.sh                                                  # fragt Start-Datum und Kapital
.venv/bin/python3 daily_live_vs_backtest_check.py --force         # Abgleich sofort (nur Ausgabe)
.venv/bin/python3 master_runner.py --nur-zwilling                 # nur der Papier-Zwilling
.venv/bin/python3 -m pytest -q tests/test_h76.py tests/test_papier_boerse_tempo.py
```

Cron (Mini-PC):

```
*/5 * * * * /usr/bin/flock -n /home/matola/dnabot/dnabot.lock /bin/sh -c "sleep 30; cd /home/matola/dnabot && OMP_NUM_THREADS=1 .venv/bin/python3 master_runner.py >> logs/cron.log 2>&1"
```

## Dateien

| Datei | Inhalt |
|---|---|
| `src/dnabot/h76/regeln.py` | alle festen Regeln und Konstanten |
| `src/dnabot/h76/system.py` | die eine Simulation (Kette, Genom, N/W, Gedächtnis, Risiko, Unterkonten) |
| `src/dnabot/h76/daten.py` | Kerzenspeicher (npz, nur abgeschlossene Kerzen) |
| `src/dnabot/h76/handel.py` | Abgleich Buchung → Börse (Echtgeld und Zwilling) |
| `src/dnabot/h76/kontrakte.json` | Bitget-Mengenschritte, Mindestmengen, max. Hebel |
| `src/dnabot/utils/exchange.py` | Bitget-Anbindung (`Exchange`) und Papier-Zwilling (`PapierExchange`) |
| `src/dnabot/utils/papier_boerse.py` | Papier-Börse (Hedge, Trigger, Funding; Cross-Margin je Symbol) |
| `master_runner.py` | ein Lauf (Cron) |
| `daily_live_vs_backtest_check.py` | täglicher Abgleich Simulation ↔ Börse |
| `run_backtest.py` | Backtest mit derselben Simulation |

Forschung und Präregistrierung: `D:/botprojekte/forschung/dnabot_livegenau_2026_12` (Phase 14, H76).
