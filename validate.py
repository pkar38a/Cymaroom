# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""Checks the solver against analytical solutions (a few seconds)."""
import sys
import numpy as np
from cymaroom.solver import BoxGrid, beta_from_alpha, octave_pulse
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
c = 343.; Z = [0] * 6
print("1. Natural frequencies of a rigid 7x5x3 m room")
g = BoxGrid((7, 5, 3), 63, Z, Z, c); s, ce = octave_pulse(63, g.fs)
o = g.run(s, (.3, .4, .3), [(6.8, 4.7, 2.8)], 10, None)[0, 0][len(s):]
F = abs(np.fft.rfft(o * np.hanning(len(o)), 8 * len(o))); f = np.fft.rfftfreq(8 * len(o), g.dt)
for m in [(1, 1, 0), (2, 0, 0), (0, 0, 1), (1, 1, 1), (3, 0, 0), (2, 2, 0), (0, 2, 1)]:
    fr = c / 2 * np.sqrt(sum((a / b) ** 2 for a, b in zip(m, (7, 5, 3)))); w = abs(f - fr) < .6
    q = f[w][F[w].argmax()]; print(f"   {m}: exact {fr:6.2f}  FDTD {q:6.2f} Hz  ({100 * (q / fr - 1):+.2f} %)")
print("2. Direct sound in free field, at 2.5 m")
g = BoxGrid((12, 12, 12), 250, Z, Z, c); s, ce = octave_pulse(250, g.fs); r = 2.5
o = g.run(s, (6.02, 6.1, 5.93), [(6.02 + r, 6.1, 5.93)], (2 * ce + r / c * g.fs) / g.fs, None)[0, 0]
t = (np.arange(len(o)) - ce) / g.fs - r / c; lim = .5 * (12 - 2 * r) / c
ref = (s[(np.arange(len(s)) - ce) / g.fs < lim] ** 2).sum() / (4 * np.pi * r) ** 2
print(f"   deviation {10 * np.log10((o[t < lim] ** 2).sum() / ref):+.3f} dB")
print("3. Scattering of a flat surface, normal incidence, 500 Hz (target -> measured)")
lam = c / 500; pul = lambda x: np.exp(-((x - 6) / .8) ** 2) * np.cos(2 * np.pi / lam * (x - 6))
for st in (.1, .3, .5, .7, .9):
    g = BoxGrid((10, 8 * lam, 8 * lam), 500, Z, [0, st, 0, 0, 0, 0], c)
    x = (np.arange(g.n[0]) + .5) * g.h[0]
    g.run([], None, [(3, 1, 1)], 8 / c, None, init=[pul(x)[:, None, None], pul(x + c * g.dt)[:, None, None]])
    m = g.field[1:-1, 1:-1, 1:-1].mean((1, 2)); print(f"   {st:.1f} -> {1 - (m ** 2).sum() / (pul(x) ** 2).sum():.2f}")
