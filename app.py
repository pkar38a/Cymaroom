# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""Settings window in the browser. Runs locally only, at 127.0.0.1."""
import base64, io, json, os, re, shutil, socket, subprocess, sys, threading, time, traceback, urllib.request, webbrowser, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FROZEN = getattr(sys, "frozen", False)                      # installed as a program (CymaRoom.exe)
HERE = sys._MEIPASS if FROZEN else os.path.dirname(os.path.abspath(__file__))     # files of the program
FOLDER = os.path.dirname(os.path.abspath(sys.executable)) if FROZEN else HERE     # what the IngeTrazo plugin points to


def data_folder():
    """Open project, model and results: beside app.py, or in the user's own folder when installed."""
    if os.environ.get("CYMAROOM_DATA"):
        return os.path.abspath(os.environ["CYMAROOM_DATA"])
    if not FROZEN:
        return HERE
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base or os.path.expanduser("~"), "CymaRoom")


DATA = data_folder(); os.makedirs(DATA, exist_ok=True)
if FROZEN:
    os.environ.setdefault("NUMBA_CACHE_DIR", os.path.join(DATA, "cache"))
PROJECT = os.path.join(DATA, "project.json"); RESULTS = os.path.join(DATA, "project_results")
from cymaroom import COPYRIGHT, VERSION, maps
from cymaroom.materials import lib
from cymaroom.mesh import Model, UserError
PORT = int(os.environ.get("CYMAROOM_PORT", 8765))
PORT_FILE = os.path.join(DATA, "port.txt"); INGE = os.path.join(DATA, "inge.new"); version = [0]
job = {"proc": None, "log": "", "kind": ""}
window = {"own": False, "idle": 0}                         # own: CymaRoom has its own window, not a browser tab


def pump(p):
    for line in p.stdout:
        job["log"] += line
    p.wait()
    if p.returncode and p.returncode > 0:
        job["log"] += "\nThe calculation stopped with an error.\n"


def running():
    return job["proc"] is not None and job["proc"].poll() is None


def ingest():
    """Takes in a model from IngeTrazo. Keeps sources, receivers, settings and materials edited here."""
    d = json.load(open(INGE, encoding="utf-8")); dst = os.path.join(DATA, "model.inge")
    os.replace(INGE, dst); m = Model(dst)
    with open(PROJECT, encoding="utf-8") as f:
        P = json.load(f)
    old = P.get("geometry") or {}; first = old.get("file") != "model.inge"; mats = P["materials"]; mp = old.get("map", {}) if not first else {}
    if first:
        mats = P["materials"] = {}
    for n, q in d["materials"].items():
        if n not in mats or mats[n].get("base") != q:       # new, or changed in IngeTrazo
            mats[n] = dict(q, base=q)
        mp[n] = n
    for n in [n for n, q in mats.items() if "base" in q and n not in d["names"]]:
        del mats[n]                                         # no longer in the model
    P["geometry"] = {"file": "model.inge", "unit": "auto", "up": "auto", "shift": [float(x) for x in m.shift],
                     "map": {n: mp[n] for n in d["names"] if mp.get(n) in mats}}
    size = [float(x) for x in m.size]
    for g in ("sources", "receivers"):
        for i, (k, p) in enumerate(P[g].items()):
            if not first:                                   # same place in the room even if the reference corner moved
                p = [round(a + b - c, 3) for a, b, c in zip(p, old.get("shift", m.shift), m.shift)]
            if first or not all(0 < a < b for a, b in zip(p, size)):
                p = [round(size[0] * (.25 if g == "sources" else .55 + .1 * (i % 3)), 2), round(size[1] * (.5 if g == "sources" else .35 + .12 * (i % 3)), 2),
                     round(min(1.5 if g == "sources" else 1.2, size[2] / 2), 2)]
            P[g][k] = p
    save(P); version[0] += 1


def save(P):
    with open(PROJECT + ".tmp", "w", encoding="utf-8") as f:
        json.dump(P, f, ensure_ascii=False, indent=1)
    os.replace(PROJECT + ".tmp", PROJECT)


