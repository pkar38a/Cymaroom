# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""Links materials to the IngeTrazo model and exports to CymaRoom."""
import copy

from core.group import Group
from core.history import Command, CompoundCommand, RestampMaterialCommand, SetFaceMaterialTagCommand, SetPluginDataCommand
from core.materials import Material
from core.mesh import Face

from . import acoustics as A

UNPAINTED = "No material"


def data(app):
    d = app.document_data(default=None)
    if d is None:                                          # drawings painted before 0.12, when the plugin had another name
        d = copy.deepcopy((getattr(app.scene, "plugin_data", None) or {}).get("kyma_acoustics")) or {}
    d.setdefault("materials", {})
    return d


def run(app, cmds):
    vp = app.viewport
    vp.history.execute(cmds[0] if len(cmds) == 1 else CompoundCommand(cmds))
    vp.notify_scene_changed(); vp.update()


def paint_of(name, m):
    return Material(name, color=A.color(m))


class PaintFaces(Command):
    """Paints faces on BOTH sides: from inside a room one sees their back.

    Works on the face attributes directly, because IngeTrazo's own commands differ between versions."""
    KEYS = ("color", "texture", "opacity", "mat", "back")

    def __init__(self, faces, mat, meshes=()):
        self.faces, self.mat, self.meshes, self.old = list(faces), mat, list(meshes), None

    def _done(self, scene):
        for m in self.meshes:
            m._mut_serial = getattr(m, "_mut_serial", 0) + 1; m._chunk_dirty = m._attrs_dirty = True
        try:
            from core.history import _dirty_group_chunks
            _dirty_group_chunks(scene)
        except ImportError:
            pass
        scene.version += 1

    def do(self, scene):
        if self.old is None:
            self.old = [{k: f.attrs[k] for k in self.KEYS if k in f.attrs} for f in self.faces]
        for f in self.faces:
            if self.mat is None:                           # back to an unpainted face
                for k in self.KEYS:
                    f.attrs.pop(k, None)
                continue
            f.attrs.pop("texture", None); f.attrs.pop("opacity", None)
            f.attrs["color"] = list(self.mat.color); f.attrs["mat"] = self.mat.name; f.attrs["back"] = True
        self._done(scene)

    def undo(self, scene):
        for f, old in zip(self.faces, self.old or []):
            for k in self.KEYS:
                f.attrs.pop(k, None)
            f.attrs.update(old)
        self._done(scene)


class Forget(Command):
    """Takes a material off the groups that wear it as a whole, and out of the model's material list."""
    def __init__(self, name, groups):
        self.name, self.groups, self.old, self.entry = name, list(groups), None, None

    def do(self, scene):
        self.old = [g.material for g in self.groups]; self.entry = scene.materials.pop(self.name, None)
        for g in self.groups:
            g.material = None
        scene.version += 1

    def undo(self, scene):
        for g, m in zip(self.groups, self.old):
            g.material = m
        if self.entry is not None:
            scene.materials[self.name] = self.entry
        scene.version += 1


def define(app, position, m):
    """(name, paint, commands) so that "Position - Material" exists in the model, in its colour.

    If it exists with other parameters, the model's own are kept."""
    d = data(app); name = f"{position} - {m['name']}"; mat = paint_of(name, m); old = app.scene.materials.get(name)
    if name in d["materials"] and old is not None:
        if tuple(old.color or ()) == mat.color and old.opacity is None:
            return name, old, []
        return name, mat, [RestampMaterialCommand(name, mat)]
    q = A.resolve(m); q["position"] = position; d["materials"][name] = q
    return name, mat, [SetFaceMaterialTagCommand([], name, mat), SetPluginDataCommand(app.key, d)]


def group_meshes(groups):
    from core.group import iter_placements
    out = {}
    for g in groups:
        for p, _m in iter_placements(g):
            if not getattr(p, "billboard", False):
                out[id(p.mesh)] = p.mesh
    return list(out.values())


def assign(app, position, m, faces, meshes=()):
    """Gives the material to ``faces``, over anything they had. ``meshes``: closed groups' meshes among them."""
    name, mat, cmds = define(app, position, m)
    run(app, cmds + [PaintFaces(faces, mat, meshes)])
    return name


