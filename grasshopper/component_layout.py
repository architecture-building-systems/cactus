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

pts = [[[p.X, p.Y, p.Z] for p in branch] for branch in cells.Branches]
nrm = [[v.X, v.Y, v.Z] for v in normals]
doc = cactus_gh.build_layout(
    list(names),
    pts,
    nrm,
    module_type,
    wiring,
    string_ids=list(strings) if strings else None,
    area=area,
)
layout_path = cactus_gh.write_json(doc, path)
message = f"{len(pts)} modules, {sum(len(b) for b in pts)} cells"
