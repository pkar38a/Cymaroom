# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""PDF acoustic report, made from the results.json of the last completed calculation."""
import datetime
import io
import os
from xml.sax.saxutils import escape

import numpy as np
from matplotlib import font_manager, ft2font, rcParams
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patheffects import withStroke
from matplotlib.ticker import MaxNLocator
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame, Image, KeepTogether, NextPageTemplate, PageBreak,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)

from .maps import decode

INK, MUTED, LINE, SOFT = "#1c2430", "#5d6877", "#d4dae1", "#f3f5f8"
BLUE, ORANGE = "#1f5fae", "#d9602b"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7", "#8b95a1"]
W = A4[0] - 40 * mm
TRIAL = "For trial use only"
ABOUT = {"T30": ("T30", "s", 2), "EDT": ("EDT", "s", 2), "T20": ("T20", "s", 2), "C80": ("C80", "dB", 1), "C50": ("C50", "dB", 1),
         "D50": ("D50", "%", 0), "Ts": ("Ts", "ms", 0), "G": ("G", "dB", 1), "SPL": ("SPL", "dB", 1), "LF": ("LF", "", 2), "LG": ("LG", "dB", 1)}


def _fonts():
    """Segoe UI on Windows, otherwise DejaVu Sans, which comes with matplotlib. Both have Greek."""
    win = os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts")
    dv = os.path.join(os.path.dirname(font_manager.__file__), "mpl-data", "fonts", "ttf")
    sets = [[os.path.join(win, x) for x in ("segoeui.ttf", "segoeuib.ttf")], [os.path.join(dv, x) for x in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf")]]
    for a, b in sets:
        try:
            pdfmetrics.registerFont(TTFont("R", a)); pdfmetrics.registerFont(TTFont("B", b))
            pdfmetrics.registerFontFamily("R", normal="R", bold="B", italic="R", boldItalic="B")
            font_manager.fontManager.addfont(a); font_manager.fontManager.addfont(b)
            return font_manager.FontProperties(fname=a).get_name()
        except Exception:
            continue
    raise RuntimeError("No usable font was found")


def _style(name, size, lead, font="R", color=INK, **k):
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=lead, textColor=color, **k)


BODY = _style("body", 9.5, 14, spaceAfter=5)
SMALL = _style("small", 8, 11, color=MUTED, spaceAfter=4)
H1 = _style("h1", 16, 20, "B", spaceBefore=0, spaceAfter=8)
H2 = _style("h2", 11, 15, "B", spaceBefore=10, spaceAfter=5, keepWithNext=1)
CELL = _style("cell", 8, 10.5)
CELLB = _style("cellb", 8, 10.5, "B")
BUL = _style("bul", 9.5, 14, leftIndent=11, bulletIndent=1, spaceAfter=3)

T = lambda x: escape(str(x))
P = lambda x, s=BODY: Paragraph(x, s)


def fmt(v, key):
    return "–" if v is None or not np.isfinite(v) else signed(v, ABOUT[key][2])


def signed(v, digits, plus=False):
    """A number with a proper minus sign, and never "-0"."""
    v = round(float(v), digits) + 0.0
    return f"{v:{'+' if plus else ''}.{digits}f}".replace("-", "\u2212")


def _png(fig, width):
    for a in fig.axes:
        a.patch.set_alpha(0)                               # the watermark shows through
    b = io.BytesIO(); FigureCanvasAgg(fig).print_figure(b, dpi=210, format="png", facecolor="none"); b.seek(0)
    w, h = fig.get_size_inches()
    return Image(b, width, width * h / w)


def _axes(ax):
    ax.spines[["top", "right"]].set_visible(False); ax.spines[["left", "bottom"]].set_color("#9aa4b0")
    ax.grid(axis="y", color=LINE, lw=.6); ax.set_axisbelow(True); ax.tick_params(colors=MUTED, labelsize=8, length=0)


def _table(data, widths, num_from=1, extra=(), bold_first=False):
    rows = [[P(T(c), CELLB) if i == 0 and isinstance(c, str) and j < num_from else c for j, c in enumerate(r)] for i, r in enumerate(data)]
    t = Table(rows, widths, repeatRows=1)
    t.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "R", 8), ("FONT", (0, 0), (-1, 0), "B", 8), ("TEXTCOLOR", (0, 0), (-1, -1), INK),
                           ("ALIGN", (num_from, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("LINEBELOW", (0, 0), (-1, 0), .8, INK), ("LINEBELOW", (0, 1), (-1, -1), .35, LINE),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.4),
                           ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3), *extra]))
    return t


