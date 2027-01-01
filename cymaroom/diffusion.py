# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""Diffusion equation for sound energy (high octaves in large rooms).

dw/dt = D*lap(w) - c*m*w,  D = c*(4V/S)/3,  Jing-Xiang boundary: A = α/(2(2-α)).
Assumes diffuse reflections, so it does NOT use the scattering coefficient s. Direct sound
is added analytically. LF and LG are not defined."""
import numpy as np
from numba import njit
from .params import _fit


@njit(cache=True)
def _march(w, a, loss, k, nt, dec, ridx, rw, out):
    nx, ny, nz = w.shape
    q = np.empty_like(w)
    for n in range(nt):
        if n % dec == 0:
            for r in range(ridx.shape[0]):
                s = 0.0
                for i in range(2):
                    for j in range(2):
                        for l in range(2):
                            s += (rw[r, 0, i] * rw[r, 1, j] * rw[r, 2, l]
                                  * w[ridx[r, 0, i], ridx[r, 1, j], ridx[r, 2, l]])
                out[r, n // dec] = s
        for i in range(nx):
            for j in range(ny):
                for l in range(nz):
                    c = w[i, j, l]; s = -k * c
                    s += a[0] * (w[i - 1, j, l] - c) if i > 0 else -loss[0] * c
                    s += a[0] * (w[i + 1, j, l] - c) if i < nx - 1 else -loss[1] * c
                    s += a[1] * (w[i, j - 1, l] - c) if j > 0 else -loss[2] * c
                    s += a[1] * (w[i, j + 1, l] - c) if j < ny - 1 else -loss[3] * c
                    s += a[2] * (w[i, j, l - 1] - c) if l > 0 else -loss[4] * c
                    s += a[2] * (w[i, j, l + 1] - c) if l < nz - 1 else -loss[5] * c
                    q[i, j, l] = c + s
        w, q = q, w


@njit(cache=True)
def _march_cells(w, nb, bits, a, loss, k, nt, dec, ridx, rw, out):
    q = np.empty_like(w)
    for n in range(nt):
        if n % dec == 0:
            for r in range(ridx.shape[0]):
                s = 0.0
                for i in range(8):
                    s += rw[r, i] * w[ridx[r, i]]
                out[r, n // dec] = s
        for i in range(w.size):
            c = w[i]; s = -(k + loss[i]) * c
            for f in range(6):
                if not (bits[i] >> f) & 1:
                    s += a * (w[nb[i, f]] - c)
            q[i] = c + s
        w, q = q, w


def diffusion_mesh(model, alpha, src, recs, c, m, tmax, V, S, lw=None, div=28):
    """Same equation on imported geometry. alpha per model material."""
    from .mesh import Voxels
    h = V ** (1 / 3) / div; x = Voxels(model, h, src); D = c * 4 * V / S / 3
    dt = 0.4 * h * h / (6 * D); a = D * dt / h ** 2
    A = np.array([z / (2 * (2 - z)) for z in alpha]) * c
    cells = np.nonzero(x.air)[0]; new = np.full(x.air.size, 0); new[cells] = np.arange(cells.size)
    st = [-x.n[1] * x.n[2], x.n[1] * x.n[2], -x.n[2], x.n[2], -1, 1]; bits = x.bits[cells].astype(np.int64)
    nb = np.array([np.where((bits >> f) & 1, 0, new[np.minimum(np.maximum(cells + st[f], 0), x.air.size - 1)]) for f in range(6)]).T.copy()
    loss = np.bincount(new[x.cell], dt / h * x.w / (1 / np.maximum(A[x.m], 1e-12) + x.pos * h / D), cells.size)

    def pt(p):
        u = (np.asarray(p) - x.org) / h - .5; b = np.floor(u).astype(int)
        I = np.array([[b[0] + i, b[1] + j, b[2] + k] for i in (0, 1) for j in (0, 1) for k in (0, 1)])
        g = (1 - abs(I - u)).prod(1); f = np.ravel_multi_index(I.T, x.n); g = g * (x.air[f] == 1)
        return new[f], g / g.sum()
    w = np.zeros(cells.size); i, g = pt(src); np.add.at(w, i, g / h ** 3)
    R = [pt(p) for p in recs]; dec = max(1, int(2.5e-4 / dt)); nt = int(tmax / dt)
    out = np.zeros((len(recs), (nt - 1) // dec + 1))
    _march_cells(w, nb, bits, a, loss, c * m * dt, nt, dec, np.array([r[0] for r in R]), np.array([r[1] for r in R]), out)
    return _finish(out, dt * dec, src, recs, c, m, lw)


def _linear(x, h, n):
    u = min(max(x / h - .5, 0), n - 1.000001); b = int(u)
    return [b, b + 1], [1 - (u - b), u - b]


def diffusion(dims, alpha, src, recs, c, m, tmax, lw=None, div=24):
    L = np.array(dims, float); V = L.prod(); S = 2 * (L[0] * L[1] + L[0] * L[2] + L[1] * L[2])
    D = c * 4 * V / S / 3
    n = np.maximum(np.ceil(L / (V ** (1 / 3) / div)).astype(int), 6); h = L / n
    dt = 0.4 / (D * 2 * (1 / h ** 2).sum()); a = D * dt / h ** 2
    A = np.array([x / (2 * (2 - x)) for x in alpha]) * c
    # flux to the wall: half a cell of diffusion in series with the boundary
    ax = np.array([0, 0, 1, 1, 2, 2])
    loss = dt / h[ax] / (1 / np.maximum(A, 1e-12) + h[ax] / 2 / D)
    pts = [[_linear(p[q], h[q], n[q]) for q in range(3)] for p in recs]
    ridx = np.array([[z[0] for z in p] for p in pts]); rw = np.array([[z[1] for z in p] for p in pts])
    w = np.zeros(tuple(n)); s = [_linear(src[q], h[q], n[q]) for q in range(3)]
    for i in range(2):
        for j in range(2):
            for l in range(2):
                w[s[0][0][i], s[1][0][j], s[2][0][l]] += s[0][1][i] * s[1][1][j] * s[2][1][l] / h.prod()
    dec = max(1, int(2.5e-4 / dt)); nt = int(tmax / dt)
    out = np.zeros((len(recs), (nt - 1) // dec + 1))
    _march(w, a, loss, c * m * dt, nt, dec, ridx, rw, out)
    return _finish(out, dt * dec, src, recs, c, m, lw)


def _finish(out, step, src, recs, c, m, lw):
    ref = 1 / (400 * np.pi * c); res = []
    for p, o in zip(recs, out):
        r = float(np.linalg.norm(np.subtract(p, src))); t = np.arange(o.size) * step - r / c
        e = o * step; i0 = int(np.argmax(t >= 0))
        e[i0] += e[:i0].sum() + np.exp(-m * r) / (4 * np.pi * r * r * c)   # energy that would arrive before the direct sound
        e = e[i0:]; t = t[i0:]; E = e.sum()
        sch = 10 * np.log10(np.maximum(np.cumsum(e[::-1])[::-1] / E, 1e-30))
        early = lambda ms: e[t < ms / 1000].sum()
        t20, _ = _fit(sch, t, -5, -25); t30, nl = _fit(sch, t, -5, -35)
        d = {"EDT": _fit(sch, t, 0, -10)[0], "T20": t20, "T30": t30,
             "C50": 10 * np.log10(early(50) / (E - early(50))), "C80": 10 * np.log10(early(80) / (E - early(80))),
             "D50": 100 * early(50) / E, "Ts": 1000 * (e * t).sum() / E, "G": 10 * np.log10(E / ref),
             "curvature": 100 * (t30 / t20 - 1), "nonlin": nl}
        if lw is not None:
            d["SPL"] = lw + d["G"] - 31
        res.append((d, t, 10 * np.log10(np.maximum(e / ref / step / 1000, 1e-12)), sch))
    return res