def apply(app, position, m):
    """Paints the selection, faces inside selected groups included. One undo step. Returns the number of faces."""
    sel = list(app.scene.selection); faces = [e for e in sel if isinstance(e, Face)]
    meshes = group_meshes([e for e in sel if isinstance(e, Group)])
    faces += [f for q in meshes for f in q.faces]
    if faces:
        assign(app, position, m, faces, meshes)
    return len(faces)


def bucket_tool(app, current, painted, off, failed):
    """Click a face and it takes the material chosen in the panel AT THAT MOMENT, also inside closed groups."""
    from PySide6.QtCore import Qt
    from tools.paint import PaintTool

    class AcousticBucket(PaintTool):
        name = "Acoustic bucket"
        shortcut = None
        description = "Click surfaces to give them the acoustic material chosen in the panel."

        def on_hover(self, ctx):
            vp = ctx.viewport; x, y = ctx.screen.x(), ctx.screen.y()
            try:
                vp.set_hover(*vp.pick_face_placement(x, y))
            except (AttributeError, TypeError):            # before 0.6
                vp.set_hover(vp.pick_face_any(x, y)[0])

        def on_deactivate(self, viewport):
            super().on_deactivate(viewport); off()

        def on_click(self, ctx):
            try:
                self.give(ctx)
            except Exception as e:
                failed(e)

        def give(self, ctx):
            vp = ctx.viewport; face, group = vp.pick_face_any(ctx.screen.x(), ctx.screen.y())
            if face is None:
                return painted(0, "")
            position, m = current()
            if m is None:
                return painted(0, "")
            picked = [e for e in vp.scene.selection if isinstance(e, Face)]
            mesh = vp.scene.mesh; inside = []
            if group is not None:
                inside = [q for q in group_meshes([group]) if any(f is face for f in q.faces)]
                mesh = inside[0] if inside else mesh
            faces = picked if any(f is face for f in picked) else list(mesh.surface_of(face)) or [face]
            painted(len(faces), assign(app, position, m, faces, inside))
    return AcousticBucket()


def wearers(app, name):
    """(faces, closed groups' meshes among them, groups that wear it as a whole) for a row of the table."""
    from core.group import iter_placements
    sc = app.scene; known = data(app)["materials"]; faces, meshes, whole, seen = [], [], [], set()
    for m in [sc.loose_mesh, sc.mesh] + group_meshes(sc.groups):
        if id(m) in seen:
            continue
        seen.add(id(m)); hit = [f for f in m.faces if acoustic_name(f, f.attrs, known) == name]
        faces += hit
        if hit and m is not sc.loose_mesh:
            meshes.append(m)
    have = {id(f) for f in faces}
    for g in sc.groups:
        for p, _m in iter_placements(g):
            if (getattr(p, "material", None) or {}).get("mat") == name and not any(p is q for q in whole):
                whole.append(p)
                for q in group_meshes([p]):
                    hit = [f for f in q.faces if id(f) not in have and not f.attrs.get("color") and not f.attrs.get("texture")]
                    have.update(map(id, hit)); faces += hit
                    if hit and not any(q is m for m in meshes):
                        meshes.append(q)
    return faces, meshes, whole


def replace(app, name, position, m):
    """Every face that wears ``name`` takes another material. One undo step. Returns (faces, new name)."""
    faces, meshes, whole = wearers(app, name); new, mat, cmds = define(app, position, m)
    if new == name or not faces:
        return 0, new
    d = data(app)
    for c in cmds:                                         # the definition being added, without the old one
        if isinstance(c, SetPluginDataCommand):
            d["materials"][new] = A.resolve(m); d["materials"][new]["position"] = position
    d["materials"].pop(name, None); cmds = [c for c in cmds if not isinstance(c, SetPluginDataCommand)]
    run(app, cmds + [PaintFaces(faces, mat, meshes), Forget(name, whole), SetPluginDataCommand(app.key, d)])
    return len(faces), new


def remove(app, name):
    """Takes the material off all its faces, which become empty, and out of the model. One undo step."""
    faces, meshes, whole = wearers(app, name); d = data(app); d["materials"].pop(name, None)
    run(app, [PaintFaces(faces, None, meshes), Forget(name, whole), SetPluginDataCommand(app.key, d)])
    return len(faces)


def update(app, name, m):
    """New parameters for a model material. They apply to every face that wears it."""
    d = data(app); d["materials"][name] = A.resolve(m)
    run(app, [SetPluginDataCommand(app.key, d)])


