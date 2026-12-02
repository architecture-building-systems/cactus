"""Time-series simulation: solve a topology at every time step.

Each step is one ``solve_power`` call (one current grid per tree and step).
Steps whose brightest cell is below ``min_irradiance`` produce nothing and are
skipped. Steps can run in parallel processes.

Plan: docs/plans/build-v0.1.md, section 4
"""

import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import __version__
from .conditions import CellConditions
from .topology import module_powers, solve_detail, solve_power


@dataclass(frozen=True, eq=False)
class SimulationResult:
    """Power for every time step (W).

    ``power``: delivered by the array (n_times,). ``converters``: path ->
    output power (n_times,). ``modules``: (n_times, n_modules) maximum power of
    each module on its own, or ``None`` if not requested; its row sum is the
    ideal module-level output. ``module_names`` in topology order.
    ``module_irradiance``: (n_times, n_modules) mean effective irradiance of
    each module's cells (W/m2), at every step including unlit ones.
    ``module_actual_w``: (n_times, n_modules) each module's delivered share at
    the solved operating point (``solve_detail``), or ``None``; its row sum is
    ``power`` (invariant 9).
    """

    times: pd.DatetimeIndex
    power: np.ndarray
    converters: dict
    modules: np.ndarray | None
    module_names: tuple
    version: str = __version__
    module_irradiance: np.ndarray | None = None
    module_actual_w: np.ndarray | None = None

    @property
    def energy_kwh(self) -> float:
        """Energy over the steps, assuming each step is one hour."""
        return float(self.power.sum()) / 1000.0

    def frame(self) -> pd.DataFrame:
        cols = {"power_w": self.power}
        cols.update({f"converter:{k}": v for k, v in self.converters.items()})
        if self.modules is not None:
            cols.update(
                {
                    f"module:{n}": self.modules[:, k]
                    for k, n in enumerate(self.module_names)
                }
            )
        return pd.DataFrame(cols, index=self.times)


def _solve_chunk(args):
    topology, irradiance, temperature, n_points, mode = args
    names = [m.name for m in topology.modules]
    n = len(irradiance)
    power = np.zeros(n)
    conv: dict[str, np.ndarray] = {}
    mods = np.zeros((n, len(names))) if mode in ("detail", "ideal") else None
    actual = np.zeros((n, len(names))) if mode == "detail" else None
    for t in range(n):
        if mode == "ideal":
            mp = module_powers(topology, irradiance[t], temperature[t], n_points)
            mods[t] = [mp[k] for k in names]
            continue
        if mode == "detail":
            d = solve_detail(topology, irradiance[t], temperature[t], n_points)
            out = d.power
            mods[t] = d.ideal
            actual[t] = d.delivered
        else:
            out = solve_power(topology, irradiance[t], temperature[t], n_points)
        power[t] = out.total
        for path, c in out.converters.items():
            conv.setdefault(path, np.zeros(n))[t] = c.output_power
    return power, conv, mods, actual


def module_mean_irradiance(topology, irradiance) -> np.ndarray:
    """(n_times, n_modules) mean of each module's cells (W/m2)."""
    out = np.empty((irradiance.shape[0], len(topology.modules)))
    for k, m in enumerate(topology.modules):
        n = topology.module_type(m.module_type).n_cells
        out[:, k] = irradiance[:, m.first_cell : m.first_cell + n].mean(axis=1)
    return out


def simulate(
    topology,
    conditions: CellConditions,
    n_points: int = 600,
    workers: int = 1,
    min_irradiance: float = 1.0,
    module_level: bool = False,
    chunk: int = 48,
    module_detail: bool = False,
    ideal_only: bool = False,
) -> SimulationResult:
    """Solve ``topology`` at every time step of ``conditions``.

    ``workers``: processes (0 = all CPUs). ``module_detail`` (or its older
    name ``module_level``): also each module's own maximum power and its
    delivered share at the operating point. ``ideal_only``: only each module's
    own maximum power (no array solve; ``power`` stays zero), for the unshaded
    comparison.
    """
    if conditions.n_cells != topology.n_cells:
        raise ValueError(
            f"conditions have {conditions.n_cells} cells, topology has {topology.n_cells}"
        )
    n_t = len(conditions.times)
    names = tuple(m.name for m in topology.modules)
    lit = np.flatnonzero(conditions.irradiance.max(axis=1) >= min_irradiance)
    power = np.zeros(n_t)
    conv: dict[str, np.ndarray] = {}
    mode = (
        "ideal"
        if ideal_only
        else ("detail" if (module_level or module_detail) else "power")
    )
    mods = np.zeros((n_t, len(names))) if mode != "power" else None
    actual = np.zeros((n_t, len(names))) if mode == "detail" else None
    blocks = [lit[i : i + chunk] for i in range(0, len(lit), chunk)]
    jobs = [
        (
            topology,
            conditions.irradiance[b],
            conditions.temperature[b],
            n_points,
            mode,
        )
        for b in blocks
    ]
    if workers == 0:
        workers = os.cpu_count() or 1
    if workers > 1 and len(jobs) > 1:
        # spawn, not fork: forking after numerical libraries start threads can hang
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as pool:
            results = list(pool.map(_solve_chunk, jobs))
    else:
        results = [_solve_chunk(j) for j in jobs]
    for b, (p, c, m, a) in zip(blocks, results, strict=True):
        power[b] = p
        for path, values in c.items():
            conv.setdefault(path, np.zeros(n_t))[b] = values
        if mods is not None:
            mods[b] = m
        if actual is not None:
            actual[b] = a
    module_irr = module_mean_irradiance(topology, conditions.irradiance)
    return SimulationResult(
        conditions.times,
        power,
        conv,
        mods,
        names,
        module_irradiance=module_irr,
        module_actual_w=actual,
    )
