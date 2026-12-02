"""One-off reader for IPV_Workbench panelizer exports (plan docs/plans/build-v0.1.md, section 3).

The Workbench's Grasshopper panelizer wrote a pickled nested dict. This module
turns one surface of it into module types and placed modules for a CACTUS
layout. It is for re-running old cases (reference case R3), not a supported
input format: front ends write the layout file instead (AGENTS.md, Don't
list). Loading a pickle runs code from the file, so only read your own.

The Workbench stored, per module, cell centres (``CellsXYZ``), cell normals
and the module's cell grid (``panelizer_n_rows`` x ``panelizer_n_cols``).
Cell ``i`` sits at the grid position where ``flipud(arange(n).reshape(rows,
cols))`` equals ``i``; its bypass diode group is the device's ``subdiode`` map
at that position, cut to the module's grid.
"""

import pickle
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .electrical import cell_parameters_from_module
from .topology import Cells, Diode, ModuleType, Series


@dataclass(frozen=True, eq=False)
class LegacyModule:
    name: str
    key: str  # the Workbench key, e.g. "{3333;0;46}"
    index: int  # the last number of the key
    module_type: str
    points: np.ndarray
    normals: np.ndarray


def read_pickle(path):
    with Path(path).open("rb") as fp:
        return pickle.load(fp)


def read_workbench_surface(
    doc,
    surface_key: str,
    module_values: dict,
    n_series: int,
    n_parallel: int,
    diode_map,
    type_prefix: str,
):
    """Module types and modules of one Workbench surface.

    ``module_values``: the device's module-level De Soto values (as in
    ``cactus_devices.csv``); ``n_series``/``n_parallel``: the full device's
    cell counts, used to convert them to one cell. ``diode_map``: the full
    device's ``subdiode`` grid. Returns ``(module_types, modules)``; one
    module type per distinct cut grid.
    """
    host = doc.get("Host", doc)
    surface = host["Surfaces"][surface_key]
    cell = cell_parameters_from_module(
        *(
            float(module_values[k])
            for k in ("I_L_ref", "I_o_ref", "R_s", "R_sh_ref", "a_ref", "alpha_sc")
        ),
        n_series=n_series,
        n_parallel=n_parallel,
    )
    diode_map = np.asarray(diode_map)
    types: dict[tuple, ModuleType] = {}
    modules = []
    for key, m in surface["Modules"].items():
        rows = int(m["Details"]["panelizer_n_rows"])
        cols = int(m["Details"]["panelizer_n_cols"])
        n = rows * cols
        pts = np.asarray(m["CellsXYZ"], dtype=float).reshape(-1, 3)
        nrm = np.asarray(m["CellsNormals"], dtype=float).reshape(-1, 3)
        if len(pts) % n or len(nrm) % n:
            raise ValueError(
                f"{key}: {len(pts)} cell points for a {rows} x {cols} grid"
            )
        pts, nrm = pts[:n], nrm[:n]  # one Workbench module repeats its points
        position = np.flipud(np.arange(n).reshape(rows, cols))
        group_of = np.empty(n, dtype=int)
        group_of[position.ravel()] = diode_map[:rows, :cols].ravel()
        groups = np.unique(group_of)
        order = np.concatenate([np.flatnonzero(group_of == g) for g in groups])
        sizes = tuple(int((group_of == g).sum()) for g in groups)
        tkey = (rows, cols, sizes)
        if tkey not in types:
            circuit = Series(tuple(Series((Cells(s),), bypass=Diode()) for s in sizes))
            types[tkey] = ModuleType(f"{type_prefix}-{rows}x{cols}", cell, circuit)
        index = int(key.strip("{}").split(";")[-1])
        modules.append(
            LegacyModule(
                f"{surface_key.strip('{}').replace(';', '_')}_{index:03d}",
                key,
                index,
                types[tkey].name,
                pts[order],
                nrm[order],
            )
        )
    modules.sort(key=lambda lm: lm.index)
    return list(types.values()), modules