class Results:
    def __init__(self, d):
        self.d = d; self.rows = d["rows"]; self.bands = sorted({r["band"] for r in self.rows})
        self.how = {r["band"]: r["how"] for r in self.rows}

    def values(self, key, band):
        return [r[key] for r in self.rows if r["band"] == band and r.get(key) is not None]

    def mean(self, key, band):
        v = self.values(key, band)
        return float(np.mean(v)) if v else None

    def mid(self):
        """Octaves that describe the middle frequencies. Two different methods are never averaged together."""
        m = [b for b in (500, 1000) if b in self.bands]
        if len({self.how[b] for b in m}) > 1:
            m = [b for b in m if self.how[b] == "wave"]
        return m or self.bands[-1:]

    def mid_mean(self, key):
        v = [self.mean(key, b) for b in self.mid()]; v = [x for x in v if x is not None]
        return float(np.mean(v)) if v else None


def mid_label(R):
    m = R.mid()
    return f"{m[0]} and {m[-1]} Hz" if len(m) > 1 else f"{m[0]} Hz"


# ---- drawings
def _axonometric(d, size=(7.2, 4.1)):
    fig = Figure(size); ax = fig.add_axes([0, 0, 1, 1]); ya, pi = np.radians(-52), np.radians(27)
    r = np.array([-np.sin(ya), np.cos(ya), 0]); f = np.array([np.cos(ya) * np.cos(pi), np.sin(ya) * np.cos(pi), np.sin(pi)]); u = np.cross(f, r)
    pr = lambda q: (np.dot(q, r), np.dot(q, u))
    for e in d["edges"]:
        a, b = pr(e[:3]), pr(e[3:]); ax.plot([a[0], b[0]], [a[1], b[1]], color="#7d8896", lw=.8, solid_capstyle="round")
    for g, c, mk in (("sources", ORANGE, "^"), ("receivers", BLUE, "o")):
        for n, q in d[g].items():
            a, z = pr(q), pr([q[0], q[1], 0]); ax.plot([a[0], z[0]], [a[1], z[1]], color=c, lw=.7, ls=":")
            ax.plot(*a, mk, color=c, ms=6); ax.annotate(n, a, (5, 5), textcoords="offset points", fontsize=8.5, color=c, weight="bold")
    ax.set_aspect("equal"); ax.margins(.03); ax.axis("off")
    return fig


def _labels(ax, pts):
    """Names beside points, moved up where they would overlap. pts: (name, x, y, colour) in inches of the drawing."""
    placed = []
    for n, x, y, c, xy in sorted(pts, key=lambda p: (p[2], p[1])):
        ly = y + .05
        while any(abs(x - a) < .09 * max(len(n), m) + .06 and abs(ly - q) < .14 for a, q, m in placed):
            ly += .14
        placed.append((x, ly, len(n))); ax.annotate(n, xy, (5, (ly - y) * 72), textcoords="offset points", fontsize=8.5, color=c, weight="bold")


def _views(d):
    L = d["size"]; side = min(6.2 / (2 * L[0]), 4.6 / max(L[1], L[2])); over = min(6.7 / L[0], 5.6 / (L[1] + L[2]))
    if side >= over * .9:
        k = side; fig = Figure((7.2, k * max(L[1], L[2]) + .65)); H = fig.get_figheight()
        place = [(0, 1, .4, .3, "Plan"), (0, 2, max(.4 + k * L[0] + .55, 3.75) if k * L[0] < 3.1 else .4 + k * L[0] + .5, .3, "Section")]
    else:
        k = over; fig = Figure((7.2, k * (L[1] + L[2]) + 1.15)); H = fig.get_figheight()
        place = [(0, 1, .4, .28, "Plan"), (0, 2, .4, k * L[1] + .83, "Section")]
    for a, b, x0, y0, t in place:
        ax = fig.add_axes([x0 / 7.2, y0 / H, k * L[a] / 7.2, k * L[b] / H]); pts = []
        for e in d["edges"]:
            ax.plot([e[a], e[a + 3]], [e[b], e[b + 3]], color="#7d8896", lw=.8, clip_on=False)
        for g, c, mk in (("sources", ORANGE, "^"), ("receivers", BLUE, "o")):
            for n, q in d[g].items():
                ax.plot(q[a], q[b], mk, color=c, ms=6, clip_on=False); pts.append((n, k * q[a], k * q[b], c, (q[a], q[b])))
        _labels(ax, pts)
        ax.set_xlim(0, L[a]); ax.set_ylim(0, L[b]); ax.spines[:].set_visible(False); ax.tick_params(colors=MUTED, labelsize=7.5, length=2)
        ax.locator_params(nbins=6, steps=[1, 2, 5, 10]); ax.set_title(f"{t} (m)", loc="left", fontsize=9, color=INK, weight="bold")
    return fig


