"""The layout file: what a front end (Grasshopper, the panelizer) hands to CACTUS.

A layout is a topology plus, for every module, the position and normal of each
of its cells, and optionally the site. Cells of a module are listed in the
order of its module type's ``Cells`` leaves (depth first), which is the order
the solve uses.

File format (contract with front ends, see AGENTS.md "Contracts")::

    {"format": "cactus-layout", "version": 1,
     "site": {"latitude": 47.38, "longitude": 8.54, "elevation": 408.0,
              "timezone": "Europe/Zurich"} | null,
     "topology": {<cactus-topology document>},
     "modules": {"M01": {"points": [[x, y, z], ...],
                         "normals": [[nx, ny, nz], ...] | [nx, ny, nz],
                         "surface": "south facade"}, ...},
     "module_specs": {"<module type>": {"noct": 45.0, "iam_a_r": 0.17,
                                        "area": 1.6}, ...}}

A module type may be given as ``{"name": "ts", "library": "teraslate-110"}``
to use a built-in type (``cactus library`` lists them). Coordinates in metres. ``normals`` may be one vector for the whole module.
``surface`` and ``module_specs`` are optional. Plan: docs/plans/build-v0.1.md, section 3.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .topology import Topology
from .topology.serialise import from_dict as topology_from_dict
from .topology.serialise import to_dict as topology_to_dict

FORMAT = "cactus-layout"
VERSION = 1


@dataclass(frozen=True)
class Site:
    latitude: float
    longitude: float
    elevation: float = 0.0
    timezone: str = "UTC"

    def __post_init__(self):
        if not -90 <= self.latitude <= 90 or not -180 <= self.longitude <= 180:
            raise ValueError(
                f"latitude/longitude out of range: {self.latitude}, {self.longitude}"
            )
        if not isinstance(self.timezone, str) or not self.timezone:
            raise ValueError("timezone must be an IANA name such as 'Europe/Zurich'")


@dataclass(frozen=True)
class ModuleSpec:
    """Per module type properties the electrical model does not need.

    ``noct``: nominal operating cell temperature (degC) for the cell
    temperature model. ``iam_a_r``: Martin-Ruiz angular loss coefficient of
    the front cover. ``area``: gross module area (m2), for specific yield and
    embodied carbon; ``None`` if unknown.
    """

    noct: float = 45.0
    iam_a_r: float = 0.17
    area: float | None = None

    def __post_init__(self):
        if not 20 <= self.noct <= 80:
            raise ValueError(f"noct must be between 20 and 80 degC, got {self.noct}")
        if not 0 < self.iam_a_r < 1:
            raise ValueError(f"iam_a_r must be between 0 and 1, got {self.iam_a_r}")
        if self.area is not None and not self.area > 0:
            raise ValueError(f"area must be > 0, got {self.area}")


@dataclass(frozen=True, eq=False)
class Layout:
    topology: Topology
    points: dict  # module name -> (n_cells, 3)
    normals: dict  # module name -> (n_cells, 3), unit vectors
    site: Site | None = None
    surfaces: dict = field(default_factory=dict)
    module_specs: dict = field(default_factory=dict)

    def __post_init__(self):
        mods = {m.name: m for m in self.topology.modules}
        if set(self.points) != set(mods):
            missing = sorted(set(mods) - set(self.points))
            extra = sorted(set(self.points) - set(mods))
            raise ValueError(
                f"module geometry does not match the topology: missing {missing}, extra {extra}"
            )
        points, normals = {}, {}
        for name, m in mods.items():
            n = self.topology.module_type(m.module_type).n_cells
            p = np.asarray(self.points[name], dtype=float)
            if p.shape != (n, 3) or not np.all(np.isfinite(p)):
                raise ValueError(
                    f"module {name!r}: points must be {n} finite [x, y, z], got shape {p.shape}"
                )
            if name not in self.normals:
                raise ValueError(f"module {name!r}: normals missing")
            q = np.asarray(self.normals[name], dtype=float)
            if q.shape == (3,):
                q = np.broadcast_to(q, (n, 3))
            if q.shape != (n, 3):
                raise ValueError(
                    f"module {name!r}: normals must be one vector or {n} vectors"
                )
            length = np.linalg.norm(q, axis=1)
            if not np.all(np.isfinite(length)) or np.any(length < 1e-9):
                raise ValueError(
                    f"module {name!r}: normals must be finite and non-zero"
                )
            points[name] = p
            normals[name] = q / length[:, None]
        object.__setattr__(self, "points", points)
        object.__setattr__(self, "normals", normals)
        unknown = set(self.surfaces) - set(mods)
        if unknown:
            raise ValueError(f"surfaces given for unknown modules {sorted(unknown)}")
        types = {mt.name for mt in self.topology.module_types}
        specs = {}
        for k, v in self.module_specs.items():
            if k not in types:
                raise ValueError(f"module_specs given for unknown module type {k!r}")
            specs[k] = v if isinstance(v, ModuleSpec) else ModuleSpec(**v)
        object.__setattr__(self, "module_specs", specs)

    def spec(self, module_type: str) -> ModuleSpec:
        return self.module_specs.get(module_type, ModuleSpec())

    def _stack(self, table) -> np.ndarray:
        out = np.empty((self.topology.n_cells, 3))
        for m in self.topology.modules:
            v = table[m.name]
            out[m.first_cell : m.first_cell + len(v)] = v
        return out

    def cell_points(self) -> np.ndarray:
        """All cell positions in solve order, shape (n_cells, 3)."""
        return self._stack(self.points)

    def cell_normals(self) -> np.ndarray:
        return self._stack(self.normals)

    def cell_module(self) -> np.ndarray:
        """Index into ``topology.modules`` for every cell."""
        out = np.empty(self.topology.n_cells, dtype=int)
        for k, m in enumerate(self.topology.modules):
            n = self.topology.module_type(m.module_type).n_cells
            out[m.first_cell : m.first_cell + n] = k
        return out

    def cell_spec(self, attribute: str) -> np.ndarray:
        """One ``ModuleSpec`` attribute per cell, e.g. ``noct``."""
        values = [
            getattr(self.spec(m.module_type), attribute) for m in self.topology.modules
        ]
        return np.asarray(values, dtype=float)[self.cell_module()]


def to_dict(layout: Layout) -> dict:
    modules = {}
    for m in layout.topology.modules:
        q = layout.normals[m.name]
        normals = q[0].tolist() if np.all(q == q[0]) else q.tolist()
        entry = {"points": layout.points[m.name].tolist(), "normals": normals}
        if m.name in layout.surfaces:
            entry["surface"] = layout.surfaces[m.name]
        modules[m.name] = entry
    site = None
    if layout.site is not None:
        s = layout.site
        site = {
            "latitude": s.latitude,
            "longitude": s.longitude,
            "elevation": s.elevation,
            "timezone": s.timezone,
        }
    specs = {
        k: {"noct": v.noct, "iam_a_r": v.iam_a_r, "area": v.area}
        for k, v in layout.module_specs.items()
    }
    return {
        "format": FORMAT,
        "version": VERSION,
        "site": site,
        "topology": topology_to_dict(layout.topology),
        "modules": modules,
        "module_specs": specs,
    }


def from_dict(d: dict) -> Layout:
    if not isinstance(d, dict):
        raise ValueError("a layout document must be an object")
    allowed = {"format", "version", "site", "topology", "modules", "module_specs"}
    extra = set(d) - allowed
    if extra:
        raise ValueError(f"layout: unknown keys {sorted(extra)}")
    if d.get("format") != FORMAT:
        raise ValueError(f"format must be {FORMAT!r}, got {d.get('format')!r}")
    if d.get("version") != VERSION:
        raise ValueError(f"layout version must be {VERSION}, got {d.get('version')!r}")
    for key in ("topology", "modules"):
        if key not in d:
            raise ValueError(f"layout: missing {key!r}")
    topology = topology_from_dict(_resolve_library(d["topology"]))
    points, normals, surfaces = {}, {}, {}
    for name, entry in d["modules"].items():
        extra = set(entry) - {"points", "normals", "surface"}
        if extra:
            raise ValueError(f"module {name!r}: unknown keys {sorted(extra)}")
        if "points" not in entry or "normals" not in entry:
            raise ValueError(f"module {name!r}: needs 'points' and 'normals'")
        points[name] = entry["points"]
        normals[name] = entry["normals"]
        if "surface" in entry:
            surfaces[name] = entry["surface"]
    site = Site(**d["site"]) if d.get("site") is not None else None
    specs = {}
    for k, v in (d.get("module_specs") or {}).items():
        extra = set(v) - {"noct", "iam_a_r", "area"}
        if extra:
            raise ValueError(f"module_specs {k!r}: unknown keys {sorted(extra)}")
        specs[k] = ModuleSpec(**v)
    return Layout(topology, points, normals, site, surfaces, specs)


def _resolve_library(topology_doc):
    """Replace module types given as ``{"name": ..., "library": "<built-in>"}``
    by the built-in module type of that name (renamed to ``name``)."""
    if not isinstance(topology_doc, dict) or not isinstance(
        topology_doc.get("module_types"), list
    ):
        return topology_doc
    from .devices import library_module_type
    from .topology.serialise import module_type_to_dict

    resolved = []
    for entry in topology_doc["module_types"]:
        if isinstance(entry, dict) and "library" in entry:
            extra = set(entry) - {"name", "library"}
            if extra or "name" not in entry:
                raise ValueError(
                    f"a library module type takes 'name' and 'library' only, got {sorted(entry)}"
                )
            doc = module_type_to_dict(library_module_type(entry["library"]))
            doc["name"] = entry["name"]
            resolved.append(doc)
        else:
            resolved.append(entry)
    return {**topology_doc, "module_types": resolved}


def to_json(layout: Layout, indent: int | None = None) -> str:
    return json.dumps(to_dict(layout), indent=indent, allow_nan=False)


def from_json(text: str) -> Layout:
    return from_dict(json.loads(text))


def read_layout(path) -> Layout:
    return from_json(Path(path).read_text())


def write_layout(layout: Layout, path) -> Path:
    path = Path(path)
    path.write_text(to_json(layout))
    return path
