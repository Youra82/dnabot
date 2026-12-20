"""README-Illustrationen fuer dnabot H76 aus echten Daten (docs/images/*.png).

  python docs/make_illustrations.py              # alle Bilder
  python docs/make_illustrations.py equity gene  # einzelne (Namen siehe ALLE unten)

Grundlage: Bitget-Kerzenspeicher des Bots (artifacts/cache/h76, vorher run_backtest.py --aktualisieren),
Regeln aus src/dnabot/h76/regeln.py, Simulation mit demselben Code wie live (dnabot.h76.system.simulation).
Farben: dataviz-Referenzpalette dunkel auf ihrer validierten Flaeche #1a1a19 (wie mbot/jaegerbot docs).
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
os.chdir(ROOT)

import matplotlib
matplotlib.use('Agg')
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap, BoundaryNorm
from matplotlib.patches import FancyBboxPatch, Rectangle
import numpy as np
import pandas as pd

from dnabot.h76 import daten, handel, regeln as R, system

OUT = os.path.join(ROOT, 'docs', 'images')
SURFACE, PANEL, INK, INK2, MUTED, GRID = '#1a1a19', '#232322', '#f0efec', '#c3c2b7', '#898781', '#2c2c2a'
BLUE, ORANGE, AQUA, VIOLET = '#3987e5', '#d95926', '#199e70', '#9085e9'
GOOD, CRITICAL, WARNING = '#0ca30c', '#d03b3b', '#fab219'
UP, DOWN = '#26a69a', '#ef5350'
VON = pd.Timestamp('2026-01-01', tz='UTC')
TF_FARBE = {'6h': BLUE, '4h': VIOLET, '2h': AQUA, '1h': ORANGE}
HOR_FARBE = {42: BLUE, 84: VIOLET, 168: AQUA, 336: ORANGE}
MONATE = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']
GEN_CMAP = ListedColormap(['#e8453c', '#8f322d', '#62302b', '#43302c', '#2e2e2c', '#27402f', '#1f5735', '#1b7036',
                           '#16b316'])
GEN_NORM = BoundaryNorm(np.arange(-4.5, 5.5, 1), GEN_CMAP.N)

plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10, 'text.color': INK,
                     'axes.labelcolor': INK2, 'xtick.color': MUTED, 'ytick.color': MUTED})


# ------------------------------------------------------------------ Helfer
def _ax(ax):
    ax.set_facecolor(SURFACE)
    for side, sp in ax.spines.items():
        sp.set_visible(side == 'bottom')
        sp.set_color(GRID)
    ax.grid(axis='y', color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def _title(fig, title, sub, y=0.965):
    fig.text(0.02, y, title, fontsize=15, fontweight='bold', color=INK, va='top')
    fig.text(0.02, y - 0.06, sub, fontsize=10, color=INK2, va='top')


def _save(fig, name):
    os.makedirs(OUT, exist_ok=True)
    fig.savefig(os.path.join(OUT, name), dpi=150, facecolor=SURFACE)
    plt.close(fig)
    print('geschrieben:', name)


def _box(ax, x, y, w, h, title, sub, color):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle='round,pad=0.02,rounding_size=0.06',
                                facecolor=PANEL, edgecolor=color, linewidth=2))
    ax.add_patch(Rectangle((x + 0.02, y + h - 0.09), w - 0.04, 0.07, facecolor=color, edgecolor='none'))
    ax.text(x + w / 2, y + h * 0.66, title, ha='center', va='center', fontsize=12.5, fontweight='bold', color=INK)
    ax.text(x + w / 2, y + h * 0.3, sub, ha='center', va='center', fontsize=9, color=INK2, linespacing=1.45)


def _arrow(ax, x0, y0, x1, y1, color=MUTED):
    ax.annotate('', xy=(x1, y1), xytext=(x0, y0), arrowprops=dict(arrowstyle='-|>', color=color, lw=2))


def _kerzen(ax, d, breite_frac=0.62):
    """Kerzen auf Datumsachse (d: DataFrame mit DatetimeIndex = Kerzenbeginn)."""
    if len(d) < 2:
        return
    w = (d.index[1] - d.index[0]) * breite_frac
    for t, r in d.iterrows():
        c = UP if r.close >= r.open else DOWN
        m = t + (d.index[1] - d.index[0]) / 2
        ax.plot([m, m], [r.low, r.high], color=c, linewidth=0.9, zorder=2)
        ax.add_patch(Rectangle((mdates.date2num(m - w / 2), min(r.open, r.close)), mdates.date2num(m + w / 2) -
                               mdates.date2num(m - w / 2), max(abs(r.close - r.open), (r.high - r.low) * 0.01),
                               facecolor=c, edgecolor='none', zorder=3))


def _resample(m5, regel):
    return m5.resample(regel, origin='epoch').agg(dict(open='first', high='max', low='min', close='last')).dropna()


def _eur(x):
    return f'{x:+.2f}'.replace('.', ',').replace('-', '−')


def _num(x):
    return f'{x:.4g}'.replace('.', ',')


def _datum_achse(ax, fmt='%d.%m.'):
    ax.xaxis.set_major_formatter(mdates.DateFormatter(fmt))


def _monat_achse(ax, von, bis):
    ms = pd.date_range(von, bis, freq='MS')
    ax.set_xticks(ms)
    ax.set_xticklabels([MONATE[m.month - 1] for m in ms])


_CACHE = {}


def _sim():
    """H76-Simulation ab 01.01.2026 mit 100 USDT, Mengen gerundet (wie run_backtest.py)."""
    if 'sim' not in _CACHE:
        m5, b4 = daten.alle_lesen()
        bis = max(d.index[-1] for d in m5.values()) + pd.Timedelta(minutes=5)
        r = system.simulation(m5, b4, VON, 100.0, (), system.kontrakte_laden(), bis)
        b = handel.gebucht(r['buchungen'])
        _CACHE['sim'] = (m5, r, b, bis)
    return _CACHE['sim']


def _haupt_trade(b):
    """Groesster Gewinner mit Panzer und Genom-Ausstieg (Beispiel fuer den Ablauf)."""
    z = b[(b.art == 'Konsens') & b.tbe.notna() & b.pnl.notna()]
    return z.sort_values('pnl', ascending=False).iloc[0]


def _genom_band(ax, k, von, bis, y0, h, label):
    """Genom-Werte (-4..+4) als farbiges Band ueber die Zeit."""
    s = k[(k.index >= von) & (k.index <= bis)].dropna()
    if not len(s):
        return
    x = mdates.date2num(list(s.index - pd.Timedelta('4h')) + [s.index[-1]])
    ax.pcolormesh(x, [y0, y0 + h], s.values[None, :], cmap=GEN_CMAP, norm=GEN_NORM, shading='flat')
    ax.text(mdates.date2num(von) - (x[-1] - x[0]) * 0.008, y0 + h / 2, label, ha='right', va='center', fontsize=9.5,
            color=INK2, fontweight='bold')


# ------------------------------------------------------------------ 1 Ablauf (Kopfbild)
def ablauf():
    fig = plt.figure(figsize=(13, 4.4), facecolor=SURFACE)
    _title(fig, 'dnabot H76', 'Genom-Konsens auf 14 Coins · feste Regeln, kein Optimierer · '
                              'eine Simulation für Live, Zwilling und Backtest', y=0.93)
    ax = fig.add_axes([0.01, 0.04, 0.98, 0.66])
    ax.set_xlim(0, 6.2)
    ax.set_ylim(0, 1)
    ax.axis('off')
    boxen = [('Kerzen', 'Bitget 5m, 14 Coins\n→ 1h/2h/4h/6h\n+ 4h von 69 Coins', BLUE),
             ('Genom', 'Richtung auf 4\nZeitskalen (7–56 Tage)\n→ Wert −4 … +4', VIOLET),
             ('Konsens', 'Coin-Genom ±4\nBTC-Genom gleich\nKerze in Richtung', WARNING),
             ('Gene', 'N Nachzügler, W Pool,\nGedächtnis\n→ Risiko 8 / 2 / 0 %', AQUA),
             ('Order + Stopp', '4 Unterkonten\nStopp am Kerzen-Tief/-Hoch\nMembran ≤ 15 %', ORANGE),
             ('Ausstieg', 'Panzer: bei +3× Stopp\nStopp auf Einstieg\nGenom kippt → raus', GOOD)]
    for i, (t, s, c) in enumerate(boxen):
        x = 0.06 + i * 1.02
        _box(ax, x, 0.08, 0.86, 0.84, t, s, c)
        if i < len(boxen) - 1:
            _arrow(ax, x + 0.88, 0.5, x + 1.0, 0.5)
    _save(fig, 'ablauf.png')


# ------------------------------------------------------------------ 2 Was ist das Genom?
def genom():
    m5, r, b, bis = _sim()
    mk = r['markt']
    t = _haupt_trade(b)
    C = mk.C[t.coin].dropna()
    i = C.index.searchsorted(t.t_in, side='right') - 1
    jetzt, p_jetzt = C.index[i], C.iloc[i]
    fig = plt.figure(figsize=(13, 6.4), facecolor=SURFACE)
    _title(fig, 'Das Genom: zeigt der Kurs auf vier Zeitskalen in dieselbe Richtung?',
           f'{t.coin} am {jetzt:%d.%m.%Y %H:%M} UTC · jede Zeitskala vergleicht den 4h-Schlusskurs mit dem Kurs von '
           f'damals: höher = +1, tiefer = −1 · Summe = Genom (−4 … +4)')
    ax = fig.add_axes([0.06, 0.12, 0.62, 0.68])
    _ax(ax)
    lo = max(0, i - max(R.HORIZONTE) - 12)
    s = C.iloc[lo:i + 1]
    ax.plot(s.index, s.values, color=INK2, linewidth=1.4)
    ax.scatter([jetzt], [p_jetzt], s=70, color=WARNING, zorder=6, edgecolor=SURFACE, linewidth=1.5)
    ax.annotate(f'jetzt {_num(p_jetzt)}', xy=(jetzt, p_jetzt), xytext=(-8, 10), textcoords='offset points',
                ha='right', color=WARNING, fontsize=10, fontweight='bold')
    summe = 0
    zeilen = []
    for L in R.HORIZONTE:
        tL, pL = C.index[i - L], C.iloc[i - L]
        v = int(np.sign(p_jetzt / pL - 1))
        summe += v
        c = HOR_FARBE[L]
        ax.plot([tL, jetzt], [pL, pL], color=c, linewidth=1.6, linestyle=(0, (5, 3)))
        ax.scatter([tL], [pL], s=55, color=c, zorder=5, edgecolor=SURFACE, linewidth=1.2)
        ax.plot([jetzt, jetzt], [pL, p_jetzt], color=c, linewidth=1, alpha=0.5)
        ax.annotate(f'vor {L * 4 // 24} Tagen', xy=(tL, pL), xytext=(0, -16), textcoords='offset points',
                    ha='center', color=c, fontsize=9, fontweight='bold')
        zeilen.append((L, pL, v, c))
    ax.set_ylabel(f'{t.coin} (USDT, 4h-Schluss)')
    _datum_achse(ax)
    # rechts: Rechnung
    rx = fig.add_axes([0.71, 0.12, 0.27, 0.68])
    rx.axis('off')
    rx.set_xlim(0, 1)
    rx.set_ylim(0, 1)
    y = 0.95
    rx.text(0, y, 'Rechnung', fontsize=12, fontweight='bold', color=INK)
    for L, pL, v, c in zeilen:
        y -= 0.14
        rx.add_patch(Rectangle((0, y - 0.03), 0.03, 0.08, color=c))
        rx.text(0.06, y + 0.035, f'vor {L * 4 // 24} Tagen ({L} × 4h)', fontsize=10, color=INK2, va='center')
        rx.text(0.06, y - 0.02, f'damals {_num(pL)}  →  jetzt {_num(p_jetzt)}', fontsize=8.5, color=MUTED,
                va='center')
        rx.text(0.98, y + 0.01, f'{v:+d}', fontsize=14, fontweight='bold', color=GOOD if v > 0 else CRITICAL,
                va='center', ha='right')
    y -= 0.1
    rx.plot([0, 1], [y + 0.03, y + 0.03], color=GRID, linewidth=1.2)
    rx.text(0.06, y - 0.03, 'Genom', fontsize=12, fontweight='bold', color=INK, va='center')
    rx.text(0.98, y - 0.03, f'{summe:+d}', fontsize=20, fontweight='bold', color=GOOD if summe > 0 else CRITICAL,
            va='center', ha='right')
    kb = mk.k['BTC'].reindex([jetzt]).iloc[0]
    y -= 0.2
    rx.text(0, y, f'BTC-Genom zur selben Zeit: {kb:+.0f}', fontsize=10, color=INK2)
    rx.text(0, y - 0.08, ('✓ ' if (summe >= 4 and kb > 0) or (summe <= -4 and kb < 0) else '✗ ') +
            'Konsens: Coin voll, BTC gleichgerichtet', fontsize=10, color=GOOD, fontweight='bold')
    _save(fig, 'genom.png')


# ------------------------------------------------------------------ 3 Genom-Karte 2026
def genom_karte():
    m5, r, b, bis = _sim()
    mk = r['markt']
    k = mk.k[(mk.k.index >= VON)]
    k = k.resample('1D').last()
    coins = ['BTC'] + [c for c in R.COINS if c != 'BTC']
    fig = plt.figure(figsize=(13, 6.6), facecolor=SURFACE)
    _title(fig, 'Genom-Karte 2026: wann jeder Coin im vollen Trend war',
           'Ein Feld = ein Tag · dunkelgrün +4 (alle vier Zeitskalen steigen), dunkelrot −4 (alle fallen) · '
           'Dreiecke = gebuchte Einstiege (▲ Long, ▼ Short)')
    ax = fig.add_axes([0.06, 0.17, 0.92, 0.66])
    _ax(ax)
    ax.grid(False)
    x = mdates.date2num(list(k.index) + [k.index[-1] + pd.Timedelta('1D')])
    Z = np.array([k[c].values for c in coins])
    ax.pcolormesh(x, np.arange(len(coins) + 1), Z, cmap=GEN_CMAP, norm=GEN_NORM, shading='flat')
    for j, c in enumerate(coins):
        bb = b[b.coin == c].drop_duplicates('t_in')
        for _, tr in bb.iterrows():
            ax.scatter([tr.t_in], [j + 0.5], marker='^' if tr.seite > 0 else 'v', s=34, color=INK,
                       edgecolor=SURFACE, linewidth=0.6, zorder=5)
    ax.set_yticks(np.arange(len(coins)) + 0.5)
    ax.set_yticklabels(coins, fontsize=9.5, color=INK2)
    ax.get_yticklabels()[0].set_fontweight('bold')
    ax.axhline(1, color=SURFACE, linewidth=3)
    ax.invert_yaxis()
    _monat_achse(ax, VON, k.index[-1])
    # Legende
    lx = fig.add_axes([0.3, 0.05, 0.4, 0.035])
    lx.pcolormesh(np.arange(-4.5, 5.5, 1), [0, 1], np.arange(-4, 5)[None, :], cmap=GEN_CMAP, norm=GEN_NORM)
    lx.set_yticks([])
    lx.set_xticks(range(-4, 5))
    lx.set_xticklabels([f'{v:+d}' if v else '0' for v in range(-4, 5)], fontsize=9)
    lx.tick_params(length=0)
    for sp in lx.spines.values():
        sp.set_visible(False)
    fig.text(0.29, 0.065, 'Genom', ha='right', va='center', fontsize=9.5, color=INK2)
    _save(fig, 'genom_karte.png')


# ------------------------------------------------------------------ 4 Ein Trade auf dem Chart
def trade_ablauf():
    m5, r, b, bis = _sim()
    mk = r['markt']
    t = _haupt_trade(b)
    s = t.seite
    abst = abs(t.fill - t.sl)
    panzer = t.fill + s * R.PANZER_R * abst
    von = t.t_in - pd.Timedelta(days=24)
    bis_c = t.t_out + pd.Timedelta(days=10)
    d = _resample(m5[t.coin], '1D')
    d = d[(d.index >= von.floor('D')) & (d.index <= bis_c)]
    gl = sum(1 for _, x in b.iterrows() if x.coin == t.coin and x.t_in == t.t_in)
    k_c, k_b = mk.k[t.coin], mk.k['BTC']
    vorher = k_c[(k_c.index <= t.t_in)]
    t_voll = vorher[vorher.abs() < 4].index[-1] + pd.Timedelta('4h') if (vorher.abs() < 4).any() else vorher.index[0]
    aus_k = -4 if t.gv else -R.AUSSTIEG_K
    fig = plt.figure(figsize=(13, 8.2), facecolor=SURFACE)
    _title(fig, f'So läuft ein Trade ab: {t.coin} {"Long" if s > 0 else "Short"} '
                f'{t.t_in:%d.%m.}–{t.t_out:%d.%m.%Y}',
           f'Echter Trade aus der Simulation mit dem Live-Code · Tageskerzen, Lupe: 4h-Kerzen · {t.tf}-Unterkonto · '
           f'Ergebnis {_eur(t.pnl)} USDT bei {t.risiko:.0f} % Risiko')
    ax = fig.add_axes([0.1, 0.3, 0.57, 0.52])
    _ax(ax)
    _kerzen(ax, d)
    x0, x1 = mdates.date2num(t.t_in), mdates.date2num(t.t_out)
    ax.plot([t.t_in, t.tbe], [t.sl, t.sl], color=CRITICAL, linewidth=2, linestyle=(0, (5, 3)))
    ax.plot([t.tbe, t.t_out], [t.fill, t.fill], color=CRITICAL, linewidth=2, linestyle=(0, (5, 3)), alpha=0.8)
    ax.plot([t.t_in, t.t_out], [t.fill, t.fill], color=WARNING, linewidth=1.6)
    ax.plot([t.t_in, t.tbe + pd.Timedelta(days=6)], [panzer, panzer], color=AQUA, linewidth=1.4, linestyle=':')
    ax.scatter([t.t_in], [t.fill], s=90, color=WARNING, zorder=6, edgecolor=SURFACE, linewidth=1.5)
    ax.scatter([t.tbe], [panzer], s=80, color=AQUA, zorder=6, edgecolor=SURFACE, linewidth=1.5)
    ax.scatter([t.t_out], [t.exit], s=100, color=GOOD if t.pnl > 0 else CRITICAL, zorder=6, edgecolor=SURFACE,
               linewidth=1.5)
    ax.axvspan(t.t_in, t.t_out, color=GOOD if t.pnl > 0 else CRITICAL, alpha=0.06)
    hoch = d.high.max()
    tief = d.low.min()
    sp = hoch - tief

    def marke(a, n, xt, yt, dx, dy):
        a.annotate(n, xy=(xt, yt), xytext=(dx, dy), textcoords='offset points', ha='center', va='center',
                   fontsize=13, fontweight='bold', color=SURFACE, zorder=10,
                   bbox=dict(boxstyle='circle,pad=0.25', facecolor=WARNING, edgecolor='none'),
                   arrowprops=dict(arrowstyle='-', color=WARNING, lw=1.2))
    marke(ax, '⑤', t.t_out, t.exit, -38, 0)
    ax.annotate(_num(t.exit), xy=(t.t_out, t.exit), xytext=(10, 0), textcoords='offset points', color=GOOD,
                fontsize=10, fontweight='bold', va='center', zorder=9,
                bbox=dict(facecolor=SURFACE, edgecolor='none', boxstyle='round,pad=0.15'))
    # Lupe: 4h-Kerzen rund um Einstieg und Panzer
    l0, l1 = t.t_in - pd.Timedelta(days=3), t.tbe + pd.Timedelta(days=2)
    d4 = _resample(m5[t.coin], '4h')
    d4 = d4[(d4.index >= l0) & (d4.index <= l1)]
    ix = ax.inset_axes([0.03, 0.4, 0.4, 0.56])
    _ax(ix)
    ix.set_facecolor(PANEL)
    for sp_ in ix.spines.values():
        sp_.set_visible(True)
        sp_.set_color(MUTED)
    _kerzen(ix, d4)
    ix.plot([t.t_in, l1], [t.fill, t.fill], color=WARNING, linewidth=1.6)
    ix.plot([t.t_in, t.tbe], [t.sl, t.sl], color=CRITICAL, linewidth=2, linestyle=(0, (5, 3)))
    ix.plot([t.tbe, l1], [t.fill, t.fill], color=CRITICAL, linewidth=2, linestyle=(0, (5, 3)), alpha=0.8)
    ix.plot([t.t_in, l1], [panzer, panzer], color=AQUA, linewidth=1.4, linestyle=':')
    ix.scatter([t.t_in], [t.fill], s=70, color=WARNING, zorder=6, edgecolor=SURFACE, linewidth=1.2)
    ix.scatter([t.tbe], [panzer], s=70, color=AQUA, zorder=6, edgecolor=SURFACE, linewidth=1.2)
    marke(ix, '②', t.t_in, t.fill, -30, 26)
    marke(ix, '③', t.t_in + pd.Timedelta(hours=10), t.sl, 34, -14)
    marke(ix, '④', t.tbe, panzer, -28, 24)
    for y_, lab_, c_ in ((t.fill, f'Einstieg {_num(t.fill)}', WARNING), (t.sl, f'Stopp {_num(t.sl)}', CRITICAL),
                         (panzer, f'Panzer {_num(panzer)}', AQUA)):
        ix.text(l1, y_, f' {lab_}', color=c_, fontsize=8.5, va='center', fontweight='bold')
    lo4, hi4 = min(d4.low.min(), t.sl), max(d4.high.max(), panzer)
    ix.set_ylim(lo4 - (hi4 - lo4) * 0.12, hi4 + (hi4 - lo4) * 0.12)
    ix.set_xlim(l0, l1 + (l1 - l0) * 0.38)
    ix.xaxis.set_major_locator(mdates.DayLocator(interval=2))
    ix.xaxis.set_major_formatter(mdates.DateFormatter('%d.%m.'))
    ix.tick_params(labelsize=7.5)
    ix.set_title('Lupe: Einstieg, Stopp, Panzer (4h-Kerzen)', fontsize=9, color=INK2, loc='left')
    ax.indicate_inset_zoom(ix, edgecolor=MUTED, alpha=0.8)
    ax.set_xlim(d.index[0], d.index[-1] + pd.Timedelta(days=2))
    ax.set_ylim(tief - sp * 0.06, hoch + sp * 0.08)
    ax.set_ylabel(f'{t.coin} (USDT)')
    ax.tick_params(labelbottom=False)
    # Genom-Baender
    gx = fig.add_axes([0.1, 0.12, 0.57, 0.15], sharex=ax)
    _ax(gx)
    gx.grid(False)
    _genom_band(gx, k_c, d.index[0], d.index[-1] + pd.Timedelta(days=1), 1.25, 0.9, f'{t.coin}-Genom')
    _genom_band(gx, k_b, d.index[0], d.index[-1] + pd.Timedelta(days=1), 0.1, 0.9, 'BTC-Genom')
    gx.set_ylim(0, 2.3)
    gx.set_yticks([])
    for tt, c in ((t.t_in, WARNING), (t.t_out, GOOD)):
        gx.axvline(tt, color=c, linewidth=1.4)
    gx.text(t.t_out, 2.2, f' Genom {aus_k:+d}'.replace('-', '−'), color=GOOD, fontsize=8.5, va='top')
    marke(gx, '①', t_voll, 1.7, -30, 0)
    _datum_achse(gx)
    # Erklaerkarten
    kx = fig.add_axes([0.7, 0.08, 0.29, 0.76])
    kx.axis('off')
    kx.set_xlim(0, 1)
    kx.set_ylim(0, 1)
    karten = [
        ('①', 'Genom wird voll', f'{t.coin}-Genom springt auf {4 * s:+d} (alle vier Zeitskalen '
                                  f'{"steigen" if s > 0 else "fallen"}), BTC-Genom {"positiv" if s > 0 else "negativ"}.'),
        ('②', 'Einstieg', f'Die nächste {"grüne" if s > 0 else "rote"} {t.tf}-Kerze schließt '
                          f'({t.t_sig:%d.%m. %H:%M} UTC) → Market-Order nach ~1 min.'),
        ('③', 'Stopp sofort', f'{"Tief" if s > 0 else "Hoch"} der letzten {R.TIMEFRAMES[t.tf]} {t.tf}-Kerzen: '
                              f'{_num(t.sl)} ({t.sl_pct * 100:.1f} % entfernt).'.replace('.', ',', 1)),
        ('④', 'Panzer', f'Kurs erreicht Einstieg + 3 × Stopp-Abstand ({_num(panzer)}) → Stopp wandert auf den '
                        f'Einstieg. Ab jetzt kein Verlust mehr möglich.'),
        ('⑤', 'Genom kippt', f'Am {t.t_out:%d.%m.} fällt das {t.coin}-Genom auf ' + f'{aus_k:+d}'.replace('-', '−') + ' → Position wird '
                             f'geschlossen: {(t.exit / t.fill - 1) * 100 * s:+.0f} % Kurs, {_eur(t.pnl)} USDT.'),
    ]
    y = 0.99
    for n, kopf, txt in karten:
        kx.add_patch(FancyBboxPatch((0.0, y - 0.18), 1.0, 0.17, boxstyle='round,pad=0.008,rounding_size=0.02',
                                    facecolor=PANEL, edgecolor=GRID, linewidth=1))
        kx.text(0.05, y - 0.045, n, fontsize=15, fontweight='bold', color=WARNING, va='center')
        kx.text(0.16, y - 0.045, kopf, fontsize=11, fontweight='bold', color=INK, va='center')
        kx.text(0.05, y - 0.115, _umbruch(txt, 46), fontsize=8.8, color=INK2, va='center', linespacing=1.35)
        y -= 0.2
    _save(fig, 'trade_ablauf.png')


def _umbruch(txt, n):
    import textwrap
    return '\n'.join(textwrap.wrap(txt, n))


# ------------------------------------------------------------------ 5 Gene: wie viel Risiko?
def gene():
    m5, r, b, bis = _sim()
    alle = pd.concat([t for t in r['trades'].values() if len(t)])
    alle = alle[alle.t_in >= VON]
    n_virt = int((alle.risiko == 0).sum())
    z = b[b.pnl.notna()]
    fig = plt.figure(figsize=(13, 6.2), facecolor=SURFACE)
    _title(fig, 'Die Gene entscheiden, wie viel gesetzt wird',
           f'Jedes Konsens-Signal wird geprüft · ohne Gedächtnis läuft der Trade nur virtuell mit (2026: {n_virt} '
           f'virtuelle gegen {len(b)} echte Trades)')
    ax = fig.add_axes([0.01, 0.06, 0.55, 0.76])
    ax.axis('off')
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)

    def knoten(x, y, w, h, txt, c, fs=10):
        ax.add_patch(FancyBboxPatch((x - w / 2, y - h / 2), w, h, boxstyle='round,pad=0.05,rounding_size=0.25',
                                    facecolor=PANEL, edgecolor=c, linewidth=2))
        ax.text(x, y, txt, ha='center', va='center', fontsize=fs, color=INK, linespacing=1.4)

    def pfeil(x0, y0, x1, y1, lab=None, c=MUTED):
        ax.annotate('', xy=(x1, y1), xytext=(x0, y0), arrowprops=dict(arrowstyle='-|>', color=c, lw=1.6))
        if lab:
            ax.text((x0 + x1) / 2 + (0.15 if x0 == x1 else 0), (y0 + y1) / 2 + (0 if x0 == x1 else 0.35), lab,
                    fontsize=9, color=c, fontweight='bold', va='center', ha='left' if x0 == x1 else 'center')

    knoten(2.6, 9.0, 4.4, 1.2, 'Konsens-Signal\n(Genom ±4, BTC gleich, Kerzenfarbe)', WARNING)
    knoten(2.6, 6.6, 4.6, 1.5, 'Gedächtnis: die letzten 2 N&W-Trades\nderselben Seite waren Verluste?', VIOLET)
    pfeil(2.6, 8.4, 2.6, 7.35)
    knoten(8.2, 6.6, 2.8, 1.2, '0 %  virtuell\n(belegt nur die Kette)', MUTED)
    pfeil(4.9, 6.6, 6.8, 6.6, 'nein', MUTED)
    knoten(2.6, 4.0, 4.6, 1.6, 'N  Coin hinkt BTC hinterher?\nW  ≥ 2 % der 69 Coins im vollen\n     Gegen-Genom?', AQUA,
           fs=9.5)
    pfeil(2.6, 5.85, 2.6, 4.8, 'ja', GOOD)
    knoten(1.3, 1.2, 2.3, 1.3, 'N und W\n8 % Risiko', GOOD, fs=10.5)
    knoten(4.25, 1.2, 2.5, 1.3, 'nur N oder W\n2 % Risiko', BLUE, fs=10.5)
    knoten(7.6, 1.2, 2.5, 1.3, 'keins\n0 %  virtuell', MUTED, fs=10.5)
    pfeil(1.9, 3.2, 1.3, 1.85)
    pfeil(2.9, 3.2, 4.0, 1.85)
    pfeil(4.9, 3.6, 7.2, 1.85)
    ax.text(0.2, 0.0, 'Danach die Membran: je Unterkonto höchstens 15 % offenes Risiko (gepanzerte Trades zählen nicht).',
            fontsize=8.5, color=ORANGE, va='center')
    # rechts: Ergebnis je Gruppe
    bx = fig.add_axes([0.62, 0.14, 0.35, 0.62])
    _ax(bx)
    gr = [('N und W\n8 %', z[z.N & z.W], GOOD), ('nur W\n2 %', z[~z.N & z.W], BLUE), ('nur N\n2 %', z[z.N & ~z.W], AQUA)]
    vals = [g.pnl.sum() for _, g, _ in gr]
    bx.bar(range(3), vals, color=[c for _, _, c in gr], width=0.6)
    for i, (lab, g, c) in enumerate(gr):
        bx.text(i, max(vals[i], 0) + max(vals) * 0.03, f'{vals[i]:+.0f} USDT\n{len(g)} Trades\n'
                                                        f'{(g.pnl > 0).mean() * 100:.0f} % Gewinner',
                ha='center', va='bottom', fontsize=9.5, color=INK)
    bx.set_xticks(range(3))
    bx.set_xticklabels([l for l, _, _ in gr], fontsize=10, color=INK2)
    bx.set_ylim(min(0, min(vals)) - max(vals) * 0.05, max(vals) * 1.35)
    bx.axhline(0, color=MUTED, linewidth=1)
    bx.set_title('Gewinn 2026 je Gruppe (Start 100 USDT)', fontsize=11, color=INK, loc='left', pad=10)
    _save(fig, 'gene.png')


# ------------------------------------------------------------------ 6 Equity 2026 mit Unterkonten
def equity():
    m5, r, b, bis = _sim()
    g = r['gesamt']
    tag = g.resample('1D').last().ffill()
    tag = tag[tag.index >= VON]
    tag = pd.concat([pd.Series([100.0], index=[VON]), tag])
    tag = tag[~tag.index.duplicated(keep='last')]
    dd = (1 - tag / tag.cummax()) * 100
    me = tag.resample('M').last()
    mon = (me / me.shift(1).fillna(100.0) - 1) * 100
    z = b[b.pnl.notna()]
    fig = plt.figure(figsize=(13, 7.4), facecolor=SURFACE)
    _title(fig, f'100 USDT ab 01.01.2026 → {tag.iloc[-1]:.0f} USDT',
           f'Simulation mit dem Live-Code (dnabot.h76.system) auf Bitget-Kerzen bis {bis:%d.%m.%Y} · {len(z)} '
           f'geschlossene Trades · größter Rückgang {dd.max():.0f} % · Tiefststand {tag.min():.0f} USDT')
    ax = fig.add_axes([0.06, 0.42, 0.86, 0.42])
    _ax(ax)
    ax.fill_between(tag.index, 100, tag.values, where=tag.values >= 100, color=AQUA, alpha=0.15, linewidth=0)
    ax.fill_between(tag.index, 100, tag.values, where=tag.values < 100, color=CRITICAL, alpha=0.18, linewidth=0)
    for tf, s in r['kurven'].items():
        st = s.resample('1D').last().ffill()
        st = st[st.index >= VON]
        ax.plot(st.index, st.values * 4, color=TF_FARBE[tf], linewidth=1, alpha=0.7)
        ax.annotate(f'{tf} ×4', xy=(st.index[-1], st.iloc[-1] * 4), xytext=(6, 0), textcoords='offset points',
                    color=TF_FARBE[tf], fontsize=8.5, va='center')
    ax.plot(tag.index, tag.values, color=INK, linewidth=2.6)
    ax.axhline(100, color=MUTED, linewidth=1, linestyle=(0, (4, 4)))
    ax.scatter([tag.index[-1]], [tag.iloc[-1]], s=60, color=INK, zorder=5, edgecolor=SURFACE, linewidth=1.5)
    ax.annotate(f'{tag.iloc[-1]:.0f} USDT', xy=(tag.index[-1], tag.iloc[-1]), xytext=(-12, 12),
                textcoords='offset points', color=INK, fontsize=11.5, fontweight='bold', ha='right')
    ax.set_ylabel('Konto (USDT)')
    ax.set_xlim(VON, tag.index[-1] + pd.Timedelta(days=22))
    _monat_achse(ax, VON, tag.index[-1])
    ax.text(0.01, 0.95, 'weiß = Gesamtkonto · dünn = die 4 Unterkonten (je ¼ des Kapitals, ×4 zum Vergleich)',
            transform=ax.transAxes, fontsize=9, color=INK2, va='top')
    bx = fig.add_axes([0.06, 0.08, 0.86, 0.24])
    _ax(bx)
    x = np.arange(len(mon))
    bx.bar(x, mon.values, color=[GOOD if v >= 0 else CRITICAL for v in mon.values], width=0.62)
    for i, v in enumerate(mon.values):
        bx.text(i, v + (4 if v >= 0 else -4), f'{round(v) + 0:+d} %'.replace('-', '−'), ha='center',
                va='bottom' if v >= 0 else 'top',
                fontsize=9.5, color=INK, fontweight='bold')
    bx.axhline(0, color=MUTED, linewidth=1)
    bx.set_xticks(x)
    bx.set_xticklabels([MONATE[m.month - 1] for m in mon.index])
    bx.set_ylabel('Monat')
    bx.set_ylim(min(mon.min(), 0) - mon.max() * 0.16, mon.max() * 1.2)
    _save(fig, 'equity_2026.png')


# ------------------------------------------------------------------ 7 Ergebnisse
def ergebnisse():
    m5, r, b, bis = _sim()
    z = b[b.pnl.notna()].copy()
    z['tage'] = (z.t_out - z.t_in).dt.total_seconds() / 86400
    fig = plt.figure(figsize=(13, 5.2), facecolor=SURFACE)
    _title(fig, 'Woher der Gewinn kommt (2026)',
           f'{len(z)} geschlossene Trades · Trefferquote {(z.pnl > 0).mean() * 100:.0f} % · kleine Verluste am '
           f'Stopp, große Gewinne, wenn der Trend Wochen läuft')
    a1 = fig.add_axes([0.05, 0.14, 0.26, 0.62])
    a2 = fig.add_axes([0.38, 0.14, 0.27, 0.62])
    a3 = fig.add_axes([0.73, 0.14, 0.25, 0.62])
    for a in (a1, a2, a3):
        _ax(a)
    arten = [('Genom-Ausstieg', z[z.art == 'Konsens'], GOOD), ('Stopp', z[z.art == 'SL'], CRITICAL)]
    for i, (lab, g, c) in enumerate(arten):
        a1.bar(i, g.pnl.sum(), color=c, width=0.6)
        a1.text(i, max(g.pnl.sum(), 0) + 12, f'{g.pnl.sum():+.0f} USDT\n{len(g)} Trades', ha='center', va='bottom',
                fontsize=9.5, color=INK)
    a1.axhline(0, color=MUTED, linewidth=1)
    a1.set_xticks([0, 1])
    a1.set_xticklabels([l for l, _, _ in arten], color=INK2)
    a1.set_ylim(min(0, z[z.art == 'SL'].pnl.sum()) - 40, z[z.art == 'Konsens'].pnl.sum() * 1.3)
    a1.set_title('Ausstiegsart', fontsize=11, color=INK, loc='left')
    bins = [0, 1, 3, 7, 14, 30, 60, 120]
    lbl = ['<1', '1–3', '3–7', '7–14', '14–30', '30–60', '60+']
    for j, (lab, g, c) in enumerate(arten):
        h = np.histogram(g.tage.clip(upper=119), bins=bins)[0]
        a2.bar(np.arange(len(h)) + (j - 0.5) * 0.38, h, width=0.38, color=c, label=lab)
    a2.set_xticks(range(len(lbl)))
    a2.set_xticklabels(lbl, fontsize=9)
    a2.set_xlabel('Haltedauer (Tage)')
    a2.set_ylabel('Trades')
    a2.legend(frameon=False, fontsize=9, labelcolor=INK2)
    a2.set_title('Stopps kommen schnell, Gewinne brauchen Zeit', fontsize=11, color=INK, loc='left')
    jc = z.groupby('coin').pnl.sum().sort_values()
    a3.barh(range(len(jc)), jc.values, color=[GOOD if v >= 0 else CRITICAL for v in jc.values], height=0.65)
    a3.set_yticks(range(len(jc)))
    a3.set_yticklabels(jc.index, fontsize=8.5, color=INK2)
    a3.grid(axis='y', visible=False)
    a3.grid(axis='x', color=GRID)
    for i, v in enumerate(jc.values):
        a3.text(v + jc.max() * 0.02 if v >= 0 else v - jc.max() * 0.02, i, f'{v:+.0f}', va='center',
                ha='left' if v >= 0 else 'right', fontsize=8, color=INK2)
    a3.set_xlim(min(0, jc.min()) - jc.max() * 0.1, jc.max() * 1.2)
    a3.set_title('Gewinn je Coin (USDT)', fontsize=11, color=INK, loc='left')
    _save(fig, 'ergebnisse.png')


# ------------------------------------------------------------------ 8 Beispiele
def beispiele():
    m5, r, b, bis = _sim()
    z = b[b.pnl.notna()].drop_duplicates(['coin', 't_in']).copy()
    haupt = _haupt_trade(b)
    z = z[~((z.coin == haupt.coin) & (z.t_in == haupt.t_in))]
    wahl = []
    for seite, gewinn in ((1, True), (1, True), (-1, True), (1, False), (-1, False), (-1, True)):
        kand = z[(z.seite == seite) & ((z.pnl > 0) == gewinn) & ~z.index.isin([w.name for w in wahl])]
        kand = kand[~kand.coin.isin([w.coin for w in wahl])] if len(kand[~kand.coin.isin([w.coin for w in wahl])]) \
            else kand
        if not len(kand):
            continue
        wahl.append(kand.sort_values('pnl', ascending=not gewinn).iloc[0])
    fig, axes = plt.subplots(2, 3, figsize=(13, 7.6), facecolor=SURFACE)
    fig.subplots_adjust(left=0.05, right=0.98, top=0.82, bottom=0.07, hspace=0.42, wspace=0.22)
    _title(fig, 'Echte Trades 2026: Gewinner und Verlierer, Long und Short',
           'Gelb = Einstieg · rot gestrichelt = Stopp · türkis = Panzer (Stopp wandert auf den Einstieg) · '
           'Punkt = Ausstieg · Tageskerzen, bei kurzen Trades 4h')
    for ax, t in zip(axes.ravel(), wahl):
        _ax(ax)
        dauer = t.t_out - t.t_in
        regel = '1D' if dauer > pd.Timedelta(days=8) else '4h'
        rand = max(dauer * 0.35, pd.Timedelta(days=10) if regel == '1D' else pd.Timedelta(days=2))
        d = _resample(m5[t.coin], regel)
        d = d[(d.index >= t.t_in - rand) & (d.index <= t.t_out + rand * 0.6)]
        _kerzen(ax, d)
        c = GOOD if t.pnl > 0 else CRITICAL
        ax.axvspan(t.t_in, t.t_out, color=c, alpha=0.07)
        ax.plot([t.t_in, t.t_out], [t.fill, t.fill], color=WARNING, linewidth=1.5)
        if pd.notna(t.tbe):
            ax.plot([t.t_in, t.tbe], [t.sl, t.sl], color=CRITICAL, linewidth=1.5, linestyle=(0, (4, 3)))
            ax.scatter([t.tbe], [t.fill + t.seite * R.PANZER_R * abs(t.fill - t.sl)], s=30, color=AQUA, zorder=6)
        else:
            ax.plot([t.t_in, t.t_out], [t.sl, t.sl], color=CRITICAL, linewidth=1.5, linestyle=(0, (4, 3)))
        ax.scatter([t.t_in], [t.fill], s=45, color=WARNING, zorder=6, edgecolor=SURFACE)
        ax.scatter([t.t_out], [t.exit], s=55, color=c, zorder=6, edgecolor=SURFACE)
        art = 'Genom kippt' if t.art == 'Konsens' else 'Stopp'
        ax.set_title(f'{t.coin} {t.tf} {"Long" if t.seite > 0 else "Short"}', fontsize=10.5, color=INK,
                     loc='left', fontweight='bold')
        ax.text(0.99, 1.02, f'{art} · {_eur(t.pnl)} USDT', transform=ax.transAxes, ha='right', va='bottom',
                fontsize=9.5, color=c, fontweight='bold')
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=4, minticks=3))
        _datum_achse(ax, '%d.%m.' if regel == '1D' else '%d.%m. %Hh')
        ax.tick_params(labelsize=8)
    for ax in axes.ravel()[len(wahl):]:
        ax.axis('off')
    _save(fig, 'beispiele.png')


ALLE = dict(ablauf=ablauf, genom=genom, genom_karte=genom_karte, trade_ablauf=trade_ablauf, gene=gene, equity=equity,
            ergebnisse=ergebnisse, beispiele=beispiele)

if __name__ == '__main__':
    for name in (sys.argv[1:] or ALLE):
        ALLE[name]()