def _by_octave(R, keys, unit, target=None, size=(7.2, 2.75), band=True, zero=False):
    fig = Figure(size); ax = fig.add_axes([.07, .15, .91, .72]); _axes(ax); x = np.arange(len(R.bands))
    for key, c, mk in zip(keys, (BLUE, ORANGE), "os"):
        y = np.array([np.nan if R.mean(key, b) is None else R.mean(key, b) for b in R.bands], float)
        if band:
            lo, hi = ([f(R.values(key, b)) if R.values(key, b) else np.nan for b in R.bands] for f in (min, max))
            ax.fill_between(x, np.array(lo, float), np.array(hi, float), color=c, alpha=.13, lw=0)
        for i in range(len(x) - 1):                    # dashed where the method changes
            ax.plot(x[i:i + 2], y[i:i + 2], color=c, lw=1.8, ls="-" if R.how[R.bands[i]] == R.how[R.bands[i + 1]] else (0, (2, 2)))
        for i, b in enumerate(R.bands):
            ax.plot(x[i], y[i], mk, ms=6.5, mec=c, mew=1.6, mfc=c if R.how[b] == "wave" else "white")
        ax.plot([], [], color=c, marker=mk, lw=1.8, label=ABOUT[key][0])
    if target:
        ax.axhline(target, color=INK, lw=1, ls=(0, (5, 3))); ax.plot([], [], color=INK, lw=1, ls=(0, (5, 3)), label=f"target {target:g} s")
    if "diffusion" in R.how.values():
        ax.plot([], [], "o", mfc="white", mec=MUTED, mew=1.4, ls="", label="diffusion method")
    if zero:
        ax.set_ylim(0, None)
    ax.margins(y=.15); ax.set_xticks(x, [str(b) for b in R.bands]); ax.set_xlim(-.4, len(x) - .6)
    ax.set_title(unit, loc="left", fontsize=8.5, color=MUTED); ax.set_xlabel("Hz", fontsize=8, color=MUTED, labelpad=1, loc="right")
    if len(ax.get_legend_handles_labels()[0]) > 1:
        fig.legend(*ax.get_legend_handles_labels(), loc="upper right", bbox_to_anchor=(.985, 1), ncols=5, frameon=False, fontsize=8, labelcolor=INK)
    return fig


def _small(R, key, title):
    fig = Figure((3.5, 1.95)); ax = fig.add_axes([.12, .15, .86, .67]); _axes(ax); x = np.arange(len(R.bands)); some = False
    for i, b in enumerate(R.bands):
        v = R.values(key, b)
        if v:
            some = True; m = np.mean(v); ax.plot([i, i], [min(v), max(v)], color=BLUE, lw=5, alpha=.22, solid_capstyle="round")
            ax.plot(i, m, "o", ms=6, mec=BLUE, mew=1.5, mfc=BLUE if R.how[b] == "wave" else "white")
    ax.margins(y=.18); ax.set_xticks(x, [str(b) for b in R.bands]); ax.tick_params(labelsize=7.5); ax.set_xlim(-.5, len(x) - .5)
    ax.set_title(title, loc="left", fontsize=9, color=INK, weight="bold")
    return fig if some else None


def _absorption(d, R):
    fig = Figure((7.2, 2.9)); ax = fig.add_axes([.07, .13, .5, .74]); _axes(ax); x = np.arange(len(R.bands)); base = np.zeros(len(x))
    S = [(s["name"], [s["area"] * s["alpha"][d["all_bands"].index(b)] for b in R.bands]) for s in d["surfaces"]]
    S.sort(key=lambda s: -sum(s[1]))
    if len(S) > 8:
        S = S[:7] + [("Other surfaces", list(np.sum([s[1] for s in S[7:]], 0)))]
    for (n, a), c in zip(S, SERIES):
        ax.bar(x, a, .62, base, color=c, label=n if len(n) < 50 else n[:48] + "...", edgecolor="white", lw=.6); base += np.array(a)
    ax.set_xticks(x, [str(b) for b in R.bands]); ax.set_title("Equivalent absorption area (m²)", loc="left", fontsize=8.5, color=MUTED)
    h, l = ax.get_legend_handles_labels(); fig.legend(h[::-1], l[::-1], loc="center left", bbox_to_anchor=(.58, .5), frameon=False, fontsize=7.2, labelcolor=INK)
    return fig