def rename(app, old, new):
    d = data(app)
    if not new or new == old or new in d["materials"] or new in app.scene.materials:
        return False
    faces, meshes, whole = wearers(app, old)
    d["materials"] = {new if k == old else k: v for k, v in d["materials"].items()}
    mat = paint_of(new, d["materials"][new])
    run(app, [SetFaceMaterialTagCommand([], new, mat), PaintFaces(faces, mat, meshes), Forget(old, whole), SetPluginDataCommand(app.key, d)])
    return True


def acoustic_name(face, shown, known):
    """The material of a face: an acoustic one on either of its sides, else what it shows."""
    own = face.attrs or {}; back = own.get("back")
    for a in (own, back if isinstance(back, dict) else {}, shown or {}):
        if a.get("mat") in known:
            return a["mat"]
    back = (shown or {}).get("back")
    return (shown or {}).get("mat") or (back.get("mat") if isinstance(back, dict) else None) or UNPAINTED


def triangles(app):
    """[(material name, 9 coordinates in m)] for everything visible in the model."""
    from formats import meshexport as X
    known = data(app)["materials"]; cut = getattr(X, "export_triangles", None) or (lambda f: f.triangulate())
    if hasattr(X, "world_faces_painted"):
        faces = X.world_faces_painted(app.scene)
    else:                                                  # before 0.5.10
        faces = ((f, f.attrs) for f in X.world_faces(app.scene))
    for face, attrs in faces:
        name = acoustic_name(face, attrs, known)
        for tri in cut(face):
            yield name, [round(float(c), 6) for p in tri for c in (p.x(), p.y(), p.z())]


def measure(app):
    """({name: m2}, triangles of the faces without an acoustic material)."""
    known = data(app)["materials"]; out, empty = {}, []
    for n, t in triangles(app):
        a = [t[3 + i] - t[i] for i in range(3)]; b = [t[6 + i] - t[i] for i in range(3)]
        c = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
        size = sum(x * x for x in c) ** .5; out[n] = out.get(n, 0) + .5 * size
        if n not in known and size > 0:
            empty.append((t, [x / size for x in c]))
    return out, empty


def select(app, names):
    """Selects the faces (or closed groups holding faces) that wear one of ``names``. Returns (faces, groups)."""
    known = data(app)["materials"]; sc = app.scene; vp = app.viewport; faces, groups = [], []
    for f in sc.mesh.faces:
        if acoustic_name(f, f.attrs, known) in names:
            faces.append(f)
    if sc.mesh is sc.loose_mesh:
        for g in sc.groups:
            worn = getattr(g, "material", None)
            if any(acoustic_name(f, f.attrs if f.attrs.get("color") or f.attrs.get("texture") else worn or f.attrs, known) in names
                   for q in group_meshes([g]) for f in q.faces):
                groups.append(g)
    vp.clear_selection() if hasattr(vp, "clear_selection") else sc.selection.clear()
    for e in faces + groups:
        sc.selection.add(e) if hasattr(sc.selection, "add") else sc.selection.append(e)
    if hasattr(sc, "selection_version"):
        sc.selection_version += 1
    vp.update()
    return len(faces), len(groups)


def recolour(app):
    """Gives every acoustic material its present colour, on both sides of its faces. Returns how many faces."""
    from core.group import iter_placements
    known = data(app)["materials"]; faces = {}; touched = []
    inner = group_meshes(app.scene.groups)
    for m in [app.scene.loose_mesh] + [q for q in inner if q is not app.scene.loose_mesh]:
        hit = False
        for f in m.faces:
            b = f.attrs.get("back"); n = f.attrs.get("mat")
            if n not in known:
                n = b.get("mat") if isinstance(b, dict) else None
            if n in known:
                faces.setdefault(n, []).append(f); hit = True
        if hit and m is not app.scene.loose_mesh:
            touched.append(m)
    cmds = []
    for n, fs in faces.items():
        mat = paint_of(n, known[n]); cmds += [RestampMaterialCommand(n, mat), PaintFaces(fs, mat, touched)]
    if cmds:
        run(app, cmds)
    return sum(map(len, faces.values()))


def export(app):
    names, tris, mats = [], [], []
    for n, t in triangles(app):
        if n not in names:
            names.append(n)
        tris.append(t); mats.append(names.index(n))
    known = data(app)["materials"]
    return {"format": "cymaroom-1", "names": names, "triangles": tris, "tri_mat": mats,
            "materials": {n: A.resolve(known[n]) for n in names if n in known}}
