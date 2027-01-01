# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""FDTD (finite-volume) wave solver for a rectangular room.

Each octave is solved separately, on its own grid, with its own α and s.
Absorption : real, locally reacting admittance beta (from random-incidence α, Paris formula).
Scattering : depth 0 or D, random per surface patch, as extra air volume in the
             boundary cell. It absorbs no energy and keeps the scheme stable.
"""
import numpy as np
from numba import njit, prange
from scipy.optimize import brentq

FACES = ("x0", "x1", "y0", "y1", "floor", "ceiling")
PPW = 10.0          # points per wavelength at the upper edge of the octave
PATCH = 0.5         # side of a scattering patch, in wavelengths


def speed_of_sound(temp):
    return 331.3 * np.sqrt(1 + temp / 273.15)


def alpha_random(beta):
    xi = 1.0 / beta
    return 8 / xi * (1 + 1 / (1 + xi) - 2 / xi * np.log(1 + xi))


def beta_from_alpha(alpha):
    """Real admittance for a random-incidence coefficient. Maximum α = 0.951."""
    if alpha <= 0:
        return 0.0
    return brentq(lambda b: alpha_random(b) - min(alpha, 0.95), 1e-7, 0.638)


def depth_from_scatter(s, k):
    """Depth D (m) of half of the patches (the other half have 0).

    Mean reflection R = 1/(1+jkD), so scattering s = 1-|R|^2 = (kD)^2/(1+(kD)^2)."""
    s = min(max(s, 0.0), 0.95)
    return float(np.sqrt(s / (1 - s))) / k


@njit(parallel=True, fastmath=True, cache=True)
def _bulk(p, q, lx, ly, lz, kr):
    nx, ny, nz = p.shape
    c0 = np.float32(2 - 2 * (lx + ly + lz))
    lx = np.float32(lx); ly = np.float32(ly); lz = np.float32(lz)
    for i in prange(1, nx - 1):
        for j in range(1, ny - 1):
            a = p[i, j]; x0 = p[i - 1, j]; x1 = p[i + 1, j]
            y0 = p[i, j - 1]; y1 = p[i, j + 1]; o = q[i, j]
            for k in range(kr[i, j, 0], kr[i, j, 1]):
                o[k] = (c0 * a[k] - o[k] + lx * (x0[k] + x1[k])
                        + ly * (y0[k] + y1[k]) + lz * (a[k - 1] + a[k + 1]))


@njit(parallel=True, cache=True)
def _boundary(p, q, idx, nb, v, l, old, lam, wt):
    P = p.ravel(); Q = q.ravel()
    sx = p.shape[1] * p.shape[2]; sy = p.shape[2]
    st = (-sx, sx, -sy, sy, -1, 1)
    for m in prange(idx.size):
        i = idx[m]; c = P[i]; acc = 0.0
        for f in range(6):
            if not (nb[m] >> f) & 1:
                acc += wt[m, f] * lam[f] * (P[i + st[f]] - c)
        Q[i] = (2 * v[m] * c - (v[m] - l[m]) * old[m] + acc) / (v[m] + l[m])


@njit(parallel=True, cache=True)
def _save(q, idx, old):
    Q = q.ravel()
    for m in prange(idx.size):
        old[m] = Q[idx[m]]


@njit(parallel=True, cache=True)
def _tap(p, n, idx, nbr, n0, lat, num, E, sums, vel):
    """Adds the energy of this moment in every cube of the map surfaces (see maps.Tap)."""
    P = p.ravel(); air = np.exp(-num[3] * max(n - num[2], 0.0)); last = E.shape[1] - 1
    for m in prange(idx.size):
        a = float(P[idx[m]]); e = a * a * air; t = n - n0[m]
        b = 0 if t < 0 else min(1 + int(t / num[0]), last)
        E[m, b] += e; sums[m, 0] += e * t
        w = vel[m] * num[1]
        for x in range(2):                               # pressure gradient, 4th order
            i = 4 * x
            w += lat[m, x] * (8 * (P[nbr[m, i + 1]] - P[nbr[m, i]]) - (P[nbr[m, i + 3]] - P[nbr[m, i + 2]])) / 6
        vel[m] = w; e = w * w * air
        if t >= num[5]:
            sums[m, 2] += e
        elif t >= num[4]:
            sums[m, 1] += e


@njit(cache=True)
def _steps(p, q, idx, nb, v, l, old, lam, sig, sidx, sw, ridx, rw, out, n0, n1, kr, wt, tap):
    for n in range(n0, n1):
        _save(q, idx, old)
        _bulk(p, q, lam[0], lam[2], lam[4], kr)
        _boundary(p, q, idx, nb, v, l, old, lam, wt)
        if n < sig.size:
            Q = q.ravel()
            for m in range(sidx.size):
                Q[sidx[m]] += sw[m] * sig[n]
        p, q = q, p
        P = p.ravel()
        for r in range(ridx.shape[0]):
            for c in range(rw.shape[1]):
                a = 0.0
                for m in range(ridx.shape[1]):
                    a += rw[r, c, m] * P[ridx[r, m]]
                out[r, c, n] = a
        if tap[0].size:
            _tap(p, n, *tap)
    return p, q


def _lagrange(x, h, n):
    """Cubic interpolation (4 points) and its derivative, cell centres, mirrored at the walls."""
    u = x / h - 0.5
    b = int(np.floor(u)); t = u - b
    nodes = np.array([-1, 0, 1, 2.])
    w = np.empty(4); d = np.empty(4)
    for a in range(4):
        o = np.delete(nodes, a); den = np.prod(nodes[a] - o)
        w[a] = np.prod(t - o) / den
        d[a] = ((t - o[0]) * (t - o[1]) + (t - o[0]) * (t - o[2]) + (t - o[1]) * (t - o[2])) / den / h
    i = b + nodes.astype(int)
    i = np.where(i < 0, -1 - i, i); i = np.where(i >= n, 2 * n - 1 - i, i)
    return i + 1, w, d


class BoxGrid:
    def __init__(self, dims, fc, alpha, scatter, c, seed=1, ppw=PPW, h=None):
        self.c = c; self.fc = fc
        k = 2 * np.pi * fc / c
        D = np.array([depth_from_scatter(s, k) for s in scatter])
        # the equivalent depth (from the phase of the mean reflection) is taken off the dimension
        off = np.arctan(k * D) / (2 * k)
        self.offset = off[::2]
        L = np.array(dims, float) - off[::2] - off[1::2]
        if (L < 0.5 * np.array(dims)).any():
            raise ValueError("Dimension too small for the requested scattering")
        self.L = L
        if h is None:
            h = min(c / (fc * 2 ** 0.5) / ppw, np.prod(L) ** (1 / 3) / 25)
        self.n = np.maximum(np.ceil(L / h - 1e-9).astype(int), 4)
        self.h = L / self.n
        self.dt = 0.995 / (c * np.sqrt((1 / self.h ** 2).sum()))
        self.fs = 1 / self.dt
        self.shape = tuple(self.n + 2)
        self.lam = np.repeat((c * self.dt / self.h) ** 2, 2)
        self.krange = np.zeros((self.shape[0], self.shape[1], 2), np.int64)
        self.krange[1:-1, 1:-1] = (1, self.shape[2] - 1)
        self._walls([beta_from_alpha(a) for a in alpha], D, seed)

    @property
    def cells(self):
        return int(np.prod(self.n))

    def _walls(self, beta, D, seed):
        rng = np.random.default_rng(seed)
        nx, ny, nz = self.n
        ii, jj, kk = np.meshgrid(*[np.arange(m) for m in self.n], indexing="ij", sparse=True)
        on = [ii == 0, ii == nx - 1, jj == 0, jj == ny - 1, kk == 0, kk == nz - 1]
        shell = np.zeros(tuple(self.n), bool)
        for o in on:
            shell |= o
        ix = np.array(np.nonzero(shell))
        nb = np.zeros(ix.shape[1], np.int64); v = np.ones(nb.size); l = np.zeros(nb.size)
        a = PATCH * self.c / self.fc
        for f in range(6):
            ax = f // 2
            m = ix[ax] == (0 if f % 2 == 0 else self.n[ax] - 1)
            nb[m] |= 1 << f
            l[m] += 0.5 * self.c * self.dt * beta[f] / self.h[ax]
            if D[f] > 0:
                o = [q for q in range(3) if q != ax]
                cnt = [max(1, round(self.L[q] / a)) for q in o]
                lab = [np.minimum((ix[q][m] + 0.5) * cnt[z] // self.n[q], cnt[z] - 1).astype(int)
                       for z, q in enumerate(o)]
                N = cnt[0] * cnt[1]
                depth = D[f] * (rng.permutation(N) % 2)
                v[m] += depth[lab[0] * cnt[1] + lab[1]] / self.h[ax]
        s = self.shape
        self.idx = (ix[0] + 1) * s[1] * s[2] + (ix[1] + 1) * s[2] + ix[2] + 1
        self.nb, self.v, self.l = nb, v, l; self.wt = np.ones((nb.size, 6), np.float32)

    def _point(self, pos):
        q = [_lagrange(pos[a] - self.offset[a], self.h[a], self.n[a]) for a in range(3)]
        s = self.shape
        idx = (q[0][0][:, None, None] * s[1] * s[2] + q[1][0][None, :, None] * s[2]
               + q[2][0][None, None, :]).ravel()
        mix = lambda *z: np.einsum("i,j,k->ijk", *[q[a][z[a]] for a in range(3)]).ravel()
        return idx, np.array([mix(1, 1, 1), mix(2, 1, 1), mix(1, 2, 1)])

    def run(self, sig, src, recs, tmax, decay_db=60.0, init=None, progress=None, tap=None):
        """Returns [receiver, (p, dp/dx, dp/dy), time]. Stops when the energy has dropped by decay_db."""
        p = np.zeros(self.shape, np.float32); q = np.zeros_like(p)
        if init is not None:
            p[1:-1, 1:-1, 1:-1] = init[0]; q[1:-1, 1:-1, 1:-1] = init[1]
        N = int(np.ceil(tmax * self.fs))
        if src is None:
            sidx = np.zeros(0, np.int64); sw = np.zeros(0); sig = np.zeros(0)
        else:
            sidx, w = self._point(src)
            vol = np.array([self.v[self.idx == i][0] if (self.idx == i).any() else 1.0 for i in sidx])
            sw = w[0] * (self.c * self.dt) ** 2 / np.prod(self.h) / vol
        R = [self._point(r) for r in recs]
        ridx = np.array([r[0] for r in R]); rw = np.array([r[1] for r in R])
        out = np.zeros((len(recs), 3, N)); old = np.zeros(self.idx.size)
        z = np.zeros((0, 1)); no = np.zeros(0, np.int64)
        tap = (tap.idx, tap.nbr, tap.n0, tap.lat, tap.num, tap.E, tap.sums, tap.vel) if tap else (
            no, no.reshape(0, 1), np.zeros(0), z, np.zeros(0), z.astype(np.float32), z, np.zeros(0))
        B = max(int(0.1 * self.fs), 64); n = 0; peak = 0
        while n < N:
            m = min(n + B, N)
            p, q = _steps(p, q, self.idx, self.nb, self.v, self.l, old, self.lam, np.asarray(sig, float),
                          sidx, sw, ridx, rw, out, n, m, self.krange, self.wt, tap)
            e = (out[:, 0, n:m] ** 2).mean(1).max(); peak = max(peak, e); n = m
            if progress:
                progress(n / N)
            if n > len(sig) + B and decay_db and e < peak * 10 ** (-decay_db / 10):
                break
        self.field = p
        return out[:, :, :n]


def octave_pulse(fc, fs):
    """Zero-phase pulse with an octave spectrum (|H| of a 6th-order Butterworth). Returns signal, centre."""
    half = int(np.ceil(6 / fc * fs)); n = 16 * half
    f = np.fft.rfftfreq(n, 1 / fs); f[0] = 1e-9
    H = 1 / np.sqrt(1 + ((f / fc - fc / f) * 2 ** 0.5) ** 12)
    x = np.roll(np.fft.irfft(H, n), half)[:2 * half + 1] * np.hanning(2 * half + 3)[1:-1]
    return x - x.mean(), half