def _decays(d, s, r, bands):
    n = len(bands); fig = Figure((7.2, 1.2 * n + .35)); H = fig.get_figheight()
    for i, b in enumerate(bands):
        c = d["curves"][f"{s}|{r}|{b}"]; y = (H - .22 - 1.2 * (i + 1) + .27) / H
        a1 = fig.add_axes([.105, y, .40, .83 / H]); a2 = fig.add_axes([.58, y, .40, .83 / H])
        e = np.array(c["e"], float); top = e.max() + 3; a1.plot(c["te"], e, lw=.55, color=BLUE); a1.set_ylim(top - 50, top); a1.set_xlim(-10, 250)
        a2.plot(c["t"], c["L"], lw=1.5, color=BLUE); a2.set_ylim(-62, 2); a2.set_yticks([0, -20, -40, -60]); a2.set_xlim(0, None)
        for a in (a1, a2):
            _axes(a); a.tick_params(labelsize=7)
        fig.text(.0, y + .42 / H, f"{b} Hz", fontsize=8.5, weight="bold", color=INK, va="center")
        if i == 0:
            a1.set_title("Echogram (dB/ms), 0 to 250 ms", loc="left", fontsize=8.5, color=MUTED); a2.set_title("Decay curve (dB), time in s", loc="left", fontsize=8.5, color=MUTED)
    return fig


# ---- text
def findings(d, R, target):
    out = []; m = mid_label(R); v = R.mid_mean("T30"); e = R.mid_mean("EDT")
    if v is not None:
        a = [x for b in R.mid() for x in R.values("T30", b)]
        out.append(f"The reverberation time T30 at {m} is <b>{v:.2f} s</b>, averaged over all positions (from {min(a):.2f} to {max(a):.2f} s)."
                   + (f" The early decay time EDT is {e:.2f} s." if e is not None else ""))
        if target:
            q = v - target
            out.append(f"The target entered for this room is {target:g} s. The calculated value is " + (
                "equal to it." if abs(q) < .005 else f"{abs(q):.2f} s ({abs(100 * q / target):.0f}%) {'above' if q > 0 else 'below'} it."))
    v80, vd = R.mid_mean("C80"), R.mid_mean("D50")
    if v80 is not None:
        out.append(f"At {m} the average clarity C80 is {fmt(v80, 'C80')} dB and the average definition D50 is {fmt(vd, 'D50')}%.")
    i = d["all_bands"].index(R.mid()[0]); S = [(s["area"] * s["alpha"][i], s["name"]) for s in d["surfaces"]]; tot = sum(x[0] for x in S)
    if tot > 0:
        a, n = max(S); out.append(f"At {R.mid()[0]} Hz the largest share of the absorption, {100 * a / tot:.0f}%, comes from: {T(n)}.")
    return out


def cautions(d, R):
    out = []; W_ = [b for b in R.bands if R.how[b] == "wave"]; D_ = [b for b in R.bands if R.how[b] == "diffusion"]
    if D_:
        out.append(f"{', '.join(map(str, D_))} Hz were calculated with the diffusion equation. It assumes a diffuse field and ignores the scattering coefficients, "
                   "and it underestimates reverberation time when absorption is unevenly distributed. C50, C80, D50 and Ts are indicative there; LF and LG are not given.")
    jump = [f"{a} and {b}" for a, b in zip(R.bands, R.bands[1:]) if R.how[a] != R.how[b]]
    if jump:
        out.append(f"The method changes between {', '.join(jump)} Hz. A step in the results at that point can come from the method and not from the room.")
    lo = R.mean("T30", 500) or R.mean("T30", 250) or R.mid_mean("T30")
    if lo:
        fs = 2000 * np.sqrt(lo / d["volume"])
        out.append(f"The Schroeder frequency is about {fs:.0f} Hz. Below it single room modes dominate and results change strongly from one position to another.")
        low = [b for b in D_ if b < fs]
        if low:
            out.append(f"{', '.join(map(str, low))} Hz lie below the Schroeder frequency but were calculated with the diffusion equation, which does not include room modes. "
                       "Treat these values as rough indications; the wave method is the right one there.")
    c = [r for r in R.rows if r.get("curvature") is not None and abs(r["curvature"]) > 10]
    if c:
        t = ", ".join(f"{r['source']}-{r['receiver']} {r['band']} Hz (" + signed(r["curvature"], 0, True) + "%)" for r in c[:8])
        out.append(f"The decay is not a straight line (curvature C beyond 10%) at: {T(t)}" + (f" and {len(c) - 8} more" if len(c) > 8 else "") + ". There a single reverberation time does not describe the room well.")
    nan = sorted({r["band"] for r in R.rows if r.get("T30") is None})
    if nan:
        out.append(f"T30 could not be evaluated at every position at {', '.join(map(str, nan))} Hz, because the calculated decay was too short. Averages use the remaining positions.")
    return out


