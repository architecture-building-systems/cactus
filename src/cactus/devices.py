"""Module types from datasheet or single-diode values, and the built-in library.

Plan: docs/plans/build-v0.1.md, section 3
"""

import json
from functools import cache
from importlib import resources

from pvlib.ivtools.sdm import fit_desoto

from .electrical import cell_parameters_from_module
from .topology import Cells, Diode, ModuleType, Parallel, Series
from .topology.serialise import module_type_from_dict, module_type_to_dict

_SDM_KEYS = ("I_L_ref", "I_o_ref", "R_s", "R_sh_ref", "a_ref", "alpha_sc")
_PASS_KEYS = (
    "EgRef",
    "dEgdT",
    "breakdown_voltage",
    "breakdown_factor",
    "breakdown_exp",
)


def bypass_circuit(n_series: int, n_parallel: int = 1, n_bypass: int = 1):
    """Circuit of ``n_bypass`` equal diode groups in series.

    Each group holds ``n_series / n_bypass`` cells in series, repeated
    ``n_parallel`` times in parallel (half-cell modules), with a bypass diode
    across the group. ``n_bypass = 0``: no bypass diodes.
    """
    if n_series < 1 or n_parallel < 1 or n_bypass < 0:
        raise ValueError("n_series and n_parallel must be >= 1 and n_bypass >= 0")
    groups = max(n_bypass, 1)
    if n_series % groups:
        raise ValueError(f"{n_series} cells cannot be split into {groups} equal groups")
    k = n_series // groups
    block = (
        Cells(k)
        if n_parallel == 1
        else Parallel(tuple(Cells(k) for _ in range(n_parallel)))
    )
    diode = Diode() if n_bypass else None
    return Series(tuple(Series((block,), bypass=diode) for _ in range(groups)))


def module_type_from_module_values(
    name: str,
    values: dict,
    n_series: int,
    n_parallel: int = 1,
    n_bypass: int = 1,
) -> ModuleType:
    """Module type from module-level single-diode (De Soto) values.

    ``values`` holds ``I_L_ref``, ``I_o_ref``, ``R_s``, ``R_sh_ref``, ``a_ref``,
    ``alpha_sc`` for the whole module, and optionally ``EgRef``, ``dEgdT`` and
    the breakdown values (per cell). Converted to one cell (invariant 8).
    """
    missing = [k for k in _SDM_KEYS if k not in values]
    if missing:
        raise ValueError(f"missing single-diode values {missing}")
    other = {k: float(values[k]) for k in _PASS_KEYS if k in values}
    cell = cell_parameters_from_module(
        *(float(values[k]) for k in _SDM_KEYS),
        n_series=n_series,
        n_parallel=n_parallel,
        **other,
    )
    return ModuleType(name, cell, bypass_circuit(n_series, n_parallel, n_bypass))


def module_type_from_datasheet(
    name: str,
    v_mp: float,
    i_mp: float,
    v_oc: float,
    i_sc: float,
    alpha_sc: float,
    beta_voc: float,
    n_series: int,
    n_parallel: int = 1,
    n_bypass: int = 1,
) -> ModuleType:
    """Module type fitted to datasheet values at STC.

    ``alpha_sc`` in A/K and ``beta_voc`` in V/K (multiply the datasheet's %/K
    by Isc or Voc / 100). ``n_series`` cells in series per string inside the
    module, ``n_parallel`` such strings in parallel. Uses
    ``pvlib.ivtools.sdm.fit_desoto`` and raises if the fit does not converge.
    """
    try:
        fit = fit_desoto(
            v_mp=v_mp,
            i_mp=i_mp,
            v_oc=v_oc,
            i_sc=i_sc,
            alpha_sc=alpha_sc,
            beta_voc=beta_voc,
            cells_in_series=n_series,
            root_kwargs={"method": "lm"},
        )
    except RuntimeError as err:
        raise ValueError(f"datasheet fit for {name!r} did not converge: {err}") from err
    values = fit[0] if isinstance(fit, tuple) else fit
    values = {k: float(values[k]) for k in (*_SDM_KEYS, "EgRef", "dEgdT")}
    return module_type_from_module_values(name, values, n_series, n_parallel, n_bypass)


@cache
def _library() -> dict:
    text = resources.files("cactus.data").joinpath("module_library.json").read_text()
    doc = json.loads(text)
    if doc.get("format") != "cactus-module-library" or doc.get("version") != 1:
        raise ValueError("module library file has the wrong format or version")
    return {
        m["name"]: module_type_from_dict(m, f"library/{m['name']}")
        for m in doc["module_types"]
    }


def library() -> dict[str, ModuleType]:
    """The built-in module types, by name."""
    return dict(_library())


def library_module_type(name: str) -> ModuleType:
    try:
        return _library()[name]
    except KeyError:
        raise ValueError(
            f"no module type {name!r} in the library; have {sorted(_library())}"
        ) from None


def library_document(module_types) -> dict:
    """JSON document for a list of module types (used to build the library file)."""
    return {
        "format": "cactus-module-library",
        "version": 1,
        "module_types": [module_type_to_dict(m) for m in module_types],
    }
