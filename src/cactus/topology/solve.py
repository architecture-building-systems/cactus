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
from ..electrical.curve import _current_at_voltage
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

    def __init__(self, voltages, grid, module_types, n_points, keep=False):
        self.v = voltages  # (n_cells, n_points)
        self.grid = grid
        self.types = module_types
        self.n = n_points
        self.converters: dict[str, ConverterOutput] = {}
        # keep=True stores every curve by path, for the operating-point walk
        self.keep = keep
        self.curves: dict[str, IVCurve] = {}

    def curve(self, node, path: str, offset: list, all_parallel: bool) -> IVCurve:
        out = self.value(node, path, offset, all_parallel)
        if isinstance(out, Power):
            raise ValueError(
                f"{path}: this subtree ends in converters; use solve_power"
            )
        return out

    def value(self, node, path: str, offset: list, all_parallel: bool):
        out = self._value(node, path, offset, all_parallel)
        if self.keep and isinstance(out, IVCurve):
            self.curves[path] = out
        return out

    def _value(self, node, path: str, offset: list, all_parallel: bool):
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


def _voltage_at(curve: IVCurve, current: float, path: str) -> float:
    """Voltage of ``curve`` at ``current``; raises outside its current range."""
    c = curve.current
    tol = 1e-9 * max(1.0, abs(c[-1]))
    if not c[0] - tol <= current <= c[-1] + tol:
        raise ValueError(
            f"{path}: operating current {current} A lies outside the curve's range "
            f"[{c[0]}, {c[-1]}] A"
        )
    return float(np.interp(current, c, curve.voltage))


def _current_at(curve: IVCurve, voltage: float, path: str) -> float:
    """Current of ``curve`` at ``voltage``; raises outside its voltage range."""
    v = curve.voltage
    tol = 1e-9 * max(1.0, float(np.max(np.abs(v))))
    if not v.min() - tol <= voltage <= v.max() + tol:
        raise ValueError(
            f"{path}: operating voltage {voltage} V lies outside the curve's range "
            f"[{v.min()}, {v.max()}] V"
        )
    return float(_current_at_voltage(curve, np.array([voltage]))[0])


class _Walker:
    """Passes each operating point down the tree to the modules (plan
    docs/plans/report-maps.md, 3.4). Series children share the current,
    parallel children share the voltage; a converter starts again at its own
    operating point. ``out[name] = (dc_w, ratio, region)``: module power at
    its terminals, the product of output/input ratios of the converters above,
    and the curve region (converter path, or ``root``) it sits in.
    ``diode_loss[region]``: power in blocking diodes of strings in that region
    (current x forward voltage)."""

    def __init__(self, ev: "_Evaluator"):
        self.ev = ev
        self.out: dict[str, tuple[float, float, str]] = {}
        self.diode_loss: dict[str, float] = {}
        self.region = "root"

    def walk(self, node, path, op, ratio):
        ev = self.ev
        if isinstance(node, Converter):
            c = ev.converters[path]
            r = c.output_power / c.input_power if c.input_power > 0 else 0.0
            child_path = _child_path(path, node.child, 0)
            child_op = None
            if child_path in ev.curves:
                child_op = (c.current, c.voltage)
                self.region = path
                self.diode_loss.setdefault(path, 0.0)
            self.walk(node.child, child_path, child_op, ratio * r)
            return
        if isinstance(node, Module):
            if op is None:
                raise ValueError(f"{path}: module without an operating point")
            self.out[node.name] = (op[0] * op[1], ratio, self.region)
            return
        if isinstance(node, (Series, Parallel)):
            paths = [_child_path(path, ch, i) for i, ch in enumerate(node.children)]
            if op is None:
                for ch, p in zip(node.children, paths, strict=True):
                    self.walk(ch, p, None, ratio)
                return
            curves = [ev.curves[p] for p in paths]
            if isinstance(node, Series):
                current = self._series_current(node, curves, op[0], path)
                if node.blocking is not None and op[0] > 0:
                    loss = op[0] * node.blocking.forward_voltage
                    self.diode_loss[self.region] = (
                        self.diode_loss.get(self.region, 0.0) + loss
                    )
                for ch, p, cv in zip(node.children, paths, curves, strict=True):
                    self.walk(ch, p, (current, _voltage_at(cv, current, p)), ratio)
            else:
                for ch, p, cv in zip(node.children, paths, curves, strict=True):
                    self.walk(ch, p, (_current_at(cv, op[1], p), op[1]), ratio)
            return
        raise ValueError(
            f"{path}: cannot pass an operating point to {type(node).__name__}"
        )

    @staticmethod
    def _series_current(node, curves, current, path):
        """Current through the children of a series node at ``current``."""
        lo = max(c.current[0] for c in curves)
        if node.blocking is not None and current < lo:
            # blocked: the leak current is below the children's range; ~0 W
            current = lo
        if node.bypass is not None:
            vf = node.bypass.forward_voltage
            total = sum(_voltage_at(c, current, path) for c in curves)
            if total < -vf:
                # the diode carries the rest: children run where their sum is -vf
                hi = min(c.current[-1] for c in curves)
                grid = np.unique(
                    np.concatenate(
                        [
                            c.current[(c.current >= lo) & (c.current <= hi)]
                            for c in curves
                        ]
                    )
                )
                volts = sum(np.interp(grid, c.current, c.voltage) for c in curves)
                summed = IVCurve(grid, np.minimum.accumulate(volts))
                current = _current_at(summed, -vf, path)
        return current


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


