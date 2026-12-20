# dnabot — H76: DNA-Konsens mit Gedächtnis, Membran und Panzer

![dnabot H76: Kerzen → Genom → Konsens → Gene → Order + Stopp → Ausstieg](docs/images/ablauf.png)

Ein Trading-Bot für 14 Bitget-USDT-Perpetuals, der nur eine Sache tut: er liest das **Genom** des Marktes
(Kursrichtung auf vier Zeitskalen) und handelt, wenn Coin- und BTC-Genom einig sind. Er steigt in **volle Trends**
ein, sichert sich mit einem engen Stopp ab und bleibt drin, **bis das Genom kippt**, oft viele Wochen. Alle Regeln
sind fest (`src/dnabot/h76/regeln.py`), es gibt **keine Strategie-Auswahl, keinen Optimierer und keinen Untermodus**.
Live, Papier-Zwilling, Backtest und Tagesabgleich rechnen mit **derselben Funktion** (`src/dnabot/h76/system.py`).

> **Disclaimer:** Experimentelle Software. Krypto-Handel mit Hebel kann zum Totalverlust führen.
> Backtest-Ergebnisse sind keine Garantie für die Zukunft.

| Kurz gesagt (Stand 20.12.2026, Simulation mit dem Live-Code auf Bitget-Kerzen, Mengen gerundet) | |
|---|---|
| Strategie | Coin-Genom ±4 und BTC-Genom gleichgerichtet → mitgehen; raus, wenn das Genom kippt |
| 100 USDT ab 01.01.2026 | **544 USDT**, Tiefststand 61, größter Rückgang **39 %** |
| Trades 2026 | 177 echte (40 % Gewinner) und 318 nur virtuelle (Risiko 0) |
| Gewinner / Verlierer | Genom-Ausstieg +511 USDT (Median 55 Tage), Stopp −67 USDT (Median 1,5 Tage) |
| Achtung | Januar bis Juni unter dem Start, der Oktober allein brachte +420 USDT |
| live | seit 19.12.2026 18:20 UTC (Mini-PC), dazu ein Papier-Zwilling |

---

## Inhalt

