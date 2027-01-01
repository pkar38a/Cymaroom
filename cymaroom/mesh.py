# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""Imports a model (OBJ, DAE, STL) and turns it into a grid.

Two neighbouring cells are separated when the line joining their centres crosses a
surface. The room is whatever connects to the source, so thin panels work and
no solid model is needed."""
import json, os, re, struct
import xml.etree.ElementTree as ET
import numpy as np
from numba import njit
from .solver import PATCH, PPW, BoxGrid, beta_from_alpha, depth_from_scatter

class UserError(ValueError):
    """An error whose text is written for the user."""


UNITS = {"m": 1.0, "cm": .01, "mm": .001, "in": .0254, "ft": .3048}


def _triangulate(P):
    """Ear clipping of a planar polygon, also non-convex. Returns index triples."""
    n = len(P)
    if n == 3:
        return [(0, 1, 2)]
    N = np.cross(P, np.roll(P, -1, 0)).sum(0); a = int(np.argmax(abs(N)))
    if abs(N[a]) < 1e-14:
        return []
    q = np.delete(P, a, 1); s = np.sign(N[a]) * (-1 if a == 1 else 1)
    cr = lambda o, b, c: s * ((q[b][0] - q[o][0]) * (q[c][1] - q[o][1]) - (q[b][1] - q[o][1]) * (q[c][0] - q[o][0]))
    I = list(range(n)); T = []
    while len(I) > 3:
        for k in range(len(I)):
            i, j, l = I[k - 1], I[k], I[(k + 1) % len(I)]
            if cr(i, j, l) <= 0:
                continue
            if any(cr(i, j, m) >= 0 and cr(j, l, m) >= 0 and cr(l, i, m) >= 0 for m in I
                   if m not in (i, j, l) and not any(np.array_equal(q[m], q[z]) for z in (i, j, l))):
                continue
            T.append((i, j, l)); I.pop(k); break
        else:                                  # degenerate point: drop the straightest one
            k = min(range(len(I)), key=lambda k: abs(cr(I[k - 1], I[k], I[(k + 1) % len(I)])))
            I.pop(k)
    return T + [tuple(I)]


def _obj(path):
    V, T, M, names, cur = [], [], [], [], "no material"
    text = open(path, encoding="utf-8", errors="replace").read().replace("\\\n", " ")
    for line in text.splitlines():
        w = line.split()
        if not w:
            continue
        if w[0] == "v":
            V.append([float(x) for x in w[1:4]])
        elif w[0] == "usemtl":
            cur = line.split(None, 1)[1].strip() if len(w) > 1 else "no material"
        elif w[0] == "f":
            ix = [int(x.split("/")[0]) for x in w[1:]]; ix = [i - 1 if i > 0 else len(V) + i for i in ix]
            if len(ix) < 3:
                continue
            P = np.array([V[i] for i in ix])
            if cur not in names:
                names.append(cur)
            for t in _triangulate(P):
                T.append(P[list(t)]); M.append(names.index(cur))
    u = re.search(r"units?\s*[=:]\s*(\w+)", text[:2000], re.I)
    unit = {"meters": "m", "centimeters": "cm", "millimeters": "mm", "inches": "in", "feet": "ft"}.get(u[1].lower()) if u else None
    return T, M, names, unit, None


def _stl(path):
    b = open(path, "rb").read(); n = struct.unpack("<I", b[80:84])[0] if len(b) > 84 else 0
    if len(b) == 84 + 50 * n:
        d = np.frombuffer(b, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), n, 84)
        T = d["v"].astype(float)
    else:
        T = np.array([[float(x) for x in m] for m in re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", b)]).reshape(-1, 3, 3)
    return T, [0] * len(T), ["no material"], None, None


def _dae(path):
    root = ET.parse(path).getroot()
    for e in root.iter():
        e.tag = e.tag.split("}")[-1]
    ids = {e.get("id"): e for e in root.iter() if e.get("id")}
    get = lambda url: ids[url.lstrip("#")]
    mname = {e.get("id"): (e.get("name") or e.get("id")) for e in root.iter("material")}
    T, M, names = [], [], []

    def geometry(g, X, bind):
        mesh = g.find("mesh")
        if mesh is None:
            return
        for pr in mesh:
            if pr.tag not in ("triangles", "polylist", "polygons"):
                continue
            inp = pr.findall("input"); st = max(int(i.get("offset", 0)) for i in inp) + 1
            iv = next(i for i in inp if i.get("semantic") == "VERTEX")
            ps = next(i for i in get(iv.get("source")).findall("input") if i.get("semantic") == "POSITION")
            src = get(ps.get("source")); V = np.array(src.find("float_array").text.split(), float).reshape(-1, 3)
            V = V @ X[:3, :3].T + X[:3, 3]
            name = mname.get(bind.get(pr.get("material")), pr.get("material")) or "no material"
            if name not in names:
                names.append(name)
            loops = []
            for p in pr.iter("p"):
                ix = np.array((p.text or "").split(), int)[int(iv.get("offset", 0))::st]
                if pr.tag == "triangles":
                    loops += list(ix.reshape(-1, 3))
                elif pr.tag == "polygons":
                    loops.append(ix)
                else:
                    loops += np.split(ix, np.cumsum(np.array(pr.find("vcount").text.split(), int))[:-1])
            for l in loops:
                for t in _triangulate(V[l]):
                    T.append(V[l][list(t)]); M.append(names.index(name))

    def node(n, X):
        for e in n:
            v = [float(x) for x in (e.text or "").split()] if e.tag in ("matrix", "translate", "scale", "rotate") else None
            Y = np.eye(4)
            if e.tag == "matrix":
                Y = np.array(v).reshape(4, 4)
            elif e.tag == "translate":
                Y[:3, 3] = v
            elif e.tag == "scale":
                Y[:3, :3] = np.diag(v)
            elif e.tag == "rotate":
                k = np.array(v[:3]) / np.linalg.norm(v[:3]); a = np.radians(v[3])
                K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
                Y[:3, :3] = np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * K @ K
            X = X @ Y
        for e in n:
            if e.tag == "node":
                node(e, X)
            elif e.tag == "instance_node":
                node(get(e.get("url")), X)
            elif e.tag == "instance_geometry":
                geometry(get(e.get("url")), X, {i.get("symbol"): i.get("target").lstrip("#") for i in e.iter("instance_material")})

    sc = root.find("scene/instance_visual_scene")
    for n in (get(sc.get("url")) if sc is not None else next(root.iter("visual_scene"))).findall("node"):
        node(n, np.eye(4))
    u = root.find("asset/unit"); up = root.find("asset/up_axis")
    return T, M, names, float(u.get("meter", 1)) if u is not None else 1.0, (up.text.strip()[0].lower() if up is not None else "y")


def _inge(path):
    """File from the IngeTrazo plugin: metres, z up."""
    d = json.load(open(path, encoding="utf-8"))
    if d.get("format") not in ("cymaroom-1", "kyma-1"):
        raise UserError("Unknown file version from IngeTrazo. Please update CymaRoom.")
    return np.array(d["triangles"], float).reshape(-1, 3, 3), d["tri_mat"], d["names"], 1.0, "z"


class Model:
    def __init__(self, path, unit="auto", up="auto"):
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".obj", ".dae", ".stl", ".inge"):
            raise UserError("Accepted files: OBJ, DAE, STL")
        T, M, self.names, u, ax = {".obj": _obj, ".dae": _dae, ".stl": _stl, ".inge": _inge}[ext](path)
        if not len(T):
            raise UserError("The file has no surfaces")
        T = np.array(T, float); self.mat = np.array(M, np.int64)
        self.unit_found = u is not None
        f = UNITS[unit] if unit in UNITS else (UNITS.get(u, 1.0) if isinstance(u, str) else (u or 1.0))
        T = T * f; up = ax or "z" if up == "auto" else up
        if up == "y":
            T = np.stack([T[..., 0], -T[..., 2], T[..., 1]], -1)
        N = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); A = np.linalg.norm(N, axis=1); ok = A > 1e-10
        self.shift = T[ok].min((0, 1))            # the minimum corner of the model becomes (0,0,0)
        self.tri = T[ok] - self.shift; self.mat = self.mat[ok]; self.nrm = N[ok] / A[ok, None]
        self.size = self.tri.max((0, 1)); self.slant = float((A[ok] / 4)[abs(self.nrm).max(1) < .9999].sum()); self.area = np.bincount(self.mat, A[ok] / 2, len(self.names))

    def set_maps(self, names):
        """Faces of these materials are map surfaces. They are taken out of the room: sound passes through them."""
        q = np.isin(self.mat, [i for i, n in enumerate(self.names) if n in names])
        self.map_tri, self.map_nrm, self.map_mat = self.tri[q], self.nrm[q], self.mat[q]
        self.tri, self.nrm, self.mat = self.tri[~q], self.nrm[~q], self.mat[~q]
        if not len(self.tri):
            raise UserError("The model has no surfaces other than map surfaces")
        a = np.linalg.norm(np.cross(self.tri[:, 1] - self.tri[:, 0], self.tri[:, 2] - self.tri[:, 0]), axis=1) / 2
        self.slant = float(a[abs(self.nrm).max(1) < .9999].sum() / 2)

    def edges(self, limit=6000):
        """Edges for the preview, without triangle diagonals."""
        d = {}
        for t, n in zip(np.round(self.tri, 4), self.nrm):
            for a, b in ((0, 1), (1, 2), (2, 0)):
                d.setdefault(tuple(sorted((tuple(t[a].tolist()), tuple(t[b].tolist())))), []).append(n)
        e = [k for k, n in d.items() if len(n) != 2 or abs(n[0] @ n[1]) < .999]
        e.sort(key=lambda k: -sum((x - y) ** 2 for x, y in zip(*k)))
        return [[*a, *b] for a, b in e[:limit]]


@njit(cache=True)
def _cross(tri, nrm, org, h, n, ax, idx, pos, tid):
    u = (ax + 1) % 3; v = (ax + 2) % 3; c = 0; e = 1e-7 * h
    st = np.array([n[1] * n[2], n[2], 1])
    for t in range(tri.shape[0]):
        if abs(nrm[t, ax]) < 1e-9:
            continue
        P = tri[t]
        bu = P[1, u] - P[0, u]; bv = P[1, v] - P[0, v]; cu = P[2, u] - P[0, u]; cv = P[2, v] - P[0, v]
        det = bu * cv - bv * cu
        if det == 0:
            continue
        i0 = max(0, int(np.ceil((P[:, u].min() - e - org[u]) / h - .5))); i1 = min(n[u] - 1, int(np.floor((P[:, u].max() + e - org[u]) / h - .5)))
        j0 = max(0, int(np.ceil((P[:, v].min() - e - org[v]) / h - .5))); j1 = min(n[v] - 1, int(np.floor((P[:, v].max() + e - org[v]) / h - .5)))
        tol = e * (abs(bu) + abs(bv) + abs(cu) + abs(cv)) / abs(det)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                x = org[u] + (i + .5) * h - P[0, u]; y = org[v] + (j + .5) * h - P[0, v]
                a = (x * cv - y * cu) / det; b = (bu * y - bv * x) / det
                if a < -tol or b < -tol or a + b > 1 + tol:
                    continue
                z = (P[0, ax] + a * (P[1, ax] - P[0, ax]) + b * (P[2, ax] - P[0, ax]) - org[ax]) / h - .5
                k = int(np.floor(z))
                if k < 0 or k >= n[ax] - 1:
                    continue
                if idx.size:
                    idx[c] = i * st[u] + j * st[v] + k * st[ax]; pos[c] = z - k; tid[c] = t
                c += 1
    return c


@njit(cache=True)
def _fill(bits, n, start):
    """Flood fill from the source. Returns the room cells and, if it escapes, the leak point."""
    st = np.array([-n[1] * n[2], n[1] * n[2], -n[2], n[2], -1, 1]); N = bits.size
    air = np.zeros(N, np.uint8); air[start] = 1; front = np.empty(1024, np.int64); front[0] = start; m = 1
    while m:
        nxt = np.empty(m * 6, np.int64); q = 0
        for a in range(m):
            i = front[a]; x = i // (n[1] * n[2]); y = i // n[2] % n[1]; z = i % n[2]
            if x == 0 or y == 0 or z == 0 or x == n[0] - 1 or y == n[1] - 1 or z == n[2] - 1:
                return air, i
            for f in range(6):
                if not (bits[i] >> f) & 1 and not air[i + st[f]]:
                    air[i + st[f]] = 1; nxt[q] = i + st[f]; q += 1
        front = nxt; m = q
    return air, -1


class Voxels:
    """Cells and blocked links of a cubic grid of size h."""
    def __init__(self, model, h, src):
        self.h = h; self.n = np.ceil(model.size / h - 1e-6).astype(np.int64) + 2
        self.org = -h * (1 + np.array([1.1e-5, 1.3e-5, 1.7e-5]))
        n = self.n; st = [n[1] * n[2], n[2], 1]; bits = np.zeros(int(n.prod()), np.uint8); L = []
        for ax in range(3):
            args = (model.tri, model.nrm, self.org, h, n, ax)
            z = np.zeros(0, np.int64); c = _cross(*args, z, np.zeros(0), z)
            i = np.empty(c, np.int64); p = np.empty(c); t = np.empty(c, np.int64); _cross(*args, i, p, t)
            o = np.lexsort((p, i)); i, p, t = i[o], p[o], t[o]
            first = np.r_[True, i[1:] != i[:-1]] if c else np.zeros(0, bool); last = np.r_[first[1:], True] if c else first
            w = abs(model.nrm[:, ax])
            bits[i[first]] |= 1 << (2 * ax + 1); bits[i[last] + st[ax]] |= 1 << (2 * ax)
            L.append((i[first], p[first], t[first], w[t[first]], np.full(first.sum(), ax)))
            L.append((i[last] + st[ax], 1 - p[last], t[last], w[t[last]], np.full(last.sum(), ax)))
        s = np.floor((np.asarray(src) - self.org) / h).astype(int)
        if (s < 1).any() or (s >= n - 1).any():
            raise UserError("The source is outside the model")
        self.air, leak = _fill(bits, n, int(s @ st))
        if leak >= 0:
            q = np.array([leak // st[0], leak // st[1] % n[1], leak % n[2]]); q = self.org + (q + .5) * h
            raise UserError("The model is not closed around the source. Leak near point "
                             f"({q[0]:.1f}, {q[1]:.1f}, {q[2]:.1f}) m. Close the gap with a surface "
                             "(for a real opening give it α = 1).")
        c, p, t, w, ax = [np.concatenate(x) for x in zip(*L)]; k = self.air[c] == 1
        self.cell, self.pos, self.w, self.ax = c[k], p[k], w[k], ax[k]; self.m = model.mat[t[k]]
        self.bits = bits; self.count = int(self.air.sum())
        self.area = np.bincount(self.m, self.w, len(model.names)) * h * h
        # volume, using the surface position inside the cell
        self.volume = (self.count + ((self.pos - .5) * self.w ** 2).sum()) * h ** 3

    def has(self, p):
        s = np.floor((np.asarray(p) - self.org) / self.h).astype(int)
        return bool((s >= 0).all() and (s < self.n).all() and self.air[np.ravel_multi_index(s, self.n)])


class MeshGrid(BoxGrid):
    CFL2 = 0.72       # stability margin for undersized cells at the boundary

    def __init__(self, model, fc, alpha, scatter, c, src, seed=1, ppw=PPW, h=None, hmax=1e9):
        self.c, self.fc = c, fc
        h = h or min(c / (fc * 2 ** .5) / ppw, hmax)
        x = Voxels(model, h, src); self.vox = x; self.n = x.n; self.h = np.full(3, h); self.offset = x.org
        self.dt = np.sqrt(self.CFL2 / 3) * h / c; self.fs = 1 / self.dt; self.shape = tuple(int(q) + 2 for q in x.n)
        self.lam = np.full(6, self.CFL2 / 3); k = 2 * np.pi * fc / c
        D = np.array([depth_from_scatter(s, k) for s in scatter]); off = np.arctan(k * D) / (2 * k)
        beta = np.array([beta_from_alpha(a) for a in alpha])
        q = np.array(np.unravel_index(x.cell, x.n))
        lab = np.floor((q + .5) * h / (PATCH * c / fc)).astype(np.int64)
        lab = (lab[0] * 4096 + lab[1]) * 4096 + lab[2]
        _, lab = np.unique(lab * len(D) + x.m, return_inverse=True)
        rng = np.random.default_rng(seed); d = np.zeros(x.cell.size)
        mat = np.zeros(lab.max() + 1, np.int64); mat[lab] = x.m
        for m in range(len(D)):
            z = np.nonzero(mat == m)[0]; hit = np.zeros(mat.size, bool); hit[z[rng.permutation(z.size)[::2]]] = True
            d += np.where((x.m == m), hit[lab] * D[m] - off[m], 0)
        cells, inv = np.unique(x.cell, return_inverse=True); N = cells.size; bits = x.bits[cells].astype(np.int64)
        # surface position inside the cell: corrects volumes, cross-sections and areas
        e = 1 + np.array([np.bincount(inv, (x.pos - .5) * x.w ** 2 * (x.ax == a), N) for a in range(3)])
        tr = np.array([e[1] * e[2], e[0] * e[2], e[0] * e[1]])
        self.wt = np.ones((N, 6), np.float32); st = [x.n[1] * x.n[2], x.n[2], 1]
        for f in range(6):
            j = cells + st[f // 2] * (2 * (f % 2) - 1); k = np.minimum(np.searchsorted(cells, j), N - 1)
            both = (cells[k] == j) & ((bits >> f) & 1 == 0)
            self.wt[both, f] = .5 * (tr[f // 2] + tr[f // 2][k])[both]
        v = e.prod(0) + np.bincount(inv, d * x.w / h, N)
        l = np.bincount(inv, .5 * c * self.dt / h * beta[x.m] * x.w * tr[x.ax, inv], N)
        need = sum(self.wt[:, f] * ((bits >> f) & 1 == 0) for f in range(6)) * self.CFL2 / 3 / 2 + .02
        self.v = np.maximum(v, need); self.l = l; self.nb = bits
        i = np.array(np.unravel_index(cells, x.n)) + 1; s = self.shape
        self.idx = (i[0] * s[1] + i[1]) * s[2] + i[2]
        A = x.air.reshape(x.n); some = A.any(2); K = np.zeros((s[0], s[1], 2), np.int64)
        K[1:-1, 1:-1, 0] = np.where(some, A.argmax(2) + 1, 1); K[1:-1, 1:-1, 1] = np.where(some, x.n[2] - A[:, :, ::-1].argmax(2) + 1, 1)
        self.krange = K

    @property
    def cells(self):
        return self.vox.count

    def _point(self, pos):
        idx, w = super()._point(pos); s = self.shape
        i = np.array(np.unravel_index(idx, s)) - 1; ok = self.vox.air[np.ravel_multi_index(i, self.n)] == 1
        if ok.all():
            return idx, w
        # near a surface: linear interpolation from room cells only
        u = (np.asarray(pos) - self.offset) / self.h - .5; g = np.maximum(1 - abs(i.T - u), 0).prod(1) * ok
        dx = (i[0] > u[0]) * 2. - 1; dy = (i[1] > u[1]) * 2. - 1; q = [g]
        for sg in (dx, dy):
            a = g * (sg > 0); b = g * (sg < 0)
            q.append((a / a.sum() - b / b.sum()) / self.h[0] if a.sum() > 1e-9 and b.sum() > 1e-9 else 0 * g)
        q[0] = g / g.sum()
        return idx, np.array(q)
