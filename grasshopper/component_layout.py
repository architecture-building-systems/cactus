"""CACTUS Layout (Grasshopper Python 3 script component, Rhino 8).

Inputs (set the access and type hints in the component):
    folder      str        path to this grasshopper folder (for the import)
    names       list str   module names
    cells       tree Point3d   one branch per module, cell centres in circuit order
    normals     list Vector3d  one per module (outward)
    module_type str        built-in type, see `cactus library`
    wiring      str        central | strings | optimisers | microinverters
    strings     list int   string id per module (central, strings)
    area        float      module area m2 (optional)
    path        str        where to write layout.json
Outputs:
    layout_path, message
"""

import sys

if folder not in sys.path:
    sys.path.append(folder)
import cactus_gh
import rhinoscriptsyntax as rs


def _xyz(item, coerce):
    """[x, y, z] from a Point3d or Vector3d, or from a Guid: Rhino 8 script
    inputs without a type hint deliver points as Guids of document objects."""
    if hasattr(item, "X"):
        return [item.X, item.Y, item.Z]
    value = coerce(item, True)
    return [value.X, value.Y, value.Z]


pts = [[_xyz(p, rs.coerce3dpoint) for p in branch] for branch in cells.Branches]
nrm = [_xyz(v, rs.coerce3dvector) for v in normals]
doc = cactus_gh.build_layout(
    [str(n) for n in names],
    pts,
    nrm,
    str(module_type),
    str(wiring),
    string_ids=[str(s) for s in strings] if strings else None,
    area=float(area) if area not in (None, "") else None,
)
layout_path = cactus_gh.write_json(doc, str(path))
message = f"{len(pts)} modules, {sum(len(b) for b in pts)} cells"
