# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""python run.py project.json          run the analysis
   python run.py project.json --check  time and memory estimate only"""
import csv, datetime, json, os, sys, time
import numpy as np
from cymaroom.solver import FACES, BoxGrid, octave_pulse, speed_of_sound
from cymaroom.params import air_m, analyse
from cymaroom.diffusion import diffusion, diffusion_mesh
from cymaroom import VERSION, maps
from cymaroom.materials import lib
from cymaroom.mesh import MeshGrid, Model, Voxels

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BANDS = [63, 125, 250, 500, 1000, 2000, 4000]
HIGH = (1000, 2000, 4000)
METHODS = {"wave": "wave", "diffusion": "diffusion", "auto": "auto", "off": "off"}
COLS = ["T20", "T30", "EDT", "C50", "C80", "D50", "Ts", "G", "SPL", "LF", "LG", "curvature", "nonlin"]
HEAD = {"T20": "T20 (s)", "T30": "T30 (s)", "EDT": "EDT (s)", "C50": "C50 (dB)", "C80": "C80 (dB)",
        "D50": "D50 (%)", "Ts": "Ts (ms)", "G": "G (dB)", "SPL": "SPL (dB)", "LF": "LF (-)", "LG": "LG (dB)",
        "curvature": "Curvature C (%)", "nonlin": "Non-linearity ξ (‰)"}


class Progress:
    """Prints a line every 20 s. The percentage refers to the maximum length; runs often end earlier."""
    def __init__(self, name):
        self.name, self.last = name, time.time()

    def __call__(self, x):
        if time.time() - self.last > 20:
            self.last = time.time(); print(f"   {self.name}: {100 * x:.0f}% of the maximum length", flush=True)


def ram_gb():
    try:
        if os.name == "nt":
            import ctypes
            class M(ctypes.Structure):
                _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in "abcdefg"]
            m = M(); m.n = ctypes.sizeof(M); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.b / 1e9
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1e9
    except Exception:
        return float("inf")


def speed():
    g = BoxGrid((8, 6, 5), 500, [.1] * 6, [0] * 6, 343.)
    s, _ = octave_pulse(500, g.fs)
    g.run(s, (2, 2, 2), [(5, 4, 2)], .01, None)
    t = time.time(); o = g.run(s, (2, 2, 2), [(5, 4, 2)], .15, None)
    return g.cells * o.shape[2] / (time.time() - t)


def method_for(P, fc):
    """What "high_bands" says for each octave. Files from before 0.15 have only 1000 Hz and up: the rest is wave-based."""
    if "high_bands" not in P:                       # files from version 0.1
        return "wave" if fc <= max(P.get("max_band", 1000), 500) else "off"
    q = P["high_bands"].get(str(fc), "off" if fc in HIGH else "wave")
    if q not in METHODS:
        sys.exit(f"Unknown method for {fc} Hz: {q}")
    return q


def map_surfaces(P, *room):
    try:
        return maps.surfaces(P, *room)
    except ValueError as e:
        sys.exit(str(e))


def main(path, check=False):
    P = json.load(open(path, encoding="utf-8"))
    for n, m in P["materials"].items():
        if lib.check(m):
            sys.exit(f"Material '{n}': {lib.check(m)}")
        P["materials"][n] = lib.resolve(m)          # α from the physical parameters, where given
    c = speed_of_sound(P.get("temperature", 20)); geo = P.get("geometry"); model = None
    pts = list(P["sources"].items()) + list(P["receivers"].items())
    if geo:
        try:
            model = Model(os.path.join(os.path.dirname(os.path.abspath(path)), geo["file"]), geo.get("unit", "auto"), geo.get("up", "auto"))
            mats = []
            for n in model.names:
                k = geo.get("map", {}).get(n)
                if k not in P["materials"]:
                    sys.exit(f"Model material '{n}' has no acoustic material assigned")
                mats.append(P["materials"][k])
            painted = {n for n, m in zip(model.names, mats) if m.get("map")}; model.set_maps(painted)
            h0 = float(np.prod(model.size)) ** (1 / 3) / 70
            for sn, sp in P["sources"].items():
                x = Voxels(model, h0, sp)
                for n, q in pts:
                    if not x.has(q):
                        sys.exit(f"Point {n} is not in the same space as source {sn}")
        except (ValueError, OSError) as e:
            sys.exit(str(e))
        V, A, dims = x.volume, x.area, model.size; S = map_surfaces(P, dims, model, painted, x.has); box = float(np.prod(dims)) / V
        print("Areas: " + ", ".join(f"{n} {a:.1f} m2" for n, a in zip(model.names, A) if n not in painted))
    else:
        for f in FACES:
            if P["surfaces"].get(f) not in P["materials"]:
                sys.exit(f"Choose a material for surface {f}")
        dims = P["dimensions"]; mats = [P["materials"][P["surfaces"][f]] for f in FACES]
        for n, q in pts:
            if not all(0 < a < b for a, b in zip(q, dims)):
                sys.exit(f"Point {n} is outside the room")
        V = np.prod(dims); box = 1; S = map_surfaces(P, dims)
        A = np.array([dims[1] * dims[2]] * 2 + [dims[0] * dims[2]] * 2 + [dims[0] * dims[1]] * 2)
    if S:
        print("Map surfaces: " + ", ".join(s.name for s in S))
    if all(method_for(P, fc) == "off" for fc in BANDS):
        sys.exit("Choose a method for at least one octave")
    v = speed(); free = ram_gb(); plan = []
    print(f"Volume {V:.0f} m3 | computer speed {v / 1e6:.0f} Mcell/s | free memory {free:.1f} GB", flush=True)
    ppw_hi = float(P.get("ppw_high", 10)); limit = float(P.get("auto_max_hours", 2))
    for fc in BANDS:
        how = method_for(P, fc)
        if how == "off":
            continue
        b = BANDS.index(fc); al = [m["alpha"][b] for m in mats]; sc = [m["scattering"][b] for m in mats]
        m = air_m(fc, P.get("temperature", 20), P.get("humidity", 50))
        ab = np.dot(A, al) / A.sum()
        eyr = 0.161 * V / (-A.sum() * np.log(1 - min(ab, .95)) + 4 * m * V)
        ppw = ppw_hi if fc in HIGH else 10.0
        h = min(c / (fc * 2 ** .5) / ppw, V ** (1 / 3) / 25)
        if model and fc <= 250 and model.slant > 1e-3:   # slanted surfaces: finer grid
            h = min(h, max(c / (500 * 2 ** .5) / 10, .055 * V / model.slant))
        cells = V / h ** 3; T = min(2 * eyr + 12 / fc, 12); est = cells * T * c * 3 ** .5 / h / v * (1.2 if model else 1)
        gb = cells * box * (12 if model else 10) / 1e9; fits = gb < .8 * free
        if how == "auto":
            how = "wave" if fits and est / 3600 <= limit else "diffusion"
        dur = f"{est:.0f} s" if est < 90 else f"{est / 60:.0f} min" if est < 5400 else f"{est / 3600:.1f} h"
        note = f"wave: {gb:.2f} GB, ~{dur} per source"
        if how == "diffusion":
            print(f"{fc:5d} Hz  DIFFUSION, seconds   ({note})   T Eyring {eyr:.2f} s")
        elif fits:
            print(f"{fc:5d} Hz  {note}   T Eyring {eyr:.2f} s")
        else:
            print(f"{fc:5d} Hz  DOES NOT FIT IN MEMORY, skipped ({note}). Choose diffusion or auto.")
            continue
        fs = 2000 * np.sqrt(eyr / V)
        if how == "diffusion" and fc < fs:
            print(f"         Note: {fc} Hz is below the Schroeder frequency (about {fs:.0f} Hz). Diffusion does not see the room modes there; wave is the right method.")
        plan.append((fc, b, al, sc, m, eyr, how, ppw, h))
    if not plan:
        sys.exit("No octave can be calculated")
    if check:
        return
    sys.stdout.flush()
    out = os.path.splitext(path)[0] + "_results"; os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):                       # old results of the same project
        if f in ("parameters.csv", "results.json", "maps.json") or f.startswith("echogram_") or f.endswith(".pdf"):
            os.remove(os.path.join(out, f))
    rows, curves, pictures = [], {}, []
    for fc, b, al, sc, m, eyr, how, ppw, h in plan:
        lw = P["Lw"][b] if P.get("Lw") else None
        if how == "diffusion":
            for sn, sp in P["sources"].items():
                rec = list(P["receivers"].values()); T = min(1.6 * eyr + .2, 20); parts = maps.diffusion_points(S, dims, V, T, model, sp) if S else []
                more = rec + [q for part in parts for q in part[3]]; k = len(rec)
                R = diffusion_mesh(model, al, sp, more, c, m, T, V, A.sum(), lw) if model else diffusion(dims, al, sp, more, c, m, T, lw)
                for i, info, pos, q in parts:
                    F = [r[0] for r in R[k:k + len(q)]]; k += len(q)
                    pictures.append(dict(maps.encode(info, pos, {z: np.array([f[z] for f in F]) for z in maps.KEYS if F and z in F[0]}), surface=i, source=sn, band=fc, how=how))
                for rn, (r, t, e, L) in zip(P["receivers"], R):
                    rows.append(dict(source=sn, receiver=rn, band=fc, how=how, **r)); curves[sn, rn, fc] = (t, e, L)
            print(f"{fc} Hz: diffusion, done", flush=True)
            continue
        for sn, sp in P["sources"].items():
            if model:
                try:
                    g = MeshGrid(model, fc, al, sc, c, sp, P.get("seed", 1), ppw, h)
                except ValueError as e:
                    sys.exit(f"{fc} Hz: {e}")
            else:
                g = BoxGrid(dims, fc, al, sc, c, P.get("seed", 1), ppw)
            sig, ce = octave_pulse(fc, g.fs); T = min(4 * eyr + .3, 15) + len(sig) / g.fs
            t0 = time.time(); tap = maps.Tap(S, g, sp, ce, m, T) if S else None
            R = g.run(sig, sp, list(P["receivers"].values()), T, progress=Progress(f"{fc} Hz {sn}"), tap=tap)
            if tap:
                pictures += [dict(q, surface=i, source=sn, band=fc, how=how) for i, q in tap.result(sig)]; del tap
            print(f"{fc} Hz {sn}: {time.time() - t0:.1f} s, response {R.shape[2] / g.fs:.2f} s", flush=True)
            for (rn, rp), resp in zip(P["receivers"].items(), R):
                r, t, e, L = analyse(resp, sig, ce, g.fs, sp, rp, c, m, lw)
                rows.append(dict(source=sn, receiver=rn, band=fc, how=how, **r)); curves[sn, rn, fc] = (t, e, L)
    rows.sort(key=lambda r: (r["source"], r["receiver"], r["band"]))
    with open(os.path.join(out, "parameters.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";"); w.writerow(["Source", "Receiver", "Octave (Hz)", "Method"] + [HEAD[k] for k in COLS])
        for r in rows:
            w.writerow([r["source"], r["receiver"], r["band"], METHODS[r["how"]]] +
                       ["" if not np.isfinite(r.get(k, np.nan)) else f"{r[k]:.2f}".replace(".", ",") for k in COLS])
    plots(curves, out)
    if S:
        with open(os.path.join(out, "maps.json"), "w", encoding="utf-8") as f:
            json.dump(dict(step=maps.STEP, surfaces=[s.describe() for s in S], pictures=pictures, Lw=P.get("Lw"), all_bands=BANDS,
                           sources=P["sources"], receivers=P["receivers"]), f, ensure_ascii=False)
    if model:
        names, edges = model.names, [[float(x) for x in e] for e in model.edges(3000)]
    else:
        lab = {"x0": "Wall x = 0", "x1": "Wall x = length", "y0": "Wall y = 0", "y1": "Wall y = width", "floor": "Floor", "ceiling": "Ceiling"}
        names = [f"{lab[f]} - {P['surfaces'][f]}" for f in FACES]; a, b, h = map(float, dims)
        q = [(0, 0), (a, 0), (a, b), (0, b)]
        edges = [[*q[i], z, *q[(i + 1) % 4], z] for z in (0, h) for i in range(4)] + [[*p, 0, *p, h] for p in q]
    snapshot(out, dict(version=VERSION, date=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), all_bands=BANDS, volume=float(V),
                       size=[float(x) for x in dims], temperature=P.get("temperature", 20), humidity=P.get("humidity", 50), Lw=P.get("Lw"),
                       sources=P["sources"], receivers=P["receivers"], edges=edges, model=bool(model),
                       surfaces=[dict(name=n, area=float(a), alpha=m["alpha"], scattering=m["scattering"]) for n, a, m in zip(names, A, mats) if a > 0]), rows, curves)
    print("\n" + "Position    Hz " + "".join(f"{k:>7}" for k in COLS[:11]))
    for r in rows:
        print(f"{r['source'] + '-' + r['receiver']:<9}{r['band']:5d} " + "".join(f"{r.get(k, np.nan):7.2f}" for k in COLS[:11])
              + ("  diffusion" if r["how"] == "diffusion" else ""))
    if any(r["how"] == "diffusion" for r in rows):
        print("Diffusion: C50, C80, D50 and Ts are indicative, LF and LG are not calculated, s is ignored.")
    print("Results folder:", out)


def snapshot(out, d, rows, curves):
    """results.json: everything the PDF report needs, exactly as it was calculated."""
    num = lambda v: None if isinstance(v, (float, np.floating)) and not np.isfinite(v) else float(v) if isinstance(v, np.floating) else v
    d["rows"] = [{k: num(v) for k, v in r.items()} for r in rows]; d["curves"] = {}
    for (s, r, b), (t, e, L) in curves.items():
        q = (t > -.01) & (t < .25); te, ee = t[q] * 1e3, e[q]; n = max(1, te.size // 900); m = te.size // n * n
        end = np.argmax(L < -62) if (L < -62).any() else L.size; i = np.unique(np.linspace(np.argmax(t >= 0), max(end - 1, 1), 300).astype(int))
        d["curves"][f"{s}|{r}|{b}"] = dict(te=te[:m:n].round(2).tolist(), e=ee[:m].reshape(-1, n).max(1).round(1).tolist(),
                                           t=t[i].round(4).tolist(), L=L[i].round(2).tolist())
    with open(os.path.join(out, "results.json"), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)


def plots(curves, out):
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    for s, r in sorted({k[:2] for k in curves}):
        ks = sorted(k for k in curves if k[:2] == (s, r)); n = len(ks)
        fig, ax = plt.subplots(n, 2, figsize=(11, 2.1 * n + .6), squeeze=False, constrained_layout=True)
        for a, k in zip(ax, ks):
            t, e, L = curves[k]; q = t > -.02
            a[0].plot(t[q] * 1e3, e[q], lw=.6, color="#2a78d6"); a[0].set_xlim(-10, 250)
            top = e.max() + 3; a[0].set_ylim(top - 50, top); a[0].set_ylabel(f"{k[2]} Hz\ndB/ms")
            a[1].plot(t[q], L[q], color="#2a78d6", lw=1.6); a[1].set_ylim(-62, 2); a[1].set_xlim(0, t[np.argmax(L < -62)] if (L < -62).any() else None)
            for z in a:
                z.grid(alpha=.25); z.spines[["top", "right"]].set_visible(False)
        ax[0][0].set_title("Echogram"); ax[0][1].set_title("Decay curve (Schroeder)")
        ax[-1][0].set_xlabel("time after direct sound (ms)"); ax[-1][1].set_xlabel("time (s)")
        fig.suptitle(f"Source {s}, receiver {r}"); fig.savefig(os.path.join(out, f"echogram_{s}_{r}.png"), dpi=130); plt.close(fig)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], "--check" in sys.argv)
