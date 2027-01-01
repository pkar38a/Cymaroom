# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""Runs the whole program on a small room, in a temporary copy: solver, results, PDF, window, second copy, project file.

With the folder of a built program (CymaRoom.exe) as argument, tests that instead of the source."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); BUILT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else None
EXE = os.path.join(BUILT, "CymaRoom" + (".exe" if os.name == "nt" else "")) if BUILT else None
sys.path.insert(0, ROOT)
import numpy as np
from cymaroom import VERSION
from cymaroom import maps
from cymaroom.mesh import MeshGrid, Model
from cymaroom.params import analyse
from cymaroom.solver import BoxGrid, octave_pulse

web = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def physics():
    c = 343.0; g = BoxGrid((7, 5, 3), 63, [0] * 6, [0] * 6, c); s, _ = octave_pulse(63, g.fs)
    o = g.run(s, (.3, .4, .3), [(6.8, 4.7, 2.8)], 10, None)[0, 0][len(s):]
    F = abs(np.fft.rfft(o * np.hanning(len(o)), 8 * len(o))); f = np.fft.rfftfreq(8 * len(o), g.dt)
    for m in ((1, 1, 0), (2, 0, 0), (0, 0, 1)):
        exact = c / 2 * np.sqrt(sum((a / b) ** 2 for a, b in zip(m, (7, 5, 3)))); w = abs(f - exact) < 1
        assert abs(f[w][F[w].argmax()] / exact - 1) < .003, m