@dataclass(frozen=True)
class ModuleDetail:
    """One time step with each module's share (plan docs/plans/report-maps.md).

    Arrays are in topology module order (W). ``dc``: power at each module's
    terminals at the solved operating point. ``delivered``: each module's share
    of what the array delivers: within each converter (or the root curve) the
    input power is split in proportion to ``dc`` (so blocking-diode losses fall
    on the modules of that converter), then multiplied by the output/input
    ratio of every converter above; sums to ``power.total``. ``ideal``: each
    module at its own maximum power point. ``region_input`` and
    ``diode_loss``: per converter path (or ``root``), the input power at the
    operating point and the blocking-diode loss; invariant 9: the ``dc`` of a
    region's modules sums to the two together. ``region_of``: each module's
    region.
    """

    power: ArrayPower
    dc: np.ndarray
    delivered: np.ndarray
    ideal: np.ndarray
    region_input: dict
    diode_loss: dict
    region_of: tuple


def solve_detail(
    topology, irradiance, temperature, n_points: int = 600
) -> ModuleDetail:
    """``solve_power`` plus each module's operating and ideal power."""
    grid, voltages = evaluate_cells(topology, irradiance, temperature, n_points)
    ev = _Evaluator(voltages, grid, _types(topology), n_points, keep=True)
    out = ev.value(topology.root, "root", [0], True)
    walker = _Walker(ev)
    if isinstance(out, Power):
        total = out.watts
        walker.walk(topology.root, "root", None, 1.0)
        region_input = {}
    else:
        i, v, total = max_power_point(out)
        walker.diode_loss["root"] = 0.0
        walker.walk(topology.root, "root", (i, v), 1.0)
        region_input = {"root": total}
    for path, c in ev.converters.items():
        if path in walker.diode_loss:
            region_input[path] = c.input_power
    paths = {}
    for path, node, _ in _module_paths(topology.root, "root"):
        paths[node.name] = path
    names = [m.name for m in topology.modules]
    dc = np.array([walker.out[n][0] for n in names])
    ratio = np.array([walker.out[n][1] for n in names])
    region = tuple(walker.out[n][2] for n in names)
    ideal = np.array([max_power_point(ev.curves[paths[n]])[2] for n in names])
    share = np.zeros(len(names))
    for reg, p_in in region_input.items():
        idx = [k for k, r in enumerate(region) if r == reg]
        total_dc = float(dc[idx].sum())
        if total_dc > 0 and p_in > 0:
            share[idx] = dc[idx] / total_dc * p_in
    return ModuleDetail(
        ArrayPower(float(total), ev.converters),
        dc,
        share * ratio,
        ideal,
        region_input,
        dict(walker.diode_loss),
        region,
    )


def _module_paths(node, path):
    if isinstance(node, Module):
        yield path, node, None
    elif isinstance(node, Converter):
        yield from _module_paths(node.child, _child_path(path, node.child, 0))
    elif isinstance(node, (Series, Parallel)):
        for i, ch in enumerate(node.children):
            yield from _module_paths(ch, _child_path(path, ch, i))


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
