# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""Acoustic material library, and calculation of α from physical parameters.

The same file serves the IngeTrazo plugin and CymaRoom. Needs only numpy.

Models (random-incidence α, averaged over each octave, angles 0-90 degrees):
  porous      porous layer (Miki) with an air gap
  resonator   Helmholtz resonator with a round neck, closed cavity per opening
  membrane    resonating panel: mass, air gap, optional porous layer
  perforated  perforated panel (Maa), fabric, porous layer, air gap
  slotted     slotted panel, fabric, porous layer, air gap
  table       tabulated α values
Lengths in mm, σ in Pa·s/m2, fabric resistance in Pa·s/m, mass in kg/m2."""
import colorsys
import copy
import json
import os
import shutil
import sys

import numpy as np

BANDS = [63, 125, 250, 500, 1000, 2000, 4000]
C0, RHO, ETA = 343.2, 1.204, 1.81e-5
Z0 = RHO * C0

POSITIONS = ["Ceiling", "Floor", "Wall 1", "Wall 2", "Wall 3", "Wall 4", "Window", "Door",
             "Stage", "Audience", "Suspended panel", "Opening", "Map 1", "Map 2", "Map 3"]
CATEGORIES = {"porous": "Porous absorbers", "resonator": "Resonators", "perforated": "Perforated panels",
              "slotted": "Slotted panels", "finish": "Common surfaces", "opening": "Windows, doors, openings",
              "seats": "Seating and fabrics", "map": "Map surface (not a wall)"}
_POR = [("tp", "Porous layer thickness", "mm", 0, 1000), ("sigma", "Porous layer flow resistivity σ", "Pa·s/m²", 500, 200000)]
_GAP = [("gap", "Air gap behind", "mm", 0, 3000)]
_FAB = [("fabric", "Flow resistance of fabric behind panel", "Pa·s/m", 0, 5000)]
PARAMS = {
    "porous": [("tp", "Thickness", "mm", 1, 1000), ("sigma", "Flow resistivity σ", "Pa·s/m²", 500, 200000)] + _GAP,
    "resonator": [("d", "Neck diameter", "mm", 1, 500), ("t", "Neck length", "mm", 1, 500),
                  ("area", "Area per opening", "cm²", 1, 20000)] + _FAB + _POR + _GAP,
    "membrane": [("mass", "Panel mass", "kg/m²", .2, 60), ("loss", "Loss factor", "-", 0, 1)] + _POR + _GAP,
    "perforated": [("t", "Panel thickness", "mm", .2, 100), ("d", "Hole diameter", "mm", .1, 100),
                   ("b", "Hole spacing (centres)", "mm", .5, 500)] + _FAB + _POR + _GAP,
    "slotted": [("t", "Panel thickness", "mm", .5, 200), ("w", "Slot width", "mm", .1, 200),
                ("b", "Slot spacing (centres)", "mm", .5, 1000)] + _FAB + _POR + _GAP,
    "table": [],
}


def _bessel_ratio(z):
    """2 J1(z) / (z J0(z)) for complex z, by backward recurrence."""
    r = np.zeros_like(z)
    for n in range(int(np.abs(z).max()) + 40, 0, -1):
        r = 1 / (2 * n / z - r)
    return 2 * r / z


def _layer(Zb, Zc, k, d, kx):
    kz = np.sqrt(k * k - kx * kx + 0j)
    kz = np.where(kz.imag > 0, -kz, kz)
    Z = Zc * k / kz; T = np.tan(kz * d)
    return Z * 1 / (1j * T) if Zb is None else Z * (Zb + 1j * Z * T) / (Z + 1j * Zb * T)


def open_ratio(model, p):
    if model == "perforated":
        return np.pi * p["d"] ** 2 / 4 / p["b"] ** 2
    if model == "resonator":
        return np.pi * (p["d"] / 10) ** 2 / 4 / p["area"]
    if model == "slotted":
        return p["w"] / p["b"]
    return None


def surface_impedance(model, p, f, th):
    """Zs [frequency, angle]."""
    f = np.asarray(f, float)[:, None]; w = 2 * np.pi * f; k0 = w / C0; kx = k0 * np.sin(th)[None, :]
    if model == "resonator":
        kx = kx * 0                                    # partitioned cavity
    Z = None; g = p.get("gap", 0) / 1000; tp = p.get("tp", 0) / 1000
    if g > 0:
        Z = _layer(None, Z0, k0 + 0j, g, kx)
    if tp > 0:
        X = f / p["sigma"]
        Zc = Z0 * (1 + .070 * X ** -.632 - .107j * X ** -.632)
        k = k0 * (1 + .109 * X ** -.618 - .160j * X ** -.618)
        Z = _layer(Z, Zc, k, tp, kx)
    if model == "porous":
        return Z
    if Z is None:
        Z = 1e9 + 0 * kx * 1j
    if model == "membrane":
        f0 = resonance(model, p) or 100.0
        return Z + 1j * w * p["mass"] + p["loss"] * 2 * np.pi * f0 * p["mass"]
    eps = open_ratio(model, p); t = p["t"] / 1000; Rs = np.sqrt(2 * ETA * RHO * w) / 2
    if model == "slotted":
        a = p["w"] / 1000; s = a / 2 * np.sqrt(1j * w * RHO / ETA)
        inner = 1j * w * RHO * t / (1 - np.tanh(s) / s)
        end = -2 * a / np.pi * np.log(np.sin(np.pi * eps / 2))
    else:
        a = p["d"] / 1000; x = a / 2 * np.sqrt(w * RHO / ETA) * np.sqrt(-1j)
        inner = 1j * w * RHO * t / (1 - _bessel_ratio(x))
        end = .85 * a * (1 - 1.47 * np.sqrt(eps) + .47 * np.sqrt(eps ** 3))
    return Z + (inner + 2 * Rs + 1j * w * RHO * end) / eps + p.get("fabric", 0)


def spectrum(model, p, f):
    """Random-incidence α at frequencies f."""
    x, wt = np.polynomial.legendre.leggauss(24); th = (x + 1) * np.pi / 4; wt = wt * np.pi / 4
    Z = surface_impedance(model, p, f, th); c = np.cos(th)
    return ((1 - abs((Z * c - Z0) / (Z * c + Z0)) ** 2) * np.sin(2 * th) * wt).sum(1)


def alpha_bands(model, p):
    F = np.array(BANDS)[:, None] * 2 ** (np.linspace(-.5, .5, 13)[None, :] * 12 / 13)
    return [round(float(a), 3) for a in np.clip(spectrum(model, p, F.ravel()).reshape(F.shape).mean(1), 0, 1)]


def resonance(model, p):
    """Approximate resonance frequency (Hz), or None."""
    D = (p.get("gap", 0) + p.get("tp", 0)) / 1000
    if D <= 0 or model in ("porous", "table"):
        return None
    if model == "membrane":
        return C0 / 2 / np.pi * np.sqrt(RHO / p["mass"] / D)
    eps = open_ratio(model, p)
    if model == "slotted":
        end = -2 * p["w"] / 1000 / np.pi * np.log(np.sin(np.pi * eps / 2))
    else:
        end = .85 * p["d"] / 1000 * (1 - 1.47 * np.sqrt(eps) + .47 * np.sqrt(eps ** 3))
    return float(C0 / 2 / np.pi * np.sqrt(eps / (p["t"] / 1000 + end) / D))


def check(m):
    """Error message for a material definition, or an empty string."""
    model, p = m.get("model", "table"), m.get("params", {})
    if model not in PARAMS:
        return "Unknown material model"
    for key, label, unit, lo, hi in PARAMS[model]:
        if not isinstance(p.get(key), (int, float)) or not lo <= p[key] <= hi:
            return f"{label}: enter a value from {lo} to {hi} {unit}"
    if model != "table":
        eps = open_ratio(model, p)
        if eps is not None and eps > .75:
            return "The open area exceeds 75%"
        if model == "porous" and p["tp"] <= 0:
            return "The thickness must be greater than 0"
        if model != "porous" and p["tp"] + p["gap"] <= 0:
            return "An air gap or a porous layer is needed behind the panel"
    for q, lab in (("scattering", "s"), ("alpha", "α")):
        if q in m and (len(m[q]) != 7 or not all(isinstance(x, (int, float)) and 0 <= x <= 1 for x in m[q])):
            return f"{lab} needs 7 values, from 0 to 1"
    return ""


def resolve(m):
    """Copy with α calculated, unless it is tabulated or the user set α by hand."""
    m = copy.deepcopy(m)
    if m.get("model", "table") != "table" and not m.get("manual"):
        m["alpha"] = alpha_bands(m["model"], m["params"])
    return m


_FLAT = [.05, .05, .05, .05, .05, .05, .05]; _ROUGH = [.05, .05, .10, .10, .15, .20, .25]
_SLOT = [.05, .05, .05, .10, .15, .25, .30]; _SEAT = [.10, .20, .30, .50, .60, .70, .70]


def _m(i, cat, name, model="table", s=_FLAT, alpha=None, **p):
    d = {"id": i, "cat": cat, "name": name, "model": model, "params": p, "scattering": list(s)}
    if alpha:
        d["alpha"] = [alpha[0]] + list(alpha)          # 63 Hz: same as 125 Hz, tables do not give it
    return d


def _t(i, cat, name, *alpha, s=_FLAT):
    return _m(i, cat, name, s=s, alpha=alpha)


BUILTIN = [
    _m("p1", "porous", "Mineral wool 50 mm on wall", "porous", tp=50, sigma=15000, gap=0),
    _m("p2", "porous", "Mineral wool 50 mm with 100 mm air gap", "porous", tp=50, sigma=15000, gap=100),
    _m("p3", "porous", "Mineral wool 100 mm on wall", "porous", tp=100, sigma=10000, gap=0),
    _m("p4", "porous", "Glass wool 40 mm on wall", "porous", tp=40, sigma=20000, gap=0),
    _m("p5", "porous", "Mineral fibre tile 20 mm, suspended 200 mm", "porous", tp=20, sigma=40000, gap=200),
    _m("p6", "porous", "Melamine foam 50 mm", "porous", tp=50, sigma=10000, gap=0),
    _m("p7", "porous", "Polyester panel 25 mm with 50 mm air gap", "porous", tp=25, sigma=10000, gap=50),
    _m("r1", "resonator", "Helmholtz, neck 40 mm, cavity 200 mm", "resonator", d=40, t=40, area=400, fabric=0, tp=30, sigma=8000, gap=170),
    _m("r2", "resonator", "Helmholtz, neck 30 mm, cavity 100 mm", "resonator", d=30, t=20, area=225, fabric=0, tp=20, sigma=8000, gap=80),
    _m("r3", "resonator", "Plywood membrane 6 mm, cavity 100 mm", "membrane", mass=3.6, loss=.1, tp=50, sigma=10000, gap=50),
    _m("r4", "resonator", "Plasterboard membrane 12.5 mm, cavity 100 mm", "membrane", mass=9.5, loss=.1, tp=50, sigma=10000, gap=50),
    _m("d1", "perforated", "Perforated plasterboard 8/18, suspended 200 mm", "perforated", t=12.5, d=8, b=18, fabric=300, tp=0, sigma=10000, gap=200),
    _m("d2", "perforated", "Perforated plasterboard 8/18 with 50 mm mineral wool", "perforated", t=12.5, d=8, b=18, fabric=300, tp=50, sigma=10000, gap=150),
    _m("d3", "perforated", "Perforated MDF 16 mm, 8/32, with 50 mm mineral wool", "perforated", t=16, d=8, b=32, fabric=200, tp=50, sigma=10000, gap=0),
    _m("d4", "perforated", "Perforated metal 0.7 mm, 2.5/5.5, suspended 200 mm", "perforated", t=.7, d=2.5, b=5.5, fabric=400, tp=0, sigma=10000, gap=200),
    _m("d5", "perforated", "Microperforated 0.5/5, cavity 100 mm", "perforated", t=1, d=.5, b=5, fabric=0, tp=0, sigma=10000, gap=100),
    _m("s1", "slotted", "Slotted wood 3/16, 50 mm mineral wool", "slotted", _SLOT, t=16, w=3, b=16, fabric=200, tp=50, sigma=10000, gap=0),
    _m("s2", "slotted", "Slotted wood 3/32, cavity 100 mm", "slotted", _SLOT, t=16, w=3, b=32, fabric=200, tp=50, sigma=10000, gap=50),
    _m("s3", "slotted", "Slats 80 mm with 20 mm gaps, 50 mm mineral wool", "slotted", _SLOT, t=20, w=20, b=100, fabric=0, tp=50, sigma=10000, gap=50),
    _t("f1", "finish", "Smooth concrete", .01, .01, .02, .02, .02, .03),
    _t("f2", "finish", "Plaster on masonry", .01, .02, .02, .03, .04, .05),
    _t("f3", "finish", "Plasterboard on studs", .29, .10, .05, .04, .07, .09),
    _t("f4", "finish", "Exposed brickwork", .03, .03, .03, .04, .05, .07, s=_ROUGH),
    _t("f5", "finish", "Marble or tile", .01, .01, .01, .01, .02, .02),
    _t("f6", "finish", "Wood floor, glued", .04, .04, .07, .06, .06, .07),
    _t("f7", "finish", "Wood floor on battens", .15, .11, .10, .07, .06, .07),
    _t("f8", "finish", "Carpet on concrete", .02, .06, .14, .37, .60, .65),
    _t("f9", "finish", "Linoleum or PVC", .02, .03, .03, .03, .03, .02),
    _t("o1", "opening", "Ordinary window glass", .35, .25, .18, .12, .07, .04),
    _t("o2", "opening", "Heavy glass, large pane", .18, .06, .04, .03, .02, .02),
    _t("o3", "opening", "Wooden door", .14, .10, .06, .08, .10, .10),
    _t("o4", "opening", "Free opening", 1, 1, 1, 1, 1, 1),
    _t("a1", "seats", "Upholstered seats, unoccupied", .19, .37, .56, .67, .61, .59, s=_SEAT),
    _t("a2", "seats", "Upholstered seats, occupied", .39, .57, .80, .94, .92, .87, s=_SEAT),
    _t("a3", "seats", "Velour curtain, draped", .07, .31, .49, .75, .70, .60, s=_ROUGH),
]

# Marks faces on which CymaRoom draws maps of the results. They are not part of the room: sound passes through them.
MAP = dict(_t("map", "map", "Map surface", 0, 0, 0, 0, 0, 0, s=[0] * 7), map=True)


def color(m):
    """Display colour of a material: its own, the same wherever it is used. Magenta is kept for empty faces."""
    if m.get("map"):
        return (.20, .85, .75)
    ids = [x["id"] for x in BUILTIN]; i = m.get("id", "")
    k = ids.index(i) if i in ids else len(ids) + sum((j + 1) * ord(c) for j, c in enumerate(str(i) + m.get("name", "")))
    k %= 36; h = (k * 5 % 12) / 12 * .86                   # 12 hues from red to violet, in 3 tones
    sat, val = ((.72, .95), (.32, .96), (.80, .55))[k // 12]
    if k // 12 == 1 and .45 < h < .75:                     # pale blue looks like IngeTrazo's unpainted back
        sat, val = .95, .78
    return tuple(round(c, 3) for c in colorsys.hsv_to_rgb(h, sat, val))


def user_library_path():
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~\\AppData\\Roaming")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    new, old = os.path.join(base, "cymaroom"), os.path.join(base, "kyma")
    if os.path.isdir(old) and not os.path.exists(new):     # own materials, logo and author from before 0.12
        try:
            shutil.copytree(old, new)
        except OSError:
            pass
    return os.path.join(new, "library.json")


def user_library():
    try:
        with open(user_library_path(), encoding="utf-8") as f:
            return [m for m in json.load(f) if m.get("cat") in CATEGORIES and not check(m)]
    except (OSError, ValueError, AttributeError, TypeError):
        return []


def save_user_library(items):
    path = user_library_path(); os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def library():
    return copy.deepcopy(BUILTIN + [MAP]) + user_library()
