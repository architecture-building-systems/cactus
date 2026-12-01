"""Solve a topology for one time step.

One current grid per tree and time step (plan docs/plans/topology.md, 3.3):
``cell_current_grid`` over the cells of each module type in use, keeping the
grid that ends highest. Every cell is evaluated on that grid, then the tree is
walked post-order with ``series``, ``bypass``, ``blocking`` and ``parallel``.

The names ``bypass``, ``blocking`` and ``cell_voltage_at_current`` are looked
up at module level on purpose: the invariant 7 test replaces them with
counting wrappers.
"""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from ..electrical import (
    IVCurve,
    blocking,
    bypass,
    cell_current_grid,
    cell_voltage_at_current,
    max_power_point,
    parallel,
    series,
)
from .nodes import Cells, Converter, Module, Parallel, Series


class ParallelRangeError(ValueError):
    """The maximum power point of a parallel connection lies on the top edge
    of the voltage range its branches share, so the true value is unknown."""


def _range_check(curve: IVCurve, path: str) -> None:
    c, v = curve.current, curve.voltage
    p = np.where((c >= 0) & (v >= 0), c * v, 0.0)
    if c[0] > 0 and int(np.argmax(p)) == 0 and p[0] > 0:
        raise ParallelRangeError(
            f"{path}: the maximum power point is on the top edge of the voltage "
            f"range the parallel branches share ({v[0]:.3f} V, {c[0]:.3f} A still "
            "flowing). A blocking diode on the short or dark branch, or fewer "
            "parallel branches, avoids this."
        )


@dataclass(frozen=True)
class ConverterOutput:
    """One converter at one time step: input power at its operating point and output."""

    input_power: float
    output_power: float
    voltage: float
    current: float


@dataclass(frozen=True)
class Power:
    """Power passed upward above a converter boundary (W)."""

    watts: float


def _windowed_mpp(curve: IVCurve, conv) -> tuple[float, float, float]:
    """Maximum power point of ``curve`` inside a converter's voltage window and
    input current limit. ``(0, 0, 0)`` if no point qualifies (converter off)."""
    i, v, p = max_power_point(curve)
    lo, hi = conv.window if conv.window is not None else (0.0, np.inf)
    i_max = conv.max_current if conv.max_current is not None else np.inf
    if p > 0 and lo <= v <= hi and i <= i_max:
        return i, v, p
    c, u = curve.current, curve.voltage
    ok = (c >= 0) & (u >= lo) & (u <= hi) & (c <= i_max)
    power = np.where(ok, c * u, 0.0)
    k = int(np.argmax(power))
    if power[k] <= 0:
        return 0.0, 0.0, 0.0
    return float(c[k]), float(u[k]), float(power[k])


class _Evaluator:
    """Post-order walk. Values are ``IVCurve`` below converters and ``Power`` above."""

    def __init__(self, voltages, grid, module_types, n_points):
        self.v = voltages  # (n_cells, n_points)
        self.grid = grid
        self.types = module_types
        self.n = n_points
        self.converters: dict[str, ConverterOutput] = {}

    def curve(self, node, path: str, offset: list, all_parallel: bool) -> IVCurve:
        out = self.value(node, path, offset, all_parallel)
        if isinstance(out, Power):
            raise ValueError(
                f"{path}: this subtree ends in converters; use solve_power"
            )
        return out

    def value(self, node, path: str, offset: list, all_parallel: bool):
        if isinstance(node, Cells):
            start = offset[0]
            offset[0] += node.count
            # Cells of one tree share its grid, so their series curve is the sum of
            # their voltages (what ``series`` gives on a shared grid).
            return IVCurve._trusted(
                self.grid, self.v[start : start + node.count].sum(axis=0)
            )
        if isinstance(node, Module):
            mt = self.types[node.module_type]
            return self.curve(mt.circuit, f"{path}:circuit", [node.first_cell], False)
        if isinstance(node, Converter):
            return self._converter(node, path, offset, all_parallel)
        if isinstance(node, Series):
            kids = [
                self.value(ch, _child_path(path, ch, i), offset, False)
                for i, ch in enumerate(node.children)
            ]
            if self._all_power(kids, path):
                if node.bypass is not None or node.blocking is not None:
                    raise ValueError(f"{path}: a diode cannot act on converter outputs")
                return Power(sum(k.watts for k in kids))
            out = self._call(series, path, kids, self.n)
            if node.bypass is not None:
                out = bypass(out, node.bypass.forward_voltage)
            if node.blocking is not None:
                out = self._call(
                    blocking,
                    path,
                    out,
                    node.blocking.forward_voltage,
                    node.blocking.reverse_voltage,
                )
            return out
        if isinstance(node, Parallel):
            kids = [
                self.value(ch, _child_path(path, ch, i), offset, all_parallel)
                for i, ch in enumerate(node.children)
            ]
            if self._all_power(kids, path):
                return Power(sum(k.watts for k in kids))
            out = self._call(parallel, path, kids, self.n)
            if all_parallel:
                _range_check(out, path)
            return out
        raise ValueError(f"{path}: unknown node type {type(node).__name__}")

    def _converter(self, node, path, offset, all_parallel):
        child = self.value(
            node.child, _child_path(path, node.child, 0), offset, all_parallel
        )
        if isinstance(child, Power):
            i = v = 0.0
            p_in = child.watts
        else:
            i, v, p_in = _windowed_mpp(child, node)
        p_out = node.efficiency * p_in
        if node.max_power is not None:
            p_out = min(p_out, node.max_power)
        self.converters[path] = ConverterOutput(p_in, p_out, v, i)
        return Power(p_out)

    @staticmethod
    def _all_power(kids, path) -> bool:
        powers = [isinstance(k, Power) for k in kids]
        if any(powers) and not all(powers):
            raise ValueError(
                f"{path}: converter outputs and IV curves cannot be combined"
            )
        return all(powers)

    @staticmethod
    def _call(fn, path, *args):
        try:
            return fn(*args)
        except ParallelRangeError:
            raise
        except ValueError as err:
            raise ValueError(f"{path}: {err}") from err


