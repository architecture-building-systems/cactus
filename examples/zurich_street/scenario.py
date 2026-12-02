"""Worked example: a Zurich street canyon (geometry, modules, wirings, Radiance scene).

A 5-storey block (24 x 12 x 15 m) faces south onto a 15 m wide street. Across
the street stands a 7-storey block (21 m). The south facade has balconies
(slab and solid parapet) on floors 1 to 4. PV:

* Facade: one row of modules in the spandrel band of floors 1 to 4, 24 modules
  per floor (two strings of 12). The balcony parapets stand in front of part
  of each row.
* Roof: a 10 degree south-tilted field of 4 rows x 12 modules (four strings).

144 TeraSlate modules (24 cells each, 3456 cells), 12 strings of 12.

Assumptions: module 0.875 x 0.665 m (landscape, 6 rows x 4 columns of G12
half cells); facade modules 2 cm in front of the wall; reflectances: walls
0.35, ground 0.2, balconies 0.5, modules 0.05.

Run ``python scenario.py OUT`` to write ``scene.rad``, ``geometry.json`` and
one layout per wiring into OUT. Coordinates: x east, y north, z up (m).
"""

import json
import sys
import warnings
from pathlib import Path

import numpy as np

from cactus.devices import library_module_type
from cactus.layout import ModuleSpec, Site, write_layout
from cactus.panelizer import ModuleGeometry, Surface, make_layout, modules_for, panelize
from cactus.topology import Converter, Parallel, Series, Topology
from cactus.topology.build import string_inverters

ZURICH = Site(47.4797, 8.5358, 427.4, "Etc/GMT-1")  # zrh.epw location and fixed offset
MODULE = library_module_type("teraslate-110")
GEOMETRY = ModuleGeometry(width=0.875, height=0.665, rows=6, cols=4)
SPEC = {MODULE.name: ModuleSpec(noct=47.0, area=0.875 * 0.665)}
GAP = 0.02

INVERTER_EFFICIENCY = 0.97
OPTIMISER_EFFICIENCY = 0.985
INVERTER_WINDOW = (
    100.0,
    500.0,
)  # V; a string of 12 has Vmp about 163 V, Voc about 199 V

FLOOR_HEIGHT = 3.0
BALCONY_X = (3.0, 10.5, 18.0)  # west edges, 3 m wide
BALCONY_DEPTH = 1.5


def box(name, material, x0, x1, y0, y1, z0, z1):
    return {
        "name": name,
        "material": material,
        "min": [x0, y0, z0],
        "max": [x1, y1, z1],
    }


def context():
    """Boxes of the scene that are not PV."""
    boxes = [
        box("building", "wall", 0, 24, 0, 12, 0, 15),
        box("neighbour", "wall", -10, 34, -27, -15, 0, 21),
    ]
    for floor in range(1, 5):
        z = floor * FLOOR_HEIGHT
        for k, x0 in enumerate(BALCONY_X):
            boxes.append(
                box(
                    f"slab_{floor}_{k}",
                    "balcony",
                    x0,
                    x0 + 3,
                    -BALCONY_DEPTH,
                    0,
                    z - 0.2,
                    z,
                )
            )
            boxes.append(
                box(
                    f"parapet_{floor}_{k}",
                    "balcony",
                    x0,
                    x0 + 3,
                    -BALCONY_DEPTH,
                    -BALCONY_DEPTH + 0.1,
                    z,
                    z + 1.0,
                )
            )
    return boxes


def surfaces():
    """PV surfaces: four facade bands and one roof field."""
    pitch_x = GEOMETRY.width + GAP
    facade_w = 24 * pitch_x - GAP
    out = []
    for floor in range(1, 5):
        out.append(
            Surface.vertical(
                f"F{floor}",
                ((24 - facade_w) / 2, -0.02, floor * FLOOR_HEIGHT + 0.15),
                180.0,
                facade_w,
                GEOMETRY.height,
            )
        )
    roof_w = 12 * pitch_x - GAP
    roof_h = 4 * (GEOMETRY.height + GAP) - GAP
    out.append(
        Surface.tilted("R", ((24 - roof_w) / 2, 4.0, 15.3), 180.0, 10.0, roof_w, roof_h)
    )
    return out


def placed_modules():
    placed = []
    for s in surfaces():
        placed += panelize(s, GEOMETRY, gap=GAP, prefix=f"{s.name}-")
    return placed