KEEP = re.compile(r"parameters\.csv|results\.json|maps\.json|echogram_[^/\\:]{1,120}\.png")
MODEL = re.compile(r"model\.(obj|dae|stl|inge)")
OLD_MODEL = "model.kyma"                                    # its name before 0.12


def modern(P):
    """Settings from before 0.12 use the new name of the IngeTrazo model."""
    if (P.get("geometry") or {}).get("file") == OLD_MODEL:
        P["geometry"]["file"] = "model.inge"
        return True
    return False


def pack(P):
    """The whole project as one .cymaroom file (a zip): settings, model and results."""
    if running():
        raise UserError("Wait for the calculation to finish, then save.")
    save(P); b = io.BytesIO(); geo = (P.get("geometry") or {}).get("file") or ""
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("cymaroom.json", json.dumps({"format": "cymaroom-project-1"}))
        z.writestr("project.json", json.dumps(P, ensure_ascii=False, indent=1))
        if MODEL.fullmatch(geo) and os.path.isfile(os.path.join(DATA, geo)):
            z.write(os.path.join(DATA, geo), geo)
        for f in sorted(os.listdir(RESULTS)) if os.path.isdir(RESULTS) else []:
            if KEEP.fullmatch(f):
                z.write(os.path.join(RESULTS, f), "results/" + f)
    return b.getvalue()


def unpack(raw):
    """Opens a .cymaroom file. Everything is checked before the open project is replaced."""
    if running():
        raise UserError("Wait for the calculation to finish, then open the project.")
    try:
        z = zipfile.ZipFile(io.BytesIO(raw)); names = set(z.namelist())
        head = "cymaroom.json" if "cymaroom.json" in names else "kymaproj.json"      # .kymaproj: before 0.12
        if json.loads(z.read(head)).get("format") not in ("cymaroom-project-1", "kymaproj-1"):
            raise UserError("This project was saved by a newer version of CymaRoom.")
        if sum(i.file_size for i in z.infolist()) > 2_000_000_000:
            raise UserError("The project file is too large.")
        P = json.loads(z.read("project.json"))
        if not all(isinstance(P.get(k), dict) and P[k] for k in ("materials", "surfaces", "sources", "receivers")) or len(P.get("dimensions", [])) != 3:
            raise UserError("The project file is not complete.")
        inside = OLD_MODEL if modern(P) else None
        geo = (P.get("geometry") or {}).get("file") or ""; inside = inside or geo
        if geo and not (MODEL.fullmatch(geo) and inside in names):
            raise UserError("The model is missing from the project file.")
        model = z.read(inside) if geo else None
        res = {n[8:]: z.read(n) for n in names if n.startswith("results/") and KEEP.fullmatch(n[8:])}
    except (zipfile.BadZipFile, KeyError, ValueError, AttributeError, TypeError) as e:
        raise e if isinstance(e, UserError) else UserError("This is not a CymaRoom project file (.cymaroom).")
    if geo:
        with open(os.path.join(DATA, geo), "wb") as f:
            f.write(model)
    os.makedirs(RESULTS, exist_ok=True)
    for f in os.listdir(RESULTS):
        if KEEP.fullmatch(f):
            os.remove(os.path.join(RESULTS, f))
    for n, b in res.items():
        with open(os.path.join(RESULTS, n), "wb") as f:
            f.write(b)
    save(P); job.update(log="", kind="open"); version[0] += 1


def info(unit, up, name):
    if not re.fullmatch(r"model\.(obj|dae|stl|inge)", name):
        raise UserError("Accepted files: OBJ, DAE, STL")
    m = Model(os.path.join(DATA, name), unit, up); r = lambda x: [round(float(q), 3) for q in x]
    return {"file": name, "names": m.names, "area": r(m.area), "size": r(m.size), "shift": r(m.shift),
            "unit_found": m.unit_found, "edges": [r(e) for e in m.edges()],
            "faces": [{"key": f["key"], "name": f["name"], "n": r(f["normal"]), "d": round(f["d"], 3), "area": round(f["area"], 2), "side": maps.toward(f, m.tri),
                       "lines": [r(e) for e in maps.outline(f["tri"])]} for f in maps.faces(m.tri, m.nrm, m.mat, m.names)[:400]]}