def _maps(M, i, source, band, keys):
    """The chosen parameters on one map surface, each with a colour scale of its own. One figure for every row of pictures."""
    S = M["surfaces"][i]; p = next((q for q in M["pictures"] if (q["surface"], q["source"], q["band"]) == (i, source, band)), None); Z = []
    for k in keys if p else ():
        z = decode(p, "G" if k == "SPL" else k)
        if z is not None and (k != "SPL" or M.get("Lw")):
            Z.append((k, z + M["Lw"][M["all_bands"].index(band)] - 31 if k == "SPL" else z))
    a0, b0, a1, b1 = S["box"]; a, b = a1 - a0, b1 - b0; cols = 1 if a > 3.2 * b else 3 if b > 1.3 * a else 2
    w = 7.2 / cols; k = min((w - .95) / a, 2.6 / b); ph = k * b; H = ph + .62; out = []
    dots = [(n, float(np.dot(q, S["u"])), float(np.dot(q, S["v"])), c, mk) for g, c, mk in (("sources", ORANGE, "^"), ("receivers", INK, "o"))
            for n, q in M[g].items() if g == "receivers" or n == source]
    for j, (key, z) in enumerate(Z):
        if j % cols == 0:
            fig = Figure((7.2, H)); out.append(fig)
        x0, y0 = w * (j % cols) + .32, .3
        ax = fig.add_axes([x0 / 7.2, y0 / H, k * a / 7.2, ph / H]); lo, hi = np.nanpercentile(z, [2, 98]); dg = ABOUT[key][2]
        im = ax.imshow(z.T, origin="lower", extent=(p["u0"], p["u0"] + p["nu"] * p["du"], p["v0"], p["v0"] + p["nv"] * p["dv"]), cmap="viridis",
                       vmin=lo, vmax=max(hi, lo + 10. ** -dg), interpolation="nearest", aspect="auto")
        for l in S["lines"]:
            ax.plot(l[::2], l[1::2], color=INK, lw=.8, clip_on=False)
        for n, u, v, c, mk in dots:
            if a0 <= u <= a1 and b0 <= v <= b1:
                ax.plot(u, v, mk, color=c, mec="white", mew=.8, ms=5); ax.annotate(n, (u, v), (4, 3), textcoords="offset points", fontsize=7, color=c, weight="bold",
                                                                                 path_effects=[withStroke(linewidth=2, foreground="white")])
        ax.set_xlim(a0, a1); ax.set_ylim(b0, b1); ax.spines[:].set_visible(False); ax.tick_params(colors=MUTED, labelsize=6.5, length=2); ax.locator_params(nbins=6, steps=[1, 2, 5, 10])
        ax.set_title(f"{ABOUT[key][0]}" + (f" ({ABOUT[key][1]})" if ABOUT[key][1] else "") + f", {band} Hz", loc="left", fontsize=8.5, color=INK, weight="bold")
        cb = fig.colorbar(im, cax=fig.add_axes([(x0 + k * a + .08) / 7.2, y0 / H, .09 / 7.2, ph / H])); cb.outline.set_visible(False)
        cb.ax.tick_params(colors=MUTED, labelsize=6.5, length=0); cb.locator = MaxNLocator(5); cb.update_ticks()
    return out


def _map_pages(M, R, sel):
    """Maps by surface, source and octave. sel: the user's choice, or None for the main parameters at one octave."""
    if sel is None:
        band = 1000 if R.how.get(1000) == "wave" else R.mid()[0]
        sel = dict(surfaces=[S["name"] for S in M["surfaces"]], sources=list(M["sources"]), cells=[f"{k}|{band}" for k in ("T30", "EDT", "C80", "D50", "G", "LF")])
    out = []; bands = sorted({p["band"] for p in M["pictures"]})
    for i, S in enumerate(M["surfaces"]):
        for so in M["sources"]:
            if S["name"] not in sel["surfaces"] or so not in sel["sources"]:
                continue
            for b in bands:
                figs = _maps(M, i, so, b, [k for k in ABOUT if f"{k}|{b}" in sel["cells"]])
                if not figs:
                    continue
                flat = f", z = {S['d']:.2f} m" if abs(S["n"][2]) > .999 else ""; how = " (diffusion method)" if R.how.get(b) == "diffusion" else ""
                out.append(KeepTogether([P(f"{T(S['name'])}{flat}, source {T(so)}, {b} Hz{how}", H2), _png(figs[0], W)])); out += [_png(f, W) for f in figs[1:]]
    if out:
        out = [PageBreak(), P("Maps", H1), P("Values in the cubes of the calculation grid that each map surface cuts, for every octave. Every picture has its own colour scale, "
                                             "from the 2nd to the 98th percentile; values beyond it take the end colours. Dimensions in m.")] + out
    return out


