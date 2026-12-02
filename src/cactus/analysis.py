"""Results: yield, losses, carbon and payback (plan docs/plans/build-v0.1.md, section 8).

No factor here has a hidden default: embodied carbon factors and grid
intensities come from the caller, because they depend on the project and the
data source.

Results file (contract with front ends, see AGENTS.md "Contracts"; ADR-005,
version 2 in ADR-008)::

    {"format": "cactus-results", "version": 2, "cactus_version": "0.0.1",
     "summary": {"energy_kwh": ..., "rated_kwp": ...,
                 "specific_yield_kwh_per_kwp": ..., "hours_per_step": ...,
                 "n_steps": ..., "monthly_kwh": {"1": ..., ...},
                 ["area_m2", "energy_kwh_per_m2",
                  "ideal_module_level_kwh", "wiring_loss_fraction"]},
     "components": {"modules": {...}, "cells": ..., "bypass_diodes": ...,
                    "blocking_diodes": ..., "converters": {...}},
     "converters": {"<path>": kWh, ...},
     "modules": {"<name>": {"surface": "F1" | null,
                            "irradiation_kwh_m2": ...,   # version 2
                            # shaded runs: "irradiation_unshaded_kwh_m2"
                            # module detail: "actual_kwh" (delivered share),
                            #   "ideal_kwh" (own MPP), shaded: "ideal_unshaded_kwh"
                            # carbon: "embodied_kg", "avoided_kg_per_year",
                            #   "payback_years" (null = beyond the lifetime)
                            }},
     "warnings": [...],
     # version 2 only:
     "hours_per_step": 1.0,
     "hours": [0, 1, ...],          # hour of the year (0..8759) of every step
     "hourly_w": [...],             # array power at every step (W)
     "inputs": {"weather": {"file": "zrh.epw", "sha256": "..."},
                "layout_sha256": "...",
                "irradiance": {"source": "radiance" | "sensors" | "unshaded",
                               "radiance": {<radiance.json>} | null},
                "every_day": 1, ["days": [..]]} | null,
     # carbon runs (report-maps.md 3.6; ADR-009):
     "carbon": {"intensity": {"file", "sha256", "resolution", "offset_hours",
                              "column", "mean_kg_per_kwh"},
                "factors": {<embodied.json as used>}, "lifetime_years": 25,
                "degradation_per_year": 0.0054,
                "system": {"embodied_modules_kg", "embodied_converters_kg",
                           "avoided_kg_per_year", "payback_years"},
                "surfaces": {"<surface>": {same keys}},
                "breakeven_irradiation_kwh_m2": ...,
                "energy_weighted_intensity_kg_per_kwh": ...,
                "outside_range_converters": 0}}

``irradiation_kwh_m2`` is the annual effective irradiation of a module (the
mean of its cells, after angular loss), scaled by ``hours_per_step`` like the
energy. Version 1 lacks the fields marked version 2; ``read_results`` reads
both.
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__
from .simulate import SimulationResult
from .topology import count_components, module_type_mpp

RESULTS_FORMAT = "cactus-results"
RESULTS_VERSION = 2
RESULTS_VERSIONS_READ = (1, 2)
IRRADIANCE_SOURCES = ("radiance", "sensors", "unshaded")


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


def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def run_inputs(
    weather_path,
    layout_path,
    irradiance: str,
    every_day: int = 1,
    radiance: dict | None = None,
    days=None,
) -> dict:
    """The ``inputs`` block of a results file: what a run was made from.

    ``irradiance``: ``"radiance"``, ``"sensors"`` or ``"unshaded"``.
    ``radiance``: the contents of the Radiance run's ``radiance.json``.
    """
    if irradiance not in IRRADIANCE_SOURCES:
        raise ValueError(
            f"irradiance must be one of {IRRADIANCE_SOURCES}, got {irradiance!r}"
        )
    if every_day < 1:
        raise ValueError("every_day must be >= 1")
    out = {
        "weather": {
            "file": Path(weather_path).name,
            "sha256": file_sha256(weather_path),
        },
        "layout_sha256": file_sha256(layout_path),
        "irradiance": {"source": irradiance, "radiance": radiance},
        "every_day": int(every_day),
    }
    if days is not None:
        out["days"] = [int(d) for d in days]
    return out


def results_document(
    result: SimulationResult,
    layout,
    hours_per_step: float = 1.0,
    warnings=(),
    inputs: dict | None = None,
    unshaded_irradiance: np.ndarray | None = None,
    unshaded_ideal: np.ndarray | None = None,
    carbon: tuple | None = None,
) -> dict:
    """The results file read by front ends (format ``cactus-results``, version 2).

    ``inputs``: from ``run_inputs``; ``None`` writes ``null`` (not recorded).
    ``unshaded_irradiance`` / ``unshaded_ideal``: (n_times, n_modules) mean
    cell irradiance (W/m2) and module maximum power (W) of the same steps
    without shading. ``carbon``: ``(intensity, info, factors)`` from
    ``carbon.read_intensity`` and ``load_embodied``; needs module detail.
    Fields: plan docs/plans/report-maps.md, 3.6.
    """
    if result.module_irradiance is None:
        raise ValueError(
            "the result has no module irradiance (results version 2 needs it); "
            "use cactus.simulate.simulate"
        )
    topo = layout.topology
    counts = count_components(topo)
    irradiation = result.module_irradiance.sum(axis=0) * hours_per_step / 1000.0
    modules = {}
    for k, name in enumerate(result.module_names):
        entry = {
            "surface": layout.surfaces.get(name),
            "irradiation_kwh_m2": float(irradiation[k]),
        }
        if result.modules is not None:
            entry["ideal_kwh"] = float(
                result.modules[:, k].sum() * hours_per_step / 1000.0
            )
        if result.module_actual_w is not None:
            entry["actual_kwh"] = float(
                result.module_actual_w[:, k].sum() * hours_per_step / 1000.0
            )
        if unshaded_irradiance is not None:
            entry["irradiation_unshaded_kwh_m2"] = float(
                unshaded_irradiance[:, k].sum() * hours_per_step / 1000.0
            )
        if unshaded_ideal is not None:
            entry["ideal_unshaded_kwh"] = float(
                unshaded_ideal[:, k].sum() * hours_per_step / 1000.0
            )
        modules[name] = entry
    carbon_doc = None
    if carbon is not None:
        carbon_doc = _carbon_fields(result, layout, hours_per_step, carbon, modules)
    doc = {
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
        "hours_per_step": hours_per_step,
        "hours": hour_of_year(result.times).tolist(),
        "hourly_w": [float(p) for p in result.power],
        "inputs": inputs,
    }
    if carbon_doc is not None:
        doc["carbon"] = carbon_doc
    return doc


def _carbon_fields(result, layout, hours_per_step, carbon, modules) -> dict:
    """Per-module and system carbon (plan docs/plans/report-maps.md, 3.6);
    writes module entries in place and returns the top-level block."""
    intensity, info, factors = carbon
    if result.module_actual_w is None:
        raise ValueError(
            "carbon needs module detail (simulate(..., module_detail=True))"
        )
    life = factors["lifetime_years"]
    deg = factors["degradation_per_year"]
    emb = module_embodied_kg(layout, factors)
    hourly = intensity[hour_of_year(result.times)]
    names = result.module_names
    avoided = (
        (result.module_actual_w * hourly[:, None]).sum(axis=0) * hours_per_step / 1000.0
    )
    for k, name in enumerate(names):
        e = modules[name]
        e["embodied_kg"] = float(emb["modules"][name])
        e["avoided_kg_per_year"] = float(avoided[k])
        pb = carbon_payback_years(float(avoided[k]), e["embodied_kg"], deg, life)
        e["payback_years"] = None if not np.isfinite(pb) else float(pb)

    def block(idx):
        own = float(sum(emb["own"][names[k]] for k in idx))
        total = float(sum(emb["modules"][names[k]] for k in idx))
        av = float(avoided[idx].sum())
        pb = carbon_payback_years(av, total, deg, life)
        return {
            "embodied_modules_kg": own,
            "embodied_converters_kg": total - own,
            "avoided_kg_per_year": av,
            "payback_years": None if not np.isfinite(pb) else float(pb),
        }

    all_idx = np.arange(len(names))
    surfaces = {}
    for k, name in enumerate(names):
        surfaces.setdefault(layout.surfaces.get(name) or "(no surface)", []).append(k)
    areas = np.array([layout.spec(m.module_type).area for m in layout.topology.modules])
    irr = np.array([modules[n]["irradiation_kwh_m2"] for n in names])
    delivered = float(result.module_actual_w.sum() * hours_per_step / 1000.0)
    received = float((areas * irr).sum())
    k_yield = delivered / received if received > 0 else 0.0
    i_w = float(avoided.sum()) / delivered if delivered > 0 else info["mean_kg_per_kwh"]
    system = block(all_idx)
    embodied_total = system["embodied_modules_kg"] + system["embodied_converters_kg"]
    return {
        "intensity": info,
        "factors": factors,
        "lifetime_years": life,
        "degradation_per_year": deg,
        "system": system,
        "surfaces": {s: block(np.array(i)) for s, i in surfaces.items()},
        "breakeven_irradiation_kwh_m2": breakeven_irradiation(
            embodied_total, float(areas.sum()), k_yield, i_w, deg, life
        ),
        "energy_weighted_intensity_kg_per_kwh": i_w,
        "outside_range_converters": int(emb["outside_range"]),
    }


def hour_of_year(times) -> np.ndarray:
    """Row of each (mid-hour) timestamp in an 8760-hour year, 0 to 8759."""
    return ((times.day_of_year - 1) * 24 + times.hour).to_numpy().astype(int)


def read_results(source) -> dict:
    """A results document from a path or a dict; versions 1 and 2.

    Raises ``ValueError`` for another format or version.
    """
    doc = source if isinstance(source, dict) else json.loads(Path(source).read_text())
    if not isinstance(doc, dict) or doc.get("format") != RESULTS_FORMAT:
        raise ValueError(f"not a {RESULTS_FORMAT} document: {source}")
    if doc.get("version") not in RESULTS_VERSIONS_READ:
        raise ValueError(
            f"results version {doc.get('version')!r} is not supported "
            f"(reads {RESULTS_VERSIONS_READ})"
        )
    return doc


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


EMBODIED_FORMAT = "cactus-embodied"


def load_embodied(override=None) -> dict:
    """Embodied-carbon factors: ``cactus/data/embodied.json`` merged with an
    optional override file of the same layout (any subset of keys; module
    entries and converter keys replace one by one). Plan
    docs/plans/report-maps.md, 3.2."""
    from importlib import resources

    base = json.loads(
        (resources.files("cactus") / "data" / "embodied.json").read_text("utf-8")
    )
    if override is None:
        return base
    extra = json.loads(Path(override).read_text("utf-8"))
    if extra.get("format", EMBODIED_FORMAT) != EMBODIED_FORMAT:
        raise ValueError(f"{override}: not a {EMBODIED_FORMAT} file")
    out = dict(base)
    out["modules"] = {**base["modules"], **extra.get("modules", {})}
    out["converter"] = {**base["converter"], **extra.get("converter", {})}
    for key in ("lifetime_years", "degradation_per_year"):
        if key in extra:
            out[key] = extra[key]
    out["override"] = Path(override).name
    return out


def converter_per_kwp(capacity_kwp: float, table: dict) -> float:
    """kgCO2e per kWp of a converter of ``capacity_kwp``: linear in
    log(capacity)-log(intensity) between the table's points, held at the end
    values outside them."""
    points = sorted((float(k), float(v)) for k, v in table["per_kwp"].items())
    caps = np.log([p for p, _ in points])
    vals = np.log([v for _, v in points])
    x = np.log(min(max(capacity_kwp, points[0][0]), points[-1][0]))
    return float(np.exp(np.interp(x, caps, vals)))


def converter_embodied_kg(capacity_kwp: float, table: dict, replacements=None) -> float:
    """Embodied carbon of one converter position over the system life (kg):
    per-kWp intensity x capacity x ``replacements`` (default
    ``table["units_per_system_lifetime"]``)."""
    if capacity_kwp < 0:
        raise ValueError("capacity must be >= 0")
    n = table["units_per_system_lifetime"] if replacements is None else replacements
    return (
        converter_per_kwp(capacity_kwp, table) * capacity_kwp * n
        if capacity_kwp
        else 0.0
    )


def converter_in_range(capacity_kwp: float, table: dict) -> bool:
    caps = [float(k) for k in table["per_kwp"]]
    return min(caps) <= capacity_kwp <= max(caps)


def module_embodied_kg(layout, factors: dict) -> dict:
    """Embodied carbon per module (kg): its own (kgCO2e/m2 x area) plus a share
    of every converter above it, split by rated power. Walks the same tree as
    the solve and the component count (invariant 7).

    Returns ``{"modules": {name: kg}, "own": {name: kg}, "converters_kg":
    total, "outside_range": n}``. Raises ``ValueError`` for a module type with
    no factor or no area.
    """
    from .topology import Converter, Module
    from .topology.solve import _child_path

    topo = layout.topology
    rated = {
        m.name: module_type_mpp(topo.module_type(m.module_type))[2]
        for m in topo.modules
    }
    own = {}
    for m in topo.modules:
        entry = factors["modules"].get(m.module_type)
        if entry is None:
            raise ValueError(
                f"no embodied carbon factor for module type {m.module_type!r} "
                "(add it with --embodied)"
            )
        area = layout.spec(m.module_type).area
        if area is None:
            raise ValueError(
                f"module type {m.module_type!r} has no area in module_specs"
            )
        own[m.name] = entry["kgco2e_per_m2"] * area
    total = dict(own)
    conv_total = 0.0
    outside = 0

    def below(node, path):
        if isinstance(node, Module):
            return [node.name]
        kids = (
            [node.child]
            if isinstance(node, Converter)
            else list(getattr(node, "children", ()))
        )
        out = []
        for i, ch in enumerate(kids):
            out += below(ch, _child_path(path, ch, i))
        return out

    def walk(node, path):
        nonlocal conv_total, outside
        if isinstance(node, Module):
            return
        if isinstance(node, Converter):
            names = below(node, path)
            kwp = sum(rated[n] for n in names) / 1000.0
            kg = converter_embodied_kg(kwp, factors["converter"])
            conv_total += kg
            outside += not converter_in_range(kwp, factors["converter"])
            if kwp > 0:
                for n in names:
                    total[n] += kg * rated[n] / 1000.0 / kwp
            walk(node.child, _child_path(path, node.child, 0))
            return
        for i, ch in enumerate(getattr(node, "children", ())):
            walk(ch, _child_path(path, ch, i))

    walk(topo.root, "root")
    return {
        "modules": total,
        "own": own,
        "converters_kg": conv_total,
        "outside_range": outside,
    }


def lifetime_sum(degradation_per_year: float, lifetime_years: int) -> float:
    """Sum over the lifetime of the output factor 1 - d y (y = 0 .. L-1)."""
    return float(sum(1 - degradation_per_year * y for y in range(int(lifetime_years))))


def carbon_payback_years(
    avoided_kg_per_year: float,
    embodied_kg: float,
    degradation_per_year: float | None = None,
    lifetime_years: int | None = None,
) -> float:
    """Years until avoided grid emissions equal the embodied carbon.

    Output in year ``y`` (from 0) is ``avoided_kg_per_year * (1 - d y)``,
    linear (McCarty et al. 2025); defaults from ``embodied.json`` (25 years,
    0.54 %/yr). Fractional years by linear interpolation within the year of
    payback. ``inf`` if the embodied carbon is not repaid within the lifetime.
    """
    if degradation_per_year is None or lifetime_years is None:
        d = load_embodied()
        degradation_per_year = (
            d["degradation_per_year"]
            if degradation_per_year is None
            else degradation_per_year
        )
        lifetime_years = (
            d["lifetime_years"] if lifetime_years is None else lifetime_years
        )
    if avoided_kg_per_year < 0 or embodied_kg < 0:
        raise ValueError("avoided_kg_per_year and embodied_kg must be >= 0")
    if not 0 <= degradation_per_year * max(int(lifetime_years) - 1, 0) < 1:
        raise ValueError(
            "degradation_per_year must keep output positive over the lifetime"
        )
    paid = 0.0
    for year in range(int(lifetime_years)):
        avoided = avoided_kg_per_year * (1 - degradation_per_year * year)
        # 1e-12: rounding must not turn a payback exactly at the lifetime into inf
        if avoided > 0 and paid + avoided >= embodied_kg * (1 - 1e-12):
            return year + min((embodied_kg - paid) / avoided, 1.0)
        paid += avoided
    return float("inf")


def breakeven_irradiation(
    embodied_kg: float,
    area_m2: float,
    yield_per_irradiation: float,
    intensity_kg_per_kwh: float,
    degradation_per_year: float | None = None,
    lifetime_years: int | None = None,
) -> float:
    """Annual effective irradiation (kWh/m2a) at which the embodied carbon is
    repaid exactly at the end of the lifetime. ``yield_per_irradiation``: kWh
    delivered per kWh of irradiation on the modules; ``intensity``: the
    energy-weighted grid intensity."""
    if degradation_per_year is None or lifetime_years is None:
        d = load_embodied()
        degradation_per_year = (
            d["degradation_per_year"]
            if degradation_per_year is None
            else degradation_per_year
        )
        lifetime_years = (
            d["lifetime_years"] if lifetime_years is None else lifetime_years
        )
    denom = (
        area_m2
        * yield_per_irradiation
        * intensity_kg_per_kwh
        * lifetime_sum(degradation_per_year, lifetime_years)
    )
    return float(embodied_kg / denom) if denom > 0 else float("inf")


def hourly_avoided_kg(
    result: SimulationResult, intensity_kg_per_kwh, hours_per_step: float = 1.0
) -> float:
    """Avoided emissions in one year with an hourly grid intensity (n_steps,) aligned to the result."""
    intensity = np.asarray(intensity_kg_per_kwh, dtype=float)
    if intensity.shape != result.power.shape:
        raise ValueError("intensity must have one value per simulated step")
    return float((result.power * hours_per_step / 1000.0 * intensity).sum())