OWN = os.path.dirname(lib.user_library_path()); LOGO = os.path.join(OWN, "logo.png"); SENDER = os.path.join(OWN, "report.json")
making = threading.Lock()


def sender():
    """Author, company and logo are remembered for every project of this user."""
    try:
        with open(SENDER, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def chosen(q):
    """Which maps go in the report: names of surfaces and sources, and "parameter|octave" pairs. None: a standard choice."""
    if not isinstance(q, dict):
        return None
    return {k: [str(x) for x in q[k]] if isinstance(q.get(k), list) else [] for k in ("surfaces", "sources", "cells")}


def report(data):
    """Makes the PDF from the last completed calculation. Returns its file name."""
    from cymaroom import report as pdf
    src = os.path.join(RESULTS, "results.json")
    if running():
        raise UserError("Wait for the calculation to finish.")
    if not os.path.exists(src):
        raise UserError("There are no results for a report. Press Calculate first (results of older versions must be calculated again).")
    info = {k: str(data.get(k) or "").strip() for k in ("title", "project", "client", "location", "author", "company", "reference", "revision", "date", "comments")}
    info["curves"] = bool(data.get("curves", True)); info["maps"] = bool(data.get("maps", True)); info["mapsel"] = chosen(data.get("mapsel")); info["target"] = data.get("target") if isinstance(data.get("target"), (int, float)) and data["target"] > 0 else None
    os.makedirs(OWN, exist_ok=True)
    if data.get("logo_data"):
        try:
            from PIL import Image as Picture
            im = Picture.open(io.BytesIO(base64.b64decode(data["logo_data"]))); im.thumbnail((1200, 1200)); im.convert("RGBA").save(LOGO)
        except Exception:
            raise UserError("The logo cannot be read. Use a PNG or JPG file.")
    elif data.get("logo_remove") and os.path.exists(LOGO):
        os.remove(LOGO)
    with open(SENDER, "w", encoding="utf-8") as f:
        json.dump({k: info[k] for k in ("author", "company")}, f, ensure_ascii=False)
    with open(PROJECT, encoding="utf-8") as f:
        P = json.load(f)
    P["report"] = info; save(P)
    name = re.sub(r'[^\w .\-]+', " ", "Acoustic report" + (" - " + info["project"] if info["project"] else "")); name = " ".join(name.split())[:100].rstrip(". ") + ".pdf"
    with making, open(src, encoding="utf-8") as f:
        dst = os.path.join(RESULTS, name); d = json.load(f); there = os.path.join(RESULTS, "maps.json")
        if info["maps"] and os.path.exists(there):
            with open(there, encoding="utf-8") as g:
                d["maps"] = json.load(g)
        pdf.make(d, info, dst, LOGO if os.path.exists(LOGO) else None)
    job["pdf"] = dst
    return name


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, kind="application/json; charset=utf-8", code=200):
        body = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store"); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def local(self):
        window["idle"] = 0
        return self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self.local():
            return self.send("{}", code=403)
        path = self.path.split("?")[0]
        if path == "/":
            return self.send(open(os.path.join(HERE, "ui.html"), "rb").read(), "text/html; charset=utf-8")
        if path == "/icon.png":
            return self.send(open(os.path.join(HERE, "packaging", "icon.png"), "rb").read(), "image/png")
        if path == "/project":
            return self.send(open(PROJECT, "rb").read())
        if path == "/whoami":
            return self.send(json.dumps({"app": "cymaroom", "version": VERSION, "copyright": COPYRIGHT, "folder": FOLDER, "window": window["own"]}, ensure_ascii=False))
        if path == "/status":
            return self.send(json.dumps({"running": running(), "log": job["log"], "kind": job["kind"], "version": version[0]}))
        if path == "/library":
            return self.send(json.dumps({"items": [lib.resolve(m) for m in lib.library()], "categories": lib.CATEGORIES,
                                         "params": lib.PARAMS}, ensure_ascii=False))
        if path == "/results":
            f = sorted(os.listdir(RESULTS)) if os.path.isdir(RESULTS) else []
            c = os.path.join(RESULTS, "parameters.csv")
            t = open(c, encoding="utf-8-sig").read() if os.path.exists(c) else ""
            try:
                date = json.load(open(os.path.join(RESULTS, "results.json"), encoding="utf-8")).get("date", "")
            except (OSError, ValueError):
                date = ""
            return self.send(json.dumps({"date": date, "csv": t, "images": [x for x in f if x.endswith(".png")], "maps": "maps.json" in f}))
        if path == "/logo":
            return self.send(open(LOGO, "rb").read(), "image/png") if os.path.exists(LOGO) else self.send("{}", code=404)
        if path == "/reportdefaults":
            return self.send(json.dumps(dict(sender(), logo=os.path.exists(LOGO)), ensure_ascii=False))
        if path == "/report.pdf" and job.get("pdf") and os.path.isfile(job["pdf"]):
            return self.send(open(job["pdf"], "rb").read(), "application/pdf")
        m = re.fullmatch(r"/file/([\w.\-]+)", path)
        if m and os.path.isfile(os.path.join(RESULTS, m[1])):
            return self.send(open(os.path.join(RESULTS, m[1]), "rb").read(),
                             "image/png" if m[1].endswith(".png") else "application/json; charset=utf-8" if m[1].endswith(".json") else "text/csv; charset=utf-8")
        self.send("{}", code=404)

    def do_POST(self):
        if self.path == "/show" and self.local() and self.headers.get("X-CymaRoom") == "1":
            show(f"http://127.0.0.1:{PORT}", self.rfile.read(int(self.headers.get("Content-Length", 0))) == b"report"); return self.send("{}")
        if self.path == "/open" and self.local() and self.headers.get("X-CymaRoom") == "1":
            try:
                unpack(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                return self.send(json.dumps({"version": version[0]}))
            except UserError as e:
                return self.send(json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                traceback.print_exc()
                return self.send(json.dumps({"error": f"The project could not be opened ({type(e).__name__}: {e})"}, ensure_ascii=False))
        if not self.local() or self.headers.get("Content-Type") != "application/json":
            return self.send("{}", code=403)
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path == "/alpha":
            e = lib.check(data)
            if e:
                return self.send(json.dumps({"error": e}, ensure_ascii=False))
            f0 = lib.resonance(data["model"], data["params"])
            return self.send(json.dumps({"alpha": lib.resolve(data).get("alpha"), "f0": f0 and round(f0)}))
        if self.path == "/save":
            try:
                return self.send(pack(data), "application/octet-stream")
            except UserError as e:
                return self.send(json.dumps({"error": str(e)}, ensure_ascii=False), code=400)
            except Exception as e:
                traceback.print_exc()
                return self.send(json.dumps({"error": f"The project could not be saved ({type(e).__name__}: {e})"}, ensure_ascii=False), code=400)
        if self.path == "/report":
            try:
                return self.send(json.dumps({"file": report(data)}, ensure_ascii=False))
            except UserError as e:
                return self.send(json.dumps({"error": str(e)}, ensure_ascii=False))
            except ImportError:
                return self.send('{"error": "The PDF library is missing. Close CymaRoom and open start.bat again, with internet access."}')
            except PermissionError:
                return self.send('{"error": "The report file is open in another program. Close it and try again."}')
            except Exception as e:
                traceback.print_exc()
                return self.send(json.dumps({"error": f"The report could not be made ({type(e).__name__}: {e})"}, ensure_ascii=False))
        if self.path == "/ingest":
            try:
                if running():
                    raise UserError("CymaRoom is calculating. Send again when it has finished.")
                if os.path.exists(INGE):
                    ingest()
                return self.send("{}")
            except Exception as e:
                return self.send(json.dumps({"error": f"CymaRoom could not read the model: {e}"}, ensure_ascii=False))
        if self.path == "/model":
            try:
                name = data.get("file", "")
                if "data" in data:
                    ext = os.path.splitext(data["name"])[1].lower()
                    if ext not in (".obj", ".dae", ".stl"):
                        raise UserError("Accepted files: OBJ, DAE, STL. SKP files must be exported first.")
                    name = "model" + ext
                    with open(os.path.join(DATA, name), "wb") as f:
                        f.write(base64.b64decode(data["data"]))
                return self.send(json.dumps(info(data.get("unit", "auto"), data.get("up", "auto"), name), ensure_ascii=False))
            except Exception as e:
                msg = str(e) if isinstance(e, UserError) else f"The file cannot be read ({type(e).__name__})"
                return self.send(json.dumps({"error": msg}, ensure_ascii=False), code=400)
        if self.path == "/stop":
            if running():
                job["proc"].terminate(); job["log"] += "\nStopped by the user.\n"
            return self.send("{}")
        if self.path in ("/check", "/run"):
            if running():
                return self.send('{"error": "A calculation is already running."}', code=409)
            save(data)
            cmd = [os.path.join(FOLDER, "CymaRoomCalc" + (".exe" if os.name == "nt" else "")), "--calculate"] if FROZEN else [sys.executable, "-u", os.path.join(HERE, "run.py")]
            cmd += [PROJECT] + (["--check"] if self.path == "/check" else [])
            job.update(log="", kind=self.path[1:])
            job["proc"] = subprocess.Popen(cmd, cwd=DATA, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           text=True, encoding="utf-8", errors="replace")
            threading.Thread(target=pump, args=(job["proc"],), daemon=True).start()
            return self.send("{}")
        self.send("{}", code=404)


def edge():
    """Microsoft Edge, part of Windows: shows a page in a window without tabs or address bar."""
    for v in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        p = os.path.join(os.environ.get(v, ""), "Microsoft", "Edge", "Application", "msedge.exe")
        if os.path.isfile(p):
            return p


def show(url, report=False):
    """Opens CymaRoom: its own window when installed, otherwise the browser. Returns the process of the window."""
    if os.environ.get("CYMAROOM_NOBROWSER"):
        return None
    url += "/#report" if report else "/"; app = edge() if FROZEN else None
    if app:
        try:
            return subprocess.Popen([app, "--app=" + url, "--user-data-dir=" + os.path.join(DATA, "window"), "--window-size=1320,900",
                                     "--no-first-run", "--no-default-browser-check", "--disable-background-mode", "--disable-features=msEdgeSyncConsent"])
        except OSError:
            pass
    webbrowser.open(url)


def quit_with(srv, proc):
    """Installed program: there is no console window to close, so it ends with its window. In a browser, 10 minutes after the last page."""
    if proc:
        window["own"] = True; t = time.monotonic(); proc.wait()
        if time.monotonic() - t > 5:
            return srv.shutdown()
        window["own"] = False                               # handed over to an Edge that was already open
    while window["idle"] < 20 or running():
        time.sleep(30); window["idle"] += 1
    srv.shutdown()


class Server(ThreadingHTTPServer):
    """Never shares its address. Windows would otherwise let two copies of CymaRoom use the same one."""
    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def busy(port):
    with socket.socket() as s:
        s.settimeout(.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def start():
    """The first free address from 8765 on: an older CymaRoom may still be running."""
    global PORT
    first = PORT
    for p in range(first, first + 30):
        if not busy(p):
            try:
                srv = Server(("127.0.0.1", p), H)
            except OSError:
                continue
            if p != first:
                print(f"Another program, probably an older version (CymaRoom or Kyma), is using address {first}. This one uses {p}.")
            PORT = p
            return srv
    sys.exit("No free address was found. Restart the computer and try again.")


def reuse():
    """If CymaRoom already runs from this folder, hands it any new model and shows it. True when done."""
    try:
        port = int(open(PORT_FILE).read()); url = f"http://127.0.0.1:{port}"
        ask = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        w = json.loads(ask.open(url + "/whoami", timeout=3).read())
        if w.get("version") != VERSION or os.path.normcase(w.get("folder", "")) != os.path.normcase(FOLDER):
            return False
        ask.open(urllib.request.Request(url + "/ingest", b"{}", {"Content-Type": "application/json"}), timeout=60).read()
    except (OSError, ValueError):
        return False
    print(f"CymaRoom {VERSION} is already running: {url}")
    show(url)
    return True


def update_plugin(install=False):
    """Keeps the IngeTrazo plugin in step with this program. Installs it only when asked, never goes back to an older one."""
    base = os.environ.get("APPDATA")
    dst = os.path.join(base, "ingetrazo", "plugins", "cymaroom") if base else ""
    before = os.path.join(os.path.dirname(dst), "kyma_acoustics") if base else ""          # its folder before 0.12
    if base and install and not os.path.isfile(os.path.join(dst, "__init__.py")):
        os.makedirs(dst, exist_ok=True)
        with open(os.path.join(dst, "__init__.py"), "w", encoding="utf-8") as f:
            f.write('__version__ = "0.0"\n')
    if base and os.path.isfile(os.path.join(before, "__init__.py")):
        try:
            os.makedirs(dst, exist_ok=True)
            if not os.path.isfile(os.path.join(dst, "__init__.py")):
                with open(os.path.join(dst, "__init__.py"), "w", encoding="utf-8") as f:
                    f.write('__version__ = "0.0"\n')
            for f in os.listdir(before):                     # IngeTrazo would load both
                if f.endswith(".py") or f in ("kyma_path.txt", "kyma_errors.log"):
                    os.remove(os.path.join(before, f))
            shutil.rmtree(os.path.join(before, "__pycache__"), ignore_errors=True)
            if not os.listdir(before):
                os.rmdir(before)
        except OSError as e:
            print("The old plugin was not removed:", e)
    if not os.path.isfile(os.path.join(dst, "__init__.py")):
        return
    try:
        number = lambda t: tuple(int(x) for x in re.search(r'__version__ = "([\d.]+)"', t)[1].split("."))
        src = os.path.join(HERE, "ingetrazo", "cymaroom"); read = lambda p: open(p, encoding="utf-8-sig").read()
        new, old = number(read(os.path.join(src, "__init__.py"))), number(read(os.path.join(dst, "__init__.py")))
        link = os.path.join(dst, "cymaroom_path.txt"); there = read(link).strip() if os.path.exists(link) else ""
        if new < old or (new == old and os.path.normcase(there) == os.path.normcase(FOLDER)):
            return
        for f in os.listdir(src):
            if f.endswith(".py"):
                shutil.copy(os.path.join(src, f), dst)
        with open(link, "w", encoding="utf-8") as f:
            f.write(FOLDER)
        print("The IngeTrazo plugin was updated. Restart IngeTrazo if it is open.")
    except (OSError, TypeError, ValueError) as e:
        print("The IngeTrazo plugin was not updated:", e)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--calculate"]:                    # CymaRoomCalc.exe
        import run
        run.main(sys.argv[2], "--check" in sys.argv); sys.exit()
    if sys.stdout is None or sys.stderr is None:            # CymaRoom.exe has no console
        sys.stdout = sys.stderr = open(os.path.join(DATA, "cymaroom.log"), "w", encoding="utf-8", buffering=1)
    if sys.argv[1:2] == ["--install-plugin"]:
        update_plugin(install=True); sys.exit()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if reuse():
        sys.exit()
    if not os.path.exists(PROJECT):
        shutil.copy(os.path.join(HERE, "example.json"), PROJECT)
    with open(PROJECT, encoding="utf-8") as f:
        P0 = json.load(f)
    if modern(P0) and os.path.isfile(os.path.join(DATA, OLD_MODEL)):
        os.replace(os.path.join(DATA, OLD_MODEL), os.path.join(DATA, "model.inge")); save(P0)
    if os.path.exists(INGE):
        try:
            ingest()
        except Exception as e:
            print("The model from IngeTrazo could not be read:", e)
    update_plugin()
    srv = start(); url = f"http://127.0.0.1:{PORT}"
    with open(PORT_FILE, "w") as f:
        f.write(str(PORT))
    print(f"CymaRoom {VERSION}: {url}\n{COPYRIGHT}" + ("" if FROZEN else "\nClose this window to quit."), flush=True)
    proc = show(url)
    if FROZEN and not os.environ.get("CYMAROOM_NOBROWSER"):
        threading.Thread(target=quit_with, args=(srv, proc), daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if running():
            job["proc"].terminate()
        if os.path.exists(PORT_FILE):
            os.remove(PORT_FILE)