1. [Das Genom](#das-genom)
2. [So läuft ein Trade auf dem Chart ab](#so-läuft-ein-trade-auf-dem-chart-ab)
3. [Die Gene: wie viel gesetzt wird](#die-gene-wie-viel-gesetzt-wird)
4. [Genom-Karte 2026](#genom-karte-2026)
5. [Echte Beispiele](#echte-beispiele)
6. [Ergebnis 2026](#ergebnis-2026)
7. [Alle Regeln](#regeln-h76-gewählt-nur-auf-dem-anlernzeitraum-2022-01-01--2025-06-30)
8. [Ergebnis-Tabelle](#ergebnis-bitget-kerzen-mengen-gerundet-stand-19122026)
9. [Ablauf live](#ablauf-live)
10. [settings.json, Befehle, Dateien](#settingsjson)
11. [Bilder neu erzeugen](#bilder-neu-erzeugen)

---

## Das Genom

![Das Genom am Beispiel NEAR: Kurs heute gegen vor 7, 14, 28 und 56 Tagen, jede Zeitskala +1, Summe +4](docs/images/genom.png)

*Das Genom eines Coins ist eine Zahl von −4 bis +4. Der Bot vergleicht den letzten 4h-Schlusskurs mit dem Kurs
vor 7, 14, 28 und 56 Tagen. Ist er höher, zählt die Zeitskala +1, sonst −1. Bei +4 steigt der Coin auf allen vier
Zeitskalen, bei −4 fällt er auf allen. Gehandelt wird nur ein volles Genom (±4), und nur wenn auch das BTC-Genom
in dieselbe Richtung zeigt (hier +2).*

## So läuft ein Trade auf dem Chart ab

![Echter Trade NEAR Long 03.09.–24.10.2026: Genom wird voll, Einstieg, Stopp, Panzer, Genom kippt](docs/images/trade_ablauf.png)

*Ein echter Trade aus der Simulation mit dem Live-Code: NEAR Long im 6h-Unterkonto.*

1. *Das NEAR-Genom wird voll (+4), BTC ist positiv.*
2. *Die nächste grüne 6h-Kerze schließt am 03.09. um 06:00 UTC. Rund eine Minute später kauft der Bot zu 1,899.*
3. *Der Stopp liegt sofort am Tief der letzten 5 6h-Kerzen (1,825, 3,9 % entfernt).*
4. *Am 04.09. erreicht der Kurs den **Panzer** (Einstieg + 3 × Stopp-Abstand = 2,121): Der Stopp wandert auf den
   Einstieg, ab jetzt ist kein Verlust mehr möglich.*
5. *Erst am 24.10. kippt das NEAR-Genom auf −2. Der Bot verkauft zu 4,701: +148 % Kurs, +86,73 USDT bei 8 % Risiko.*

*Die Bänder unten zeigen das Genom von NEAR und BTC über die Zeit (grün = steigend, rot = fallend).*

## Die Gene: wie viel gesetzt wird

![Entscheidungsbaum Gedächtnis, N und W mit Risiko 8, 2 oder 0 Prozent und Gewinn 2026 je Gruppe](docs/images/gene.png)

*Nicht jedes Konsens-Signal wird mit Geld gehandelt. Der Bot setzt nur, wenn die letzten zwei vergleichbaren
Trades (N&W, dieselbe Seite) verloren haben: Nach Fehlstarts kommt oft der echte Trend. Dann entscheiden zwei Gene
die Größe. **N** heißt, der Coin hinkt BTC hinterher. **W** heißt, mindestens 2 % der 69 Pool-Coins zeigen schon
voll in die Gegenrichtung. Beides zusammen bringt 8 % Risiko, eines davon 2 %. Alle anderen Signale laufen
virtuell mit (Risiko 0), damit Ketten und Gedächtnis stimmen. Fast der ganze Gewinn 2026 kam aus der 8-%-Gruppe.*

## Genom-Karte 2026

![Heatmap der Genome von BTC und 13 Coins über 2026 mit allen gebuchten Einstiegen](docs/images/genom_karte.png)

*Jede Zeile ein Coin, jedes Feld ein Tag. Leuchtend grün ist +4, leuchtend rot −4. Die Dreiecke sind die gebuchten
Einstiege. Gut zu sehen: Ende August liefen fast alle Coins gleichzeitig in den vollen Aufwärtstrend. Daraus
kamen die großen Oktober-Gewinne.*

## Echte Beispiele

![Sechs echte Trades 2026: Long und Short, Genom-Ausstieg und Stopp](docs/images/beispiele.png)

*Sechs Trades aus 2026. Gewinner laufen Wochen bis Monate, Verlierer enden meist nach Stunden am Stopp. Der türkise
Punkt zeigt, wann der Panzer gegriffen hat.*

## Ergebnis 2026

![100 USDT ab 01.01.2026: Gesamtkonto, 4 Unterkonten und Monatsergebnisse](docs/images/equity_2026.png)

*100 USDT Startkapital in 4 Unterkonten (6h, 4h, 2h, 1h, je ¼). Von Januar bis Juni lag das Konto unter dem
Start (Tiefststand 61 USDT). Dann trugen Juli, August und vor allem der Oktober (+315 %) das ganze Jahr. Wer diesen
Bot fährt, muss lange Durststrecken aushalten.*

![Woher der Gewinn kommt: Ausstiegsart, Haltedauer, Gewinn je Coin](docs/images/ergebnisse.png)

*86 Genom-Ausstiege brachten +511 USDT, 87 Stopps kosteten −67 USDT. Stopps kommen meist in den ersten drei
Tagen, die Gewinner laufen oft länger als 60 Tage. LINK und NEAR lieferten 2026 zusammen fast drei Viertel des
Gewinns.*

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
| `docs/make_illustrations.py` | erzeugt alle Bilder dieser README |

Forschung und Präregistrierung: `D:/botprojekte/forschung/dnabot_livegenau_2026_12` (Phase 14, H76).

## Bilder neu erzeugen

```bash
.venv/bin/python3 run_backtest.py --aktualisieren       # Kerzenspeicher auf den neuesten Stand
.venv/bin/python3 docs/make_illustrations.py             # alle Bilder
.venv/bin/python3 docs/make_illustrations.py equity gene # nur einzelne
```

Namen: `ablauf`, `genom`, `genom_karte`, `trade_ablauf`, `gene`, `equity`, `ergebnisse`, `beispiele`. Die
Simulation ab 01.01.2026 läuft einmal und wird für alle Bilder wiederverwendet.