class _Doc(BaseDocTemplate):
    def __init__(self, path, info, logo):
        super().__init__(path, pagesize=A4, title=info["title"], author=info.get("author") or info.get("company") or "", subject=info.get("project") or "Room acoustics")
        self.info, self.logo = info, logo; f = lambda top, n: Frame(20 * mm, 18 * mm, W, A4[1] - 18 * mm - top, 0, 0, 0, 0, id=n)
        self.addPageTemplates([PageTemplate("cover", [f(20 * mm, "c")], onPage=self.foot), PageTemplate("page", [f(27 * mm, "p")], onPage=self.head)])

    def foot(self, c, _d):
        c.saveState(); c.setFillColor(colors.HexColor("#e3e6ea")); c.setFont("B", 50); c.translate(A4[0] / 2, A4[1] / 2); c.rotate(np.degrees(np.arctan2(A4[1], A4[0])))
        c.drawCentredString(0, -17, TRIAL.upper()); c.restoreState()       # behind the text and the charts
        c.setFont("R", 7.5); c.setFillColor(MUTED)
        c.drawString(20 * mm, 10 * mm, f"Calculated with CymaRoom {self.info['version']}, {self.info['calculated']}   |   © 2026 Acoustic.gr - P. Karampatzakis / info@acoustic.gr")
        if c.getPageNumber() > 1:
            c.drawRightString(A4[0] - 20 * mm, 10 * mm, str(c.getPageNumber()))

    def head(self, c, d):
        self.foot(c, d); y = A4[1] - 14 * mm; c.setFont("R", 8); c.setFillColor(MUTED)
        t = self.info.get("project") or self.info["title"]; right = 20 * mm
        if self.logo:
            w, h = self.logo.getSize(); k = min(28 * mm / w, 8 * mm / h); c.drawImage(self.logo, A4[0] - 20 * mm - w * k, y - 2.5 * mm, w * k, h * k, mask="auto"); right += w * k + 4 * mm
        while pdfmetrics.stringWidth(t, "R", 8) > A4[0] - 20 * mm - right and len(t) > 5:
            t = t[:-4] + "..."
        c.drawString(20 * mm, y, t); c.setStrokeColor(LINE); c.setLineWidth(.6); c.line(20 * mm, y - 4 * mm, A4[0] - 20 * mm, y - 4 * mm)


def make(d, info, path, logo=None):
    """d: results.json. info: details typed by the user. logo: path of a picture or None."""
    fam = _fonts(); old = rcParams["font.family"]; rcParams["font.family"] = fam
    try:
        _make(d, info, path, logo)
    finally:
        rcParams["font.family"] = old