def string_groups(mods):
    """12 strings of 12: two per facade floor (west and east half), one per roof row."""
    groups = {}
    for m in mods:
        surface, rest = m.name.split("-", 1)
        row, col = int(rest[1:3]), int(rest[4:6])
        key = (
            f"{surface}{'W' if col < 12 else 'E'}"
            if surface.startswith("F")
            else f"R{row}"
        )
        groups.setdefault(key, []).append(m)
    return groups


def wirings(mods):
    """The three wirings compared: one central inverter, one MPPT per string, optimisers."""
    groups = string_groups(mods)
    strs = [Series(tuple(g)) for g in groups.values()]
    return {
        "central": Converter(
            "mppt",
            Parallel(tuple(strs)),
            efficiency=INVERTER_EFFICIENCY,
            window=INVERTER_WINDOW,
        ),
        "string": string_inverters(
            strs, window=INVERTER_WINDOW, efficiency=INVERTER_EFFICIENCY
        ),
        "optimisers": Converter(
            "mppt",
            Parallel(
                tuple(
                    Converter("optimiser", m, efficiency=OPTIMISER_EFFICIENCY)
                    for m in mods
                )
            ),
            efficiency=INVERTER_EFFICIENCY,
        ),
    }


MATERIALS = """void plastic wall 0 0 5 0.35 0.35 0.35 0 0
void plastic ground 0 0 5 0.2 0.2 0.2 0 0
void plastic balcony 0 0 5 0.5 0.5 0.5 0 0
void plastic module 0 0 5 0.05 0.05 0.05 0 0
"""


def _polygon(material, name, corners):
    pts = " ".join(f"{c:.4f}" for p in corners for c in p)
    return f"{material} polygon {name} 0 0 {3 * len(corners)} {pts}\n"


def box_faces(b):
    (x0, y0, z0), (x1, y1, z1) = b["min"], b["max"]
    v = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    faces = {
        "bottom": (0, 3, 2, 1),
        "top": (4, 5, 6, 7),
        "south": (0, 1, 5, 4),
        "east": (1, 2, 6, 5),
        "north": (2, 3, 7, 6),
        "west": (3, 0, 4, 7),
    }
    return {k: [v[i] for i in f] for k, f in faces.items()}


def scene_text(placed) -> str:
    out = [
        MATERIALS,
        _polygon(
            "ground", "ground", [(-60, -60, 0), (60, -60, 0), (60, 60, 0), (-60, 60, 0)]
        ),
    ]
    for b in context():
        for face, corners in box_faces(b).items():
            if face == "bottom" and b["min"][2] == 0:
                continue
            out.append(_polygon(b["material"], f"{b['name']}_{face}", corners))
    for m in (
        placed
    ):  # module outlines: four cell-grid corners pushed out to the module edge
        if not m.name.startswith("R"):
            continue  # facade modules are flush with the wall plane; the roof field stands free
        out.append(_polygon("module", m.name, module_outline(m)))
    return "".join(out)


def module_outline(m):
    """Module corners from its cell points (cell grid plus half a cell on each side)."""
    p = m.points
    x = p[GEOMETRY.rows] - p[0]  # one column to the right
    y = p[1] - p[0]  # one row up
    o = p[0] - 0.5 * x - 0.5 * y
    w, h = GEOMETRY.cols * x, GEOMETRY.rows * y
    return [tuple(o), tuple(o + w), tuple(o + w + h), tuple(o + h)]


def main(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    placed = placed_modules()
    mods = modules_for(placed, MODULE.name, MODULE.n_cells)
    for name, root in wirings(mods).items():
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            topo = Topology((MODULE,), root)
        for w in caught:
            print(f"{name}: warning: {w.message}")
        write_layout(
            make_layout(placed, topo, site=ZURICH, specs=SPEC),
            out / f"layout_{name}.json",
        )
    (out / "scene.rad").write_text(scene_text(placed))
    geometry = {
        "boxes": context(),
        "modules": [
            {
                "name": m.name,
                "surface": m.surface,
                "outline": np.round(module_outline(m), 4).tolist(),
            }
            for m in placed
        ],
        "strings": {k: [m.name for m in g] for k, g in string_groups(mods).items()},
    }
    (out / "geometry.json").write_text(json.dumps(geometry, indent=1))
    print(
        f"{len(placed)} modules, {len(placed) * MODULE.n_cells} cells, {len(geometry['strings'])} strings -> {out}"
    )


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "out")
