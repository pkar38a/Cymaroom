# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""ISO 3382-1 parameters from the responses of one octave."""
import numpy as np


def air_m(f, temp=20., rh=50., pa=101.325):
    """Air absorption to ISO 9613-1, energy, 1/m."""
    T = temp + 273.15; T0 = 293.15; pr = pa / 101.325
    h = rh * 10 ** (-6.8346 * (273.16 / T) ** 1.261 + 4.6151) / pr
    fo = pr * (24 + 4.04e4 * h * (0.02 + h) / (0.391 + h))
    fn = pr * (T / T0) ** -0.5 * (9 + 280 * h * np.exp(-4.170 * ((T / T0) ** (-1 / 3) - 1)))
    a = 8.686 * f * f * (1.84e-11 / pr * (T / T0) ** 0.5 + (T / T0) ** -2.5 * (
        0.01275 * np.exp(-2239.1 / T) / (fo + f * f / fo) + 0.1068 * np.exp(-3352 / T) / (fn + f * f / fn)))
    return a / 4.343


def _fit(L, t, hi, lo):
    m = (L <= hi) & (L >= lo)
    if L.min() > lo - 5 or m.sum() < 8:
        return np.nan, np.nan
    b, a = np.polyfit(t[m], L[m], 1)
    r2 = np.corrcoef(t[m], L[m])[0, 1] ** 2
    return -60 / b, 1000 * (1 - r2)


def analyse(resp, sig, centre, fs, src, rec, c, m_air, lw=None):
    r = float(np.linalg.norm(np.subtract(rec, src)))
    n0 = centre + r / c * fs
    t = (np.arange(resp.shape[1]) - n0) / fs
    att = np.exp(-m_air * c * np.maximum(t + r / c, 0) / 2)
    p = resp[0] * att; e = p ** 2; E = e.sum()
    sch = np.cumsum(e[::-1])[::-1]
    L = 10 * np.log10(np.maximum(sch / E, 1e-30))
    q = t >= 0
    lim = lambda ms: e[t < ms / 1000].sum()
    edt, _ = _fit(L[q] - L[q][0], t[q], 0, -10)
    t20, _ = _fit(L[q], t[q], -5, -25)
    t30, nl = _fit(L[q], t[q], -5, -35)
    ref = (np.asarray(sig) ** 2).sum() / (40 * np.pi) ** 2
    d = np.array([src[0] - rec[0], src[1] - rec[1]]); nd = np.linalg.norm(d)
    d = d / nd if nd > 1e-6 else np.array([1., 0.])
    g = -d[1] * resp[1] + d[0] * resp[2]          # pressure gradient on the lateral axis
    n = 2 * g.size; f = np.fft.rfftfreq(n, 1 / fs); G = np.fft.rfft(g, n)
    lo = f < 5; f[lo] = 1; G[lo] = 0
    pl = -c * np.fft.irfft(G / (2j * np.pi * f), n)[:g.size] * att   # rho*c*v, figure-of-eight
    el = pl ** 2
    out = {"EDT": edt, "T20": t20, "T30": t30,
           "C50": 10 * np.log10(lim(50) / (E - lim(50))), "C80": 10 * np.log10(lim(80) / (E - lim(80))),
           "D50": 100 * lim(50) / E, "Ts": 1000 * (e * t).sum() / E, "G": 10 * np.log10(E / ref),
           "LF": el[(t >= .005) & (t < .08)].sum() / lim(80),
           "LG": 10 * np.log10(el[t >= .08].sum() / ref),
           "curvature": 100 * (t30 / t20 - 1), "nonlin": nl}
    if lw is not None:
        out["SPL"] = lw + out["G"] - 31
    return out, t, 10 * np.log10(np.maximum(e / ref * fs / 1000, 1e-12)), L
