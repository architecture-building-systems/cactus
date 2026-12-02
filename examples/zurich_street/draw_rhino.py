"""Draw the Zurich street example in Rhino 8 (Python 3 inside Rhino).

    import sys; sys.path.append(".../cactus/examples/zurich_street")
    import draw_rhino
    draw_rhino.draw(Rhino.RhinoDoc.ActiveDoc, "OUT/geometry.json", "OUT/modules.json")

Context boxes go on layer ``CACTUS zurich_street::context``, modules on
``CACTUS zurich_street::modules`` coloured by annual energy per module (from
``modules.json``, written by ``run.py``) when given. Existing objects on those
layers are replaced; nothing else in the document is touched.
"""

import json

import Rhino
import System

ROOT = "CACTUS zurich_street"


def _layer(doc, path, colour):
    index = doc.Layers.FindByFullPath(path, -1)
    if index < 0:
        parent = None
        name = path
        if "::" in path:
            parent_path, name = path.rsplit("::", 1)
            parent = doc.Layers[_layer(doc, parent_path, colour)]
        layer = Rhino.DocObjects.Layer()
        layer.Name = name
        layer.Color = colour
        if parent is not None:
            layer.ParentLayerId = parent.Id
        index = doc.Layers.Add(layer)
    return index


def _clear(doc, index):
    for obj in list(doc.Objects.FindByLayer(doc.Layers[index]) or []):
        doc.Objects.Delete(obj, True)


def _colour(t):
    """Dark blue (low) to yellow (high), t in [0, 1]."""
    stops = [(0.0, (40, 30, 90)), (0.5, (200, 60, 70)), (1.0, (250, 220, 60))]
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):  # noqa: RUF007 (Python 3.9)
        if t <= t1:
            f = 0 if t1 == t0 else (t - t0) / (t1 - t0)
            return System.Drawing.Color.FromArgb(
                *[int(a + f * (b - a)) for a, b in zip(c0, c1)]
            )
    return System.Drawing.Color.FromArgb(*stops[-1][1])


def draw(doc, geometry_path, modules_path=None, shading="shaded"):
    with open(geometry_path) as fp:
        geo = json.load(fp)
    energy = {}
    if modules_path:
        with open(modules_path) as fp:
            energy = json.load(fp).get(shading, {})
    grey = System.Drawing.Color.FromArgb(190, 190, 190)
    ctx = _layer(doc, ROOT + "::context", grey)
    mod = _layer(doc, ROOT + "::modules", System.Drawing.Color.FromArgb(30, 30, 60))
    _clear(doc, ctx)
    _clear(doc, mod)
    for b in geo["boxes"]:
        bbox = Rhino.Geometry.BoundingBox(
            Rhino.Geometry.Point3d(*b["min"]), Rhino.Geometry.Point3d(*b["max"])
        )
        attr = Rhino.DocObjects.ObjectAttributes()
        attr.LayerIndex = ctx
        attr.Name = b["name"]
        doc.Objects.AddBrep(bbox.ToBrep(), attr)
    lo = min(energy.values()) if energy else 0.0
    hi = max(energy.values()) if energy else 1.0
    for m in geo["modules"]:
        p = [Rhino.Geometry.Point3d(*c) for c in m["outline"]]
        srf = Rhino.Geometry.NurbsSurface.CreateFromCorners(p[0], p[1], p[2], p[3])
        attr = Rhino.DocObjects.ObjectAttributes()
        attr.LayerIndex = mod
        attr.Name = m["name"]
        if m["name"] in energy:
            attr.ColorSource = Rhino.DocObjects.ObjectColorSource.ColorFromObject
            attr.ObjectColor = _colour(
                (energy[m["name"]] - lo) / (hi - lo) if hi > lo else 1.0
            )
            attr.SetUserString("cactus_kwh", f"{energy[m['name']]:.2f}")
        doc.Objects.AddSurface(srf, attr)
    doc.Views.Redraw()
    return len(geo["boxes"]), len(geo["modules"]), (lo, hi)