def _make(d, info, path, logo):
    R = Results(d); info = dict(info); info["title"] = info.get("title") or "Room acoustics report"; info["version"] = d["version"]; info["calculated"] = d["date"]
    target = info.get("target") or None; img = None
    if logo and os.path.exists(logo):
        img = ImageReader(logo); img.getSize()
    s = []
    # cover
    if img:
        w, h = img.getSize(); k = min(60 * mm / w, 20 * mm / h); q = Image(logo, w * k, h * k); q.hAlign = "LEFT"; s += [q, Spacer(1, 12 * mm)]
    else:
        s.append(Spacer(1, 12 * mm))
    s += [P(T(info["title"]), _style("t", 25, 31, "B", spaceAfter=3))]
    if info.get("project"):
        s.append(P(T(info["project"]), _style("p", 14, 19, color=BLUE, spaceAfter=6)))
    date = info.get("date") or datetime.date.today().isoformat()
    try:
        date = datetime.date.fromisoformat(date).strftime("%d %B %Y").lstrip("0")
    except ValueError:
        pass
    rows = [(a, info.get(b)) for a, b in (("Client", "client"), ("Location", "location"), ("Prepared by", "author"), ("Company", "company"), ("Reference", "reference"), ("Revision", "revision"))] + [("Date", date)]
    t = Table([[P(a, _style("k", 9, 13, color=MUTED)), P(T(b), _style("v", 9, 13))] for a, b in rows if b], [28 * mm, W - 28 * mm], hAlign="LEFT")
    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    s += [Spacer(1, 3 * mm), t, Spacer(1, 6 * mm), _png(_axonometric(d), W), Spacer(1, 5 * mm)]
    keys = [(k, R.mid_mean(k)) for k in ("T30", "EDT", "C80", "D50", "G")]
    big, sm = _style("big", 17, 21, "B"), _style("lab", 8, 11, color=MUTED)
    cells = [[P(fmt(v, k) + (f" <font size='9'>{ABOUT[k][1]}</font>" if v is not None else ""), big) for k, v in keys], [P(ABOUT[k][0], sm) for k, _ in keys]]
    t = Table(cells, [W / 5] * 5); t.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 1, INK), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, 0), 7), ("BOTTOMPADDING", (0, 0), (-1, 0), 2), ("TOPPADDING", (0, 1), (-1, 1), 0)]))
    s += [t, Spacer(1, 1.5 * mm), P(f"Average of all positions at {mid_label(R)}.", SMALL), NextPageTemplate("page"), PageBreak()]
    # summary
    s += [P("Summary", H1)] + [Paragraph(x, BUL, bulletText="•") for x in findings(d, R, target)]
    if (info.get("comments") or "").strip():
        s += [P("Comments", H2)] + [P(T(x)) for x in info["comments"].splitlines() if x.strip()]
    s += [P("Reverberation by octave", H2), _png(_by_octave(R, ("T30", "EDT"), "Time (s)", target, zero=True), W),
          P("Average of all positions; the shaded area is the range between positions.", SMALL)]
    c = cautions(d, R)
    if c:
        s += [P("Reading the results", H2)] + [Paragraph(x, BUL, bulletText="•") for x in c]
    # room
    s += [PageBreak(), P("Room and positions", H1)]
    L = d["size"]
    s.append(_table([["Volume", "Surface area", "Overall dimensions", "Temperature", "Humidity"],
                     [f"{d['volume']:.0f} m³", f"{sum(x['area'] for x in d['surfaces']):.0f} m²", " × ".join(f"{x:.2f}" for x in L) + " m", f"{d['temperature']:g} °C", f"{d['humidity']:g}%"]], [W * .16, W * .18, W * .34, W * .17, W * .15], 5))
    s += [Spacer(1, 5 * mm), _png(_views(d), W)]
    if d.get("model"):
        s.append(P("The drawings show the whole model. Volume and surface area refer only to the space connected to the source, which is what was calculated.", SMALL))
    pts = [["Point", "x (m)", "y (m)", "z (m)"]] + [[P(f"{lab} {T(n)}", CELL), *[f"{v:.2f}" for v in q]] for g, lab in (("sources", "Source"), ("receivers", "Receiver")) for n, q in d[g].items()]
    s += [P("Coordinates", H2), _table(pts, [W * .4] + [W * .2] * 3)]
    if d.get("Lw"):
        s += [KeepTogether([P("Sound power level of the source (dB)", H2), _table([[str(b) + " Hz" for b in R.bands], [f"{d['Lw'][d['all_bands'].index(b)]:.1f}" for b in R.bands]], [W / len(R.bands)] * len(R.bands), 0)])]
    # materials
    n = len(R.bands); q = W * .40; a = W * .10; b_ = (W - q - a - 7 * mm) / n
    data = [["Surface and material", "", "m²", *map(str, R.bands)]]; ex = []
    for x in d["surfaces"]:
        i = len(data); g = lambda k: [f"{x[k][d['all_bands'].index(b)]:.2f}" for b in R.bands]
        data += [[P(T(x["name"]), CELL), "α", f"{x['area']:.1f}", *g("alpha")], ["", "s", "", *g("scattering")]]
        ex += [("SPAN", (0, i), (0, i + 1)), ("SPAN", (2, i), (2, i + 1)), ("LINEBELOW", (0, i), (-1, i), 0, colors.white), ("TEXTCOLOR", (1, i + 1), (-1, i + 1), MUTED), ("NOSPLIT", (0, i), (-1, i + 1))]
    s += [PageBreak(), P("Materials", H1), P("Absorption coefficient α (random incidence) and scattering coefficient s used in the calculation, by octave (Hz)."),
          _table(data, [q, 7 * mm, a] + [b_] * n, 1, ex), Spacer(1, 5 * mm),
          KeepTogether([P("Where the absorption is", H2), _png(_absorption(d, R), W), P("Area times α of every surface. Air absorption is not included.", SMALL)])]
    # results
    s += [PageBreak(), P("Results by octave", H1), P("Average of all positions. " + ("Octaves marked * were calculated with the diffusion method." if "diffusion" in R.how.values() else ""))]
    star = lambda b: f"{b}{'*' if R.how[b] == 'diffusion' else ''} Hz"; ks = [k for k in ABOUT if any(R.values(k, b) for b in R.bands)]
    s.append(_table([["Parameter", *map(star, R.bands)]] + [[ABOUT[k][0] + (f" ({ABOUT[k][1]})" if ABOUT[k][1] else ""), *[fmt(R.mean(k, b), k) for b in R.bands]] for k in ks], [W * .16] + [W * .84 / n] * n))
    s += [Spacer(1, 4 * mm), _png(_by_octave(R, ("T30", "T20"), "Reverberation time T30 and T20 (s)", info.get("target") or None, zero=True), W)]
    ch = [f for k, t_ in (("EDT", "Early decay time EDT (s)"), ("C80", "Clarity C80 (dB)"), ("D50", "Definition D50 (%)"), ("C50", "Clarity C50 (dB)"), ("Ts", "Centre time Ts (ms)"), ("G", "Strength G (dB)"), ("SPL", "Sound pressure level SPL (dB)"), ("LF", "Lateral energy fraction LF"), ("LG", "Late lateral level LG (dB)")) for f in [_small(R, k, t_)] if f]
    im = [_png(f, W / 2 - 3 * mm) for f in ch]; im += [""] * (len(im) % 2)
    g = Table([im[i:i + 2] for i in range(0, len(im), 2)], [W / 2] * 2); g.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    s += [Spacer(1, 3 * mm), g, P("T30 and T20: average of all positions; the shaded area is the range between positions. Other charts, dot: average of all positions. Bar: range between positions." + (" Open dot: diffusion method." if "diffusion" in R.how.values() else ""), SMALL)]
    # positions
    s += [PageBreak(), P("Results by position", H1)]; cols = [k for k in ABOUT if k in ks]
    for so in d["sources"]:
        for re_ in d["receivers"]:
            rr = [r for r in R.rows if r["source"] == so and r["receiver"] == re_]
            dist = np.linalg.norm(np.subtract(d["sources"][so], d["receivers"][re_]))
            s.append(KeepTogether([P(f"Source {T(so)}, receiver {T(re_)} <font name='R' size='8' color='{MUTED}'>distance {dist:.1f} m</font>", H2),
                                   _table([["Hz", *[ABOUT[k][0] for k in cols], "C (%)"]] + [[f"{r['band']}{'*' if r['how'] == 'diffusion' else ''}", *[fmt(r.get(k), k) for k in cols], "–" if r.get("curvature") is None else signed(r["curvature"], 0)] for r in rr],
                                          [W * .1] + [W * .9 / (len(cols) + 1)] * (len(cols) + 1))]))
    s.append(Spacer(1, 2.5 * mm)); s.append(P("T20, T30, EDT in s; C50, C80, G, SPL, LG in dB; D50 in %; Ts in ms. C is the curvature of the decay, 100 (T30/T20 \u2212 1)." + (" * diffusion method." if "diffusion" in R.how.values() else ""), SMALL))
    if info.get("curves", True):
        for so in d["sources"]:
            for re_ in d["receivers"]:
                s += [PageBreak(), P(f"Decay: source {T(so)}, receiver {T(re_)}", H1), _png(_decays(d, so, re_, R.bands), W)]
    if d.get("maps"):
        s += _map_pages(d["maps"], R, info.get("mapsel"))
    # method
    wave = [b for b in R.bands if R.how[b] == "wave"]; dif = [b for b in R.bands if R.how[b] == "diffusion"]
    s += [PageBreak(), P("Method and assumptions", H1)]
    if wave:
        s += [P("Wave-based calculation", H2), P(f"{', '.join(map(str, wave))} Hz were calculated by solving the wave equation in the time domain with finite differences (FDTD), separately for each octave. "
              "The impulse response at every receiver includes diffraction, interference and room modes. No rays are used."),
              P("Surfaces react locally, with a real admittance derived from the random-incidence absorption coefficient. The phase of the reflection is therefore not represented, which matters most for resonant absorbers at low frequencies. "
                "Coefficients above 0.95 are limited to 0.95. Scattering is produced by surface patches of different depth, set to give the coefficient s at normal incidence. Slanted surfaces are approximated in steps, with corrected area and volume.")]
    if dif:
        s += [P("Diffusion equation", H2), P(f"{', '.join(map(str, dif))} Hz were calculated with the diffusion equation for sound energy, with direct sound added analytically.")]
    s += [P("Parameters", H2), P("The parameters follow the definitions of ISO 3382-1. T20 and T30 are evaluated from \u22125 to \u221225 and \u221235 dB, EDT from 0 to \u221210 dB. The strength G refers to the free field at 10 m, and SPL = Lw + G \u2212 31 dB. "
            "LF and LG use a figure-of-eight pattern, horizontal and perpendicular to the source-receiver line. Air absorption follows ISO 9613-1. The octave filter is a zero-phase pulse and not a certified IEC 61260 filter."),
          P("Scope", H2), P("These are calculated values, not measurements. Their accuracy depends mainly on the absorption and scattering data entered for the materials.")]
    s = [x for x in s if x is not None]
    _Doc(path, info, img).build(s)