def cubes():
    """The value of a cube on a map is that of a receiver at its centre. A face painted as map surface is not a wall."""
    c = 343.0; dims = (4, 3, 2.6); src = (1, 1, 1.2); al = [.1, .2, .1, .15, .1, .3]
    P = {"maps": [{"name": "a", "kind": "z", "at": 1.2}, {"name": "b", "kind": "y", "at": 2}]}; tmp = tempfile.mkdtemp()
    q = lambda *p: [(p[0], p[1], p[2]), (p[0], p[2], p[3])]; X, Y, Z = dims
    walls = [("x0", (0, 0, 0), (0, Y, 0), (0, Y, Z), (0, 0, Z)), ("x1", (X, 0, 0), (X, Y, 0), (X, Y, Z), (X, 0, Z)), ("y0", (0, 0, 0), (X, 0, 0), (X, 0, Z), (0, 0, Z)),
             ("y1", (0, Y, 0), (X, Y, 0), (X, Y, Z), (0, Y, Z)), ("floor", (0, 0, 0), (X, 0, 0), (X, Y, 0), (0, Y, 0)), ("ceiling", (0, 0, Z), (X, 0, Z), (X, Y, Z), (0, Y, Z)),
             ("seats", (2, .5, .6), (3.5, .5, 1.2), (3.5, 2.5, 1.2), (2, 2.5, .6))]
    with open(os.path.join(tmp, "m.obj"), "w") as f:
        n = 1
        for name, *p in walls:
            f.write(f"usemtl {name}\n")
            for t in q(*p):
                f.writelines("v %g %g %g\n" % v for v in t); f.write(f"f {n} {n + 1} {n + 2}\n"); n += 3
    model = Model(os.path.join(tmp, "m.obj"), "m", "z"); shutil.rmtree(tmp); model.set_maps({"seats"})
    floor = next(f for f in maps.faces(model.tri, model.nrm, model.mat, model.names) if f["name"] == "floor")
    PM = {"maps": P["maps"] + [{"name": "c", "kind": "face", "face": floor["key"], "at": .8}]}
    for g, S in ((BoxGrid(dims, 250, al, [.1] * 6, c), maps.surfaces(P, dims)),
                 (MeshGrid(model, 250, al + [0], [.1] * 7, c, src), maps.surfaces(PM, model.size, model, {"seats"}))):
        sig, ce = octave_pulse(250, g.fs); tap = maps.Tap(S, g, src, ce, .001, .8); C = np.concatenate([p[2] for p in tap.parts]); assert len(tap.parts) == len(S)
        i = [k for k in range(7, len(C), len(C) // 9) if (C[k] > 3).all() and (C[k] < g.n - 4).all()]; at = [g.offset + (C[k] + .5) * g.h for k in i]; assert i
        R = g.run(sig, src, at, .8, tap=tap); res = tap.result(sig)
        for key, tol in (("T30", .01), ("EDT", .02), ("C80", .05), ("D50", .2), ("G", .05), ("LF", .02)):
            v = np.concatenate([maps.decode(m, key).ravel()[p[1]] for (_, m), p in zip(res, tap.parts)])
            for r, p, k in zip(R, at, i):
                a = analyse(r, sig, ce, g.fs, src, p, c, .001)[0][key]; assert abs(a - v[k]) < tol or (np.isnan(a) and np.isnan(v[k])), (key, a, v[k])


def call(url, data=None, kind="application/json", **head):
    r = urllib.request.Request(url, data, {"Content-Type": kind, **head} if data is not None else {})
    return web.open(r, timeout=120).read()


def begin(folder, env):
    link = os.path.join(folder, "port.txt")
    if os.path.exists(link):
        os.remove(link)
    env = dict(env, CYMAROOM_DATA=folder)
    p = subprocess.Popen([EXE] if BUILT else [sys.executable, "app.py"], cwd=folder, env=env)
    for _ in range(120):
        if os.path.exists(link) and open(link).read():
            url = "http://127.0.0.1:" + open(link).read()
            try:
                call(url + "/whoami"); return p, url
            except OSError:
                pass
        assert p.poll() is None, "app.py stopped"
        time.sleep(.5)
    raise AssertionError("app.py did not start")


def plugin():
    d = os.path.join(ROOT, "ingetrazo", "cymaroom")
    for f in ("__init__.py", "acoustics.py", "model.py", "panel.py"):
        t = open(os.path.join(d, f), encoding="utf-8").read(); compile(t, f, "exec")
        if "VERSION" in t or "__version__" in t:
            assert VERSION in t, f"{f} has another version number"


def before_012(raw):
    """The same project as a .kymaproj file, as written before 0.12."""
    z, b = zipfile.ZipFile(io.BytesIO(raw)), io.BytesIO()
    with zipfile.ZipFile(b, "w") as o:
        for n in z.namelist():
            o.writestr("kymaproj.json" if n == "cymaroom.json" else n, b'{"format": "kymaproj-1"}' if n == "cymaroom.json" else z.read(n))
    return b.getvalue()


def main():
    physics(); print("physics ok", flush=True); cubes(); print("map cubes ok", flush=True); plugin(); print("plugin files ok", flush=True)
    tmp = tempfile.mkdtemp(); running = []
    env = dict(os.environ, CYMAROOM_NOBROWSER="1", PYTHONUTF8="1", APPDATA=os.path.join(tmp, "appdata"), XDG_DATA_HOME=os.path.join(tmp, "xdg"))
    try:
        a, b = os.path.join(tmp, "first copy"), os.path.join(tmp, "second")
        for d in (a, b):
            if BUILT:
                os.makedirs(d); continue
            shutil.copytree(ROOT, d, ignore=shutil.ignore_patterns(".git", "*_results", "docs"))
        P = json.load(open(os.path.join(ROOT, "example.json"), encoding="utf-8"))
        P.update(dimensions=[4, 3, 2.6], sources={"S1": [1, 1, 1.2]}, receivers={"R1": [3, 2, 1.2]},
                 high_bands={"63": "off", "125": "diffusion", "1000": "diffusion", "2000": "diffusion", "4000": "off"},
                 maps=[{"name": "Ears", "kind": "z", "at": 1.2}, {"name": "Side", "kind": "x", "at": 2}])
        p, url = begin(a, env); running.append(p); q, other = begin(b, env); running.append(q)
        assert url != other, "two copies share one address"
        assert os.path.samefile(json.loads(call(url + "/whoami"))["folder"], BUILT or a)
        assert os.path.samefile(json.loads(call(other + "/whoami"))["folder"], BUILT or b); print("two copies ok", flush=True)
        call(url + "/run", json.dumps(P).encode())
        for _ in range(1200):
            s = json.loads(call(url + "/status"))
            if not s["running"]:
                break
            time.sleep(.5)
        r = json.loads(call(url + "/results")); assert r["csv"].count("\n") >= 6, s["log"]; print("calculation ok", flush=True)
        m = json.loads(call(url + "/file/maps.json")); assert r["maps"] and len(m["surfaces"]) == 2 and len(m["pictures"]) == 10 and {p["how"] for p in m["pictures"] if p["band"] == 125} == {"diffusion"}, "maps"; print("maps ok", flush=True)
        r = json.loads(call(url + "/report", json.dumps({"project": "Δοκιμή", "curves": True, "maps": True, "mapsel": {"surfaces": ["Ears", "Side"], "sources": ["S1"], "cells": ["T30|125", "SPL|250", "LF|500", "G|2000"]}}).encode())); assert r.get("file"), r
        assert call(url + "/report.pdf").startswith(b"%PDF"); print("report ok", flush=True)
        raw = call(url + "/save", json.dumps(P).encode()); assert "results/results.json" in zipfile.ZipFile(io.BytesIO(raw)).namelist()
        for x in (before_012(raw), raw):
            r = json.loads(call(other + "/open", x, "application/octet-stream", **{"X-CymaRoom": "1"})); assert "error" not in r, r
        if BUILT:
            call(url + "/icon.png"); subprocess.run([EXE, "--install-plugin"], env=dict(env, CYMAROOM_DATA=a), check=True, timeout=120)
            d = os.path.join(tmp, "appdata", "ingetrazo", "plugins", "cymaroom")
            assert os.path.isfile(os.path.join(d, "panel.py")) and os.path.samefile(open(os.path.join(d, "cymaroom_path.txt"), encoding="utf-8").read(), BUILT); print("plugin install ok", flush=True)
        assert json.loads(call(other + "/results"))["csv"] == json.loads(call(url + "/results"))["csv"]; print("project file ok", flush=True)
    finally:
        for p in running:
            p.terminate(); p.wait(20)
        shutil.rmtree(tmp, ignore_errors=True)
    print("ALL OK")


if __name__ == "__main__":
    main()
