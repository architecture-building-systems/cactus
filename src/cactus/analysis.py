"""Results: yield, losses, carbon and payback (plan docs/plans/build-v0.1.md, section 8).

No factor here has a hidden default: embodied carbon factors and grid
intensities come from the caller, because they depend on the project and the
data source.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import __version__
from .simulate import SimulationResult
from .topology import count_components, module_type_mpp

RESULTS_FORMAT = "cactus-results"
RESULTS_VERSION = 1


def rated_power_w(topology) -> float:
    """Sum of every module's maximum power at 1000 W/m2 and 25 degC (W)."""
    return float(
        sum(
            module_type_mpp(topology.module_type(m.module_type))[2]
            for m in topology.modules
        )
    )


def summary(result: SimulationResult, layout, hours_per_step: float = 1.0) -> dict:
    """Annual figures for one simulation. ``hours_per_step`` scales sampled runs
    (a run on every 4th hour has ``hours_per_step = 4``)."""
    topo = layout.topology
    energy = result.power.sum() * hours_per_step / 1000.0
    rated = rated_power_w(topo) / 1000.0
    out = {
        "energy_kwh": float(energy),
        "rated_kwp": float(rated),
        "specific_yield_kwh_per_kwp": float(energy / rated) if rated > 0 else 0.0,
        "hours_per_step": hours_per_step,
        "n_steps": len(result.times),
    }
    areas = [layout.spec(m.module_type).area for m in topo.modules]
    if all(a is not None for a in areas):
        out["area_m2"] = float(sum(areas))
        out["energy_kwh_per_m2"] = float(energy / sum(areas))
    if result.modules is not None:
        ideal = result.modules.sum() * hours_per_step / 1000.0
        out["ideal_module_level_kwh"] = float(ideal)
        out["wiring_loss_fraction"] = float(1 - energy / ideal) if ideal > 0 else 0.0
    monthly = (
        pd.Series(result.power * hours_per_step / 1000.0, index=result.times)
        .groupby(result.times.month)
        .sum()
    )
    out["monthly_kwh"] = {int(k): float(v) for k, v in monthly.items()}
    return out


def results_document(
    result: SimulationResult, layout, hours_per_step: float = 1.0, warnings=()
) -> dict:
    """The results file read by front ends (format ``cactus-results``, version 1)."""
    topo = layout.topology
    counts = count_components(topo)
    modules = {}
    for k, name in enumerate(result.module_names):
        entry = {"surface": layout.surfaces.get(name)}
        if result.modules is not None:
            entry["ideal_kwh"] = float(
                result.modules[:, k].sum() * hours_per_step / 1000.0
            )
        modules[name] = entry
    return {
        "format": RESULTS_FORMAT,
        "version": RESULTS_VERSION,
        "cactus_version": __version__,
        "summary": summary(result, layout, hours_per_step),
        "components": {
            "modules": counts.modules,
            "cells": counts.cells,
            "bypass_diodes": counts.bypass_diodes,
            "blocking_diodes": counts.blocking_diodes,
            "converters": counts.converters,
        },
        "converters": {
            path: float(v.sum() * hours_per_step / 1000.0)
            for path, v in result.converters.items()
        },
        "modules": modules,
        "warnings": list(warnings),
    }


@dataclass(frozen=True)
class CarbonFactors:
    """Embodied carbon (kgCO2e). ``module_per_m2``: per m2 of module area.
    ``converter``: per converter, by kind (``optimiser``, ``microinverter``,
    ``mppt``). ``per_kwp``: balance of system per kWp rated."""

    module_per_m2: float
    converter: dict
    per_kwp: float = 0.0


def embodied_carbon_kg(layout, factors: CarbonFactors) -> dict:
    """Embodied carbon by part, from the same component count as the solve
    (invariant 7). Raises if a module type has no area or a converter kind
    has no factor."""
    topo = layout.topology
    counts = count_components(topo)
    area = 0.0
    for name, n in counts.modules.items():
        a = layout.spec(name).area
        if a is None:
            raise ValueError(f"module type {name!r} has no area in module_specs")
        area += n * a
    conv = 0.0
    for kind, n in counts.converters.items():
        if kind not in factors.converter:
            raise ValueError(f"no embodied carbon factor for converter kind {kind!r}")
        conv += n * factors.converter[kind]
    bos = factors.per_kwp * rated_power_w(topo) / 1000.0
    modules = area * factors.module_per_m2
    return {
        "modules": modules,
        "converters": conv,
        "balance_of_system": bos,
        "total": modules + conv + bos,
    }


def carbon_payback_years(
    annual_kwh: float,
    grid_intensity: float,
    embodied_kg: float,
    degradation_per_year: float = 0.005,
    lifetime_years: int = 40,
) -> float:
    """Years until avoided grid emissions equal the embodied carbon.

    ``grid_intensity`` in kgCO2e/kWh, held constant. Output in year ``n``
    (from 0) is ``annual_kwh * (1 - degradation_per_year) ** n``. Returns
    ``inf`` if the embodied carbon is not repaid within ``lifetime_years``.
    Fractional years by linear interpolation within the year of payback.
    """
    if annual_kwh < 0 or grid_intensity < 0 or embodied_kg < 0:
        raise ValueError("annual_kwh, grid_intensity and embodied_kg must be >= 0")
    if not 0 <= degradation_per_year < 1:
        raise ValueError("degradation_per_year must be in [0, 1)")
    paid = 0.0
    for year in range(lifetime_years):
        avoided = annual_kwh * (1 - degradation_per_year) ** year * grid_intensity
        if avoided > 0 and paid + avoided >= embodied_kg:
            return year + (embodied_kg - paid) / avoided
        paid += avoided
    return float("inf")


def hourly_avoided_kg(
    result: SimulationResult, intensity_kg_per_kwh, hours_per_step: float = 1.0
) -> float:
    """Avoided emissions in one year with an hourly grid intensity (n_steps,) aligned to the result."""
    intensity = np.asarray(intensity_kg_per_kwh, dtype=float)
    if intensity.shape != result.power.shape:
        raise ValueError("intensity must have one value per simulated step")
    return float((result.power * hours_per_step / 1000.0 * intensity).sum())
