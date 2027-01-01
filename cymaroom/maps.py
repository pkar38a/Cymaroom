# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""Map surfaces: the room parameters in every grid cube that a plane cuts.

Every cube is a receiver of its own. Its response is not kept: while the solver runs, the energy is added up in
steps of 1 to 5 ms after the arrival of the direct sound, which is all that the parameters need."""
import base64

import numpy as np

KEYS = ("T30", "T20", "EDT", "C80", "C50", "D50", "Ts", "G", "LF", "LG")
STEP = {"T30": .001, "T20": .001, "EDT": .001, "C80": .01, "C50": .01, "D50": .01, "Ts": .1, "G": .01, "LF": .001, "LG": .01}
CUBES = 100000           # at most, per octave, on all the surfaces together
MEMORY = 300e6           # bytes for the energy steps of one octave
AXES = {"x": 0, "y": 1, "z": 2}


# ---- planes and faces
def frame(n):
    """Horizontal and upward direction (u, v) in the plane with normal n. A horizontal plane is seen as a plan: u = x, v = y."""
    n = np.asarray(n, float)
    if abs(n[2]) > .999:
        return np.array([1., 0, 0]), np.array([0, 1., 0])
    u = np.cross([0, 0, 1.], n); u /= np.linalg.norm(u); u *= np.sign(u[np.argmax(abs(u))]); v = np.cross(n, u)
    v = v * np.sign(v[2])
    return np.round(u, 12) + 0., np.round(v, 12) + 0.


def faces(tri, nrm, mat, names):
    """Flat faces of a model: triangles of one material in one plane. Largest first."""
    if not len(tri):
        return []
    s = np.where(abs(nrm[:, 2]) > 1e-6, np.sign(nrm[:, 2]), np.where(abs(nrm[:, 1]) > 1e-6, np.sign(nrm[:, 1]), np.sign(nrm[:, 0])))
    N = nrm * s[:, None]; d = (N * tri[:, 0]).sum(1)
    A = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
    q = np.column_stack([mat, np.round(N, 3), np.round(d, 3)]); _, inv = np.unique(q, axis=0, return_inverse=True); inv = inv.ravel()
    size = np.bincount(inv, A); G = []
    first = np.zeros(size.size, int); o = np.argsort(A); first[inv[o]] = o              # the largest triangle speaks for its group
    owner = np.zeros(size.size, int)
    for g in np.argsort(-size):
        t = first[g]
        for k, f in enumerate(G):
            if f["m"] == mat[t] and f["N"] @ N[t] > .99995 and abs(f["d"] - d[t]) < .005:
                owner[g] = k; break
        else:
            owner[g] = len(G); G.append(dict(m=int(mat[t]), N=N[t], d=float(d[t])))
    own = owner[inv]; out = []
    for k, f in enumerate(G):
        i = np.nonzero(own == k)[0]; n = f["N"] + 0.
        out.append(dict(key=f"{names[f['m']]}|{n[0]:.2f},{n[1]:.2f},{n[2]:.2f}|{f['d']:.2f}".replace("-0.00", "0.00"),
                        name=names[f["m"]], normal=n, d=f["d"], tri=tri[i], area=float(A[i].sum())))
    return sorted(out, key=lambda f: -f["area"])


def outline(tri):
    """Edges that belong to one triangle only."""
    n = {}
    for t in np.round(tri, 4) + 0.:
        for a, b in ((0, 1), (1, 2), (2, 0)):
            k = tuple(sorted((tuple(t[a].tolist()), tuple(t[b].tolist())))); n[k] = n.get(k, 0) + 1
    return [[*a, *b] for (a, b), c in n.items() if c == 1]


def section(tri, n, d):
    """Lines where the plane n.p = d cuts the triangles."""
    if not len(tri):
        return []
    s = tri @ n - d; s = np.where(abs(s) < 1e-7, 1e-7, s); out = []
    for t, q in zip(tri[(s.min(1) < 0) & (s.max(1) > 0)], s[(s.min(1) < 0) & (s.max(1) > 0)]):
        p = [t[a] + (t[b] - t[a]) * q[a] / (q[a] - q[b]) for a, b in ((0, 1), (1, 2), (2, 0)) if q[a] * q[b] < 0]
        out.append([*p[0], *p[1]])
    return out


class Surface:
    """A plane, or a face of the model, in coordinates u (horizontal) and v of its own plane."""
    def __init__(self, name, n, d, box, tri=None, lines=()):
        self.name, self.n, self.d = name, np.asarray(n, float), float(d); self.u, self.v = frame(n)
        to = lambda p: np.stack([np.asarray(p, float) @ self.u, np.asarray(p, float) @ self.v], -1)
        self.tri = None if tri is None else to(tri)
        c = to([[a, b, z] for a in (0, box[0]) for b in (0, box[1]) for z in (0, box[2])]) if tri is None else self.tri.reshape(-1, 2)
        self.lo, self.hi = c.min(0), c.max(0)
        self.area = float(np.prod(self.hi - self.lo)) if tri is None else float(
            abs(np.cross(*np.moveaxis(np.pad(self.tri[:, 1:] - self.tri[:, :1], ((0, 0), (0, 0), (0, 1))), 1, 0))[:, 2]).sum() / 2)
        L = np.array(lines, float).reshape(-1, 2, 3); self.lines = to(L).reshape(-1, 4).round(3).tolist()

    def point(self, u, v):
        return np.multiply.outer(u, self.u) + np.multiply.outer(v, self.v) + self.d * self.n

    def inside(self, u, v):
        """Which points (centres uc x vc) belong to the surface."""
        if self.tri is None:
            return np.ones((u.size, v.size), bool)
        m = np.zeros((u.size, v.size), bool)
        for a, b, c in self.tri:
            det = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if abs(det) < 1e-12:
                continue
            lo, hi = np.minimum(np.minimum(a, b), c) - 1e-6, np.maximum(np.maximum(a, b), c) + 1e-6
            i = slice(*np.searchsorted(u, (lo[0], hi[0]))); j = slice(*np.searchsorted(v, (lo[1], hi[1])))
            x, y = u[i][:, None] - a[0], v[j][None, :] - a[1]
            p = (x * (c[1] - a[1]) - y * (c[0] - a[0])) / det; q = (y * (b[0] - a[0]) - x * (b[1] - a[1])) / det
            m[i, j] |= (p > -1e-6) & (q > -1e-6) & (p + q < 1 + 1e-6)
        return m

    def describe(self):
        return dict(name=self.name, u=self.u.tolist(), v=self.v.tolist(), n=self.n.tolist(), d=self.d,
                    box=[float(x) for x in (*self.lo, *self.hi)], lines=self.lines)


def toward(f, tri):
    """1 or -1: the side of a face where the room is, judged by what lies in front of it (for the drawings)."""
    t = f["tri"][0]; o = t.mean(0) + .02 * f["normal"]; e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    h = np.cross(f["normal"], e2); a = (e1 * h).sum(1); ok = abs(a) > 1e-9; a = np.where(ok, a, 1)
    s = o - tri[:, 0]; u = (s * h).sum(1) / a; q = np.cross(s, e1); v = (q @ f["normal"]) / a; r = (e2 * q).sum(1) / a
    return 1 if (ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (r > 0)).any() else -1


def _touches(tri, n, side):
    """Is any part of the triangles in the room?"""
    w = np.random.default_rng(1).dirichlet((1, 1, 1), 40)
    return any(side(p + z * n) for t in tri[:50] for p in w @ t for z in (0, .1, -.1))


def surfaces(P, dims, model=None, painted=(), side=None):
    """The map surfaces of a project. painted: model materials that mark map surfaces. side(p): is p in the room?"""
    out = []; dims = [float(x) for x in dims]
    if model:
        if painted:
            own = {}
            for f in faces(model.map_tri, model.map_nrm, model.map_mat, model.names):
                own[f["name"]] = own.get(f["name"], 0) + 1
                if side and not _touches(f["tri"], f["normal"], side):
                    print(f"Map surface {f['name']}, {f['area']:.1f} m2, is not in the same space as the source. It is left out."); continue
                out.append(Surface(f["name"] + (f" ({own[f['name']]})" if own[f["name"]] > 1 else ""), f["normal"], f["d"], dims, f["tri"], outline(f["tri"])))
        known = {f["key"]: f for f in faces(model.tri, model.nrm, model.mat, model.names)} if any(m["kind"] == "face" for m in P.get("maps") or []) else {}
    for m in P.get("maps") or []:
        at = float(m.get("at", 0))
        if m["kind"] == "face":
            f = known.get(m.get("face")) if model else None
            if f is None:
                raise ValueError(f"Map surface '{m['name']}': choose its face again. The model has changed.")
            n = f["normal"]; s = 1
            if side:                                     # the distance is measured into the room
                c = f["tri"].mean(1); s = 1 if sum(side(p + .1 * n) for p in c) >= sum(side(p - .1 * n) for p in c) else -1
            if side and not _touches(f["tri"] + s * at * n, n, side):
                raise ValueError(f"Map surface '{m['name']}' is outside the room")
            L = np.array(outline(f["tri"])).reshape(-1, 2, 3) + s * at * n
            out.append(Surface(m["name"], n, f["d"] + s * at, dims, f["tri"], L))
            continue
        a = AXES[m["kind"]]; n = np.eye(3)[a]
        if not 0 < at < dims[a]:
            raise ValueError(f"Map surface '{m['name']}' is outside the room")
        if model:
            L = section(model.tri, n, at)
        else:
            i, j = [q for q in range(3) if q != a]; c = np.zeros((4, 3)); c[:, a] = at; c[1:3, i] = dims[i]; c[2:, j] = dims[j]
            L = [[*c[q], *c[(q + 1) % 4]] for q in range(4)]
        out.append(Surface(m["name"], n, at, dims, None, L))
    return out


# ---- cubes
def _axis(w, h, org, n):
    """If direction w is a grid axis: (cube size, first grid line, number of cubes)."""
    a = int(np.argmax(abs(w)))
    return (h[a], org[a], n[a]) if w[a] > 1 - 1e-9 else None


def raster(s, h, org, n, air, k):
    """Squares of k x k cubes over the surface. The parameters are those of the cube in the middle of each square.

    Returns (description, positions in the picture, cubes [i, j, l])."""
    ax = []
    for w, lo, hi in ((s.u, s.lo[0], s.hi[0]), (s.v, s.lo[1], s.hi[1])):
        g = _axis(w, h, org, n)
        if g:                                            # squares follow the cubes of the grid
            i0 = max(0, int(np.floor((lo - g[1]) / g[0] + 1e-9))); i1 = min(g[2], int(np.ceil((hi - g[1]) / g[0] - 1e-9)))
            m = max(1, -(-(i1 - i0) // k)); c = np.minimum(i0 + np.arange(m) * k + k // 2, i1 - 1)
            ax.append((g[1] + i0 * g[0], k * g[0], g[1] + (c + .5) * g[0]))
        else:                                            # sloping surface: as many squares as there are cubes along it
            e = k * float(np.mean(h)); m = max(1, int(np.ceil((hi - lo) / e - 1e-9))); ax.append((lo, e, lo + (np.arange(m) + .5) * e))
    (u0, du, u), (v0, dv, v) = ax
    keep = np.nonzero(s.inside(u, v).ravel())[0]; p = s.point(np.repeat(u, v.size)[keep], np.tile(v, u.size)[keep])
    cell = np.full((keep.size, 3), -1); done = np.zeros(keep.size, bool); H = np.asarray(h, float)
    for z in (0, .5, -.5):                               # a face that lies on a wall: the cube on the side of the room
        c = np.floor((p + z * H.mean() * s.n - org) / H + 1e-9).astype(int)
        if air is None:
            c = np.clip(c, 0, np.asarray(n) - 1); ok = np.ones(keep.size, bool)
        else:
            ok = ((c >= 0) & (c < n)).all(1); ok[ok] = air[np.ravel_multi_index(c[ok].T, n)] == 1
        new = ok & ~done; cell[new] = c[new]; done |= ok
    return dict(u0=float(u0), v0=float(v0), du=float(du), dv=float(dv), nu=int(u.size), nv=int(v.size), k=int(k)), keep[done], cell[done]


def encode(info, pos, values):
    """One picture as 16-bit whole numbers. -32768 means no value."""
    out = dict(info, values={})
    for q in KEYS:
        x = values.get(q)
        if x is None or not np.isfinite(x).any():
            continue
        z = np.full(info["nu"] * info["nv"], -32768, "<i2"); y = np.where(np.isfinite(x), np.clip(np.nan_to_num(x / STEP[q], posinf=0, neginf=0), -32767, 32767), -32768)
        z[pos] = np.round(y).astype("<i2"); out["values"][q] = base64.b64encode(z.tobytes()).decode("ascii")
    return out


def decode(m, key):
    """Picture [u, v] of a parameter, NaN where there is no value."""
    if key not in m["values"]:
        return None
    z = np.frombuffer(base64.b64decode(m["values"][key]), "<i2").reshape(m["nu"], m["nv"]).astype(float)
    return np.where(z == -32768, np.nan, z * STEP[key])


class Tap:
    """Collects the energy in the cubes of all map surfaces during one run of the wave solver."""
    def __init__(self, S, g, src, centre, m_air, tmax):
        self.S = S; self.fs = g.fs; self.c = g.c; vox = getattr(g, "vox", None); air = None if vox is None else vox.air
        n = np.asarray(g.n); k = max(1, int(np.ceil(np.sqrt(sum(s.area for s in S) / np.mean(g.h) ** 2 / CUBES) - 1e-9)))
        while True:
            self.parts = [raster(s, g.h, g.offset, n, air, k) for s in S]; count = sum(len(p[1]) for p in self.parts)
            self.step = next((q for q in (.001, .0025) if count * (tmax / q + 3) * 4 <= MEMORY), .005)
            if count * (tmax / self.step + 3) * 4 <= 2 * MEMORY:
                break
            k += 1
        C = np.concatenate([p[2] for p in self.parts]).reshape(-1, 3); st = np.array([g.shape[1] * g.shape[2], g.shape[2], 1])
        self.idx = (C + 1) @ st; self.nbr = np.empty((len(C), 8), np.int64)

        def free(c, f):
            """Can one go from cubes c to their neighbours on side f?"""
            a = f // 2; q = c[:, a] > 0 if f % 2 == 0 else c[:, a] < n[a] - 1
            return q if vox is None else q & ((vox.bits[np.ravel_multi_index(c.T, n)] >> f) & 1 == 0)
        for a in (0, 1):                                 # first and second neighbours along x and y, mirrored at the walls
            near = [free(C, 2 * a), free(C, 2 * a + 1)]
            for z, sg in ((0, -1), (1, 1)):
                e = np.zeros(3, int); e[a] = sg; c = C + near[z][:, None] * e; far = near[z] & free(c, 2 * a + z)
                self.nbr[:, 4 * a + z] = self.idx + near[z] * sg * st[a]
                self.nbr[:, 4 * a + 2 + z] = self.idx + sg * st[a] * np.where(far, 2, np.where(near[z], 1, -1 * near[1 - z]))
        d = np.asarray(src, float) - (g.offset + (C + .5) * g.h); r = np.linalg.norm(d, axis=1); self.n0 = centre + r / g.c * g.fs
        e = np.linalg.norm(d[:, :2], axis=1); d = np.where(e[:, None] > 1e-6, d[:, :2] / np.maximum(e, 1e-12)[:, None], [1., 0.])
        self.lat = np.column_stack([-d[:, 1] / 2 / g.h[0], d[:, 0] / 2 / g.h[1]]) * g.c / g.fs
        self.E = np.zeros((len(C), int(np.ceil(tmax / self.step)) + 3), np.float32); self.sums = np.zeros((len(C), 3)); self.vel = np.zeros(len(C))
        self.num = np.array([self.step * g.fs, np.exp(-2 * np.pi * 1.5 / g.fs), centre, m_air * g.c / g.fs, .005 * g.fs, .08 * g.fs])

    def result(self, sig):
        """[(surface number, picture)] with the definitions of params.analyse."""
        E = self.E.astype(float); used = np.nonzero(E.any(0))[0]; E = E[:, :used.max() + 1 if used.size else 1]
        tot = E.sum(1); ref = (np.asarray(sig) ** 2).sum() / (40 * np.pi) ** 2; h = self.step
        with np.errstate(all="ignore"):
            sch = np.cumsum(E[:, ::-1], 1)[:, ::-1][:, 1:]; L = 10 * np.log10(np.maximum(sch / tot[:, None], 1e-30)); t = np.arange(L.shape[1]) * h
            early = lambda ms: E[:, :1 + int(round(ms / 1000 / h))].sum(1)
            v = {"EDT": slope(L - L[:, :1], t, 0, -10), "T20": slope(L, t, -5, -25), "T30": slope(L, t, -5, -35),
                 "C50": 10 * np.log10(early(50) / (tot - early(50))), "C80": 10 * np.log10(early(80) / (tot - early(80))),
                 "D50": 100 * early(50) / tot, "Ts": 1000 * self.sums[:, 0] / self.fs / tot, "G": 10 * np.log10(tot / ref),
                 "LF": self.sums[:, 1] / early(80), "LG": 10 * np.log10(self.sums[:, 2] / ref)}
        out = []; a = 0
        for i, (info, pos, _c) in enumerate(self.parts):
            b = a + len(pos); out.append((i, encode(info, pos, {q: x[a:b] for q, x in v.items()}))); a = b
        return out


def slope(L, t, hi, lo):
    """Reverberation time of every row, from a straight line between hi and lo dB."""
    m = (L <= hi) & (L >= lo); n = m.sum(1); x = m * t; y = np.where(m, L, 0)
    b = (n * (x * y).sum(1) - x.sum(1) * y.sum(1)) / (n * (x * x).sum(1) - x.sum(1) ** 2)
    return np.where((L.min(1) <= lo - 5) & (n >= 4), -60 / b, np.nan)


def diffusion_points(S, dims, V, tmax, model=None, src=None):
    """Pictures for the diffusion method, whose field is smooth: squares of about V^(1/3)/24."""
    most = min(2500, int(2.5e8 / 8 / (tmax / 2.5e-4 + 1))); parts = []
    h = max(V ** (1 / 3) / 24, np.sqrt(sum(s.area for s in S) / most))
    if model:
        from .mesh import Voxels
        x = Voxels(model, V ** (1 / 3) / 28, src); k = max(1, round(h / x.h)); H, org, n, air = np.full(3, x.h), x.org, x.n, x.air
    else:
        n = np.maximum(np.ceil(np.asarray(dims, float) / h).astype(int), 1); H, org, air, k = np.asarray(dims, float) / n, np.zeros(3), None, 1
    for i, s in enumerate(S):
        info, pos, cell = raster(s, H, org, n, air, k); info["k"] = 0; parts.append((i, info, pos, org + (cell + .5) * H))
    return parts
