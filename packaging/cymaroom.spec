# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
# pyinstaller packaging/cymaroom.spec  ->  dist/CymaRoom, a folder that needs no Python
import importlib.metadata, os, re, sys
ROOT = os.path.dirname(SPECPATH)
VERSION = re.search(r'VERSION = "([\d.]+)"', open(os.path.join(ROOT, "cymaroom", "__init__.py"), encoding="utf-8").read())[1]
WIN = sys.platform == "win32"
inside = lambda f, to: (os.path.join(ROOT, f), to)
datas = [inside("ui.html", "."), inside("example.json", "."), inside("LICENSE", "."), inside("packaging/icon.png", "packaging"), inside("ingetrazo/cymaroom/*.py", "ingetrazo/cymaroom")]


def licences():
    """The licence texts of every library that travels with the program."""
    out = []
    for name in ("numpy", "scipy", "numba", "llvmlite", "matplotlib", "reportlab", "pillow", "contourpy", "cycler", "fonttools", "kiwisolver", "packaging", "pyparsing", "python-dateutil", "six", "charset-normalizer"):
        try:
            files = importlib.metadata.files(name) or []
        except importlib.metadata.PackageNotFoundError:
            continue
        out += [(str(f.locate()), "licences/" + name) for f in files if re.search(r"licen[cs]e|copying|notice", f.name, re.I) and not f.name.endswith((".py", ".pyc")) and os.path.isfile(f.locate())]
    return out


a = Analysis([os.path.join(ROOT, "app.py")], pathex=[ROOT], datas=datas + licences(),
             hiddenimports=["run", "cymaroom.report", "colorsys", "PIL.Image", "PIL.PngImagePlugin", "PIL.JpegImagePlugin",
                            "numba.np.ufunc.workqueue", "numba.np.ufunc.omppool"],
             excludes=["tkinter", "PySide6", "PyQt5", "PyQt6", "IPython", "pytest", "sphinx"])
pyz = PYZ(a.pure)
version = None
if WIN:
    from PyInstaller.utils.win32.versioninfo import FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo
    n = tuple(int(x) for x in VERSION.split(".")) + (0,)
    version = VSVersionInfo(ffi=FixedFileInfo(filevers=n, prodvers=n), kids=[
        StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in {
            "CompanyName": "Acoustic.gr - P. Karampatzakis", "FileDescription": "CymaRoom room acoustics", "ProductName": "CymaRoom", "ProductVersion": VERSION,
            "FileVersion": VERSION, "LegalCopyright": "© 2026 Acoustic.gr - P. Karampatzakis. GPL-3.0-or-later"}.items()])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])])])
common = dict(exclude_binaries=True, icon=os.path.join(SPECPATH, "icon.ico") if WIN else None, version=version, upx=False)
main = EXE(pyz, a.scripts, name="CymaRoom", console=False, **common)
calc = EXE(pyz, a.scripts, name="CymaRoomCalc", console=True, **common)      # the calculation; its output is read by the window
COLLECT(main, calc, a.binaries, a.datas, name="CymaRoom", upx=False)