def _child_path(path, child, i):
    return f"{path}/{child.name if isinstance(child, Module) else i}"


def _check_inputs(n_cells, irradiance, temperature):
    irr = np.asarray(irradiance, dtype=float)
    if irr.ndim != 1 or irr.size != n_cells:
        raise ValueError(
            f"irradiance must be 1-D with {n_cells} values, got shape {irr.shape}"
        )
    temp = np.asarray(temperature, dtype=float)
    if temp.ndim == 0:
        temp = np.full(n_cells, float(temp))
    elif temp.shape != (n_cells,):
        raise ValueError(
            f"temperature must be a scalar or {n_cells} values, got shape {temp.shape}"
        )
    return irr, temp


def cell_index_by_type(topology) -> dict[str, np.ndarray]:
    """Cell indices owned by modules of each module type."""
    out: dict[str, list] = {}
    for m in topology.modules:
        n = topology.module_type(m.module_type).n_cells
        out.setdefault(m.module_type, []).append(
            np.arange(m.first_cell, m.first_cell + n)
        )
    return {k: np.concatenate(v) for k, v in out.items()}


def evaluate_cells(topology, irradiance, temperature, n_points=600):
    """One grid for the tree and every cell's voltage on it.

    Returns ``(grid, voltages)`` with ``voltages`` of shape ``(n_cells, n_points)``.
    """
    irr, temp = _check_inputs(topology.n_cells, irradiance, temperature)
    by_type = cell_index_by_type(topology)
    grid = None
    for name, idx in by_type.items():
        g = cell_current_grid(
            topology.module_type(name).cell, irr[idx], temp[idx], n_points
        )
        if grid is None or g[-1] > grid[-1]:
            grid = g
    voltages = np.empty((topology.n_cells, n_points))
    for name, idx in by_type.items():
        voltages[idx] = cell_voltage_at_current(
            topology.module_type(name).cell, irr[idx], temp[idx], grid
        )
    return grid, voltages


def solve(topology, irradiance, temperature, n_points: int = 600) -> IVCurve:
    """IV curve of the whole topology at one time step.

    ``irradiance``: one value per cell (W/m2). ``temperature``: a scalar or one
    value per cell (degC). The maximum power point of the result is one MPPT on
    the whole array. Raises ``ValueError`` if the root is above converters; use
    ``solve_power`` then.
    """
    grid, voltages = evaluate_cells(topology, irradiance, temperature, n_points)
    ev = _Evaluator(voltages, grid, _types(topology), n_points)
    return ev.curve(topology.root, "root", [0], True)


def _types(topology):
    return {mt.name: mt for mt in topology.module_types}


@dataclass(frozen=True)
class ArrayPower:
    """Power of the whole topology at one time step.

    ``total``: W delivered by the root (its maximum power point when the root
    is a curve: one ideal MPPT). ``converters``: one entry per converter path.
    """

    total: float
    converters: dict


def solve_power(topology, irradiance, temperature, n_points: int = 600) -> ArrayPower:
    """Delivered power at one time step, with converters taken into account."""
    grid, voltages = evaluate_cells(topology, irradiance, temperature, n_points)
    ev = _Evaluator(voltages, grid, _types(topology), n_points)
    out = ev.value(topology.root, "root", [0], True)
    total = out.watts if isinstance(out, Power) else max_power_point(out)[2]
    return ArrayPower(float(total), ev.converters)


def module_powers(topology, irradiance, temperature, n_points: int = 600) -> dict:
    """Maximum power of each module on its own (W), keyed by module name.

    Their sum is the ideal module-level output; the difference to
    ``solve_power(...).total`` is the loss from wiring modules together.
    """
    grid, voltages = evaluate_cells(topology, irradiance, temperature, n_points)
    ev = _Evaluator(voltages, grid, _types(topology), n_points)
    return {
        m.name: max_power_point(ev.curve(m, m.name, [0], False))[2]
        for m in topology.modules
    }


@lru_cache(maxsize=256)
def module_type_mpp(module_type, irradiance=1000.0, temperature=25.0, n_points=600):
    """Maximum power point ``(i, v, p)`` of one module type alone, uniform conditions."""
    n = module_type.n_cells
    irr = np.full(n, float(irradiance))
    grid = cell_current_grid(module_type.cell, irr, temperature, n_points)
    v = cell_voltage_at_current(module_type.cell, irr, temperature, grid)
    ev = _Evaluator(v, grid, {}, n_points)
    return max_power_point(ev.curve(module_type.circuit, "circuit", [0], False))
