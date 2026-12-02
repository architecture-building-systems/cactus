"""IV curves and how they combine.

Every element (cell, diode group, module, string, array) is an ``IVCurve``:
voltage sampled on a strictly increasing current grid. Series connection adds
voltages at equal current; parallel connection adds currents at equal voltage.

No function here lets ``np.interp`` repeat an end value: every interpolation
is evaluated inside the range covered by its sample points. Every current grid
is built by ``current_grid`` and contains 0 A, so open-circuit voltage is read
at a grid point.

Units: current A, voltage V, power W.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

#: Allowed upward step in voltage (V) between neighbouring samples.
VOLTAGE_NOISE = 1e-9


@dataclass(frozen=True, eq=False)
class IVCurve:
    """Voltage of an element on a strictly increasing current grid."""

    current: np.ndarray
    voltage: np.ndarray

    def __post_init__(self):
        current = np.asarray(self.current, dtype=float)
        voltage = np.asarray(self.voltage, dtype=float)
        if current.ndim != 1 or voltage.ndim != 1:
            raise ValueError("current and voltage must be 1-D arrays")
        if current.size != voltage.size:
            raise ValueError(
                f"current and voltage differ in length ({current.size} and "
                f"{voltage.size})"
            )
        if current.size < 2:
            raise ValueError("a curve needs at least 2 points")
        if not np.all(np.isfinite(current)) or not np.all(np.isfinite(voltage)):
            raise ValueError("current and voltage must be finite")
        if not np.all(np.diff(current) > 0):
            raise ValueError("current must be strictly increasing")
        if not np.all(np.diff(voltage) <= VOLTAGE_NOISE):
            raise ValueError("voltage must not increase with current")
        object.__setattr__(self, "current", current)
        object.__setattr__(self, "voltage", voltage)

    @classmethod
    def _trusted(cls, current: np.ndarray, voltage: np.ndarray) -> "IVCurve":
        """Build without validation. Only for results that are valid by
        construction (a sum of valid curves on a shared grid)."""
        curve = object.__new__(cls)
        object.__setattr__(curve, "current", current)
        object.__setattr__(curve, "voltage", voltage)
        return curve


def current_grid(lo: float, hi: float, n_points: int = 600) -> np.ndarray:
    """Current grid of ``n_points`` from ``lo`` to ``hi`` that contains 0 A exactly.

    Spacing is uniform on each side of zero. If the range does not straddle
    zero the grid is a plain ``linspace``.
    """
    if n_points < 3:
        raise ValueError(f"n_points must be >= 3, got {n_points}")
    if not lo < hi:
        raise ValueError(f"need lo < hi, got {lo} and {hi}")
    if lo < 0.0 < hi:
        n_neg = min(n_points - 2, max(1, round((n_points - 1) * -lo / (hi - lo))))
        negative = np.linspace(lo, 0.0, n_neg, endpoint=False)
        return np.concatenate([negative, np.linspace(0.0, hi, n_points - n_neg)])
    return np.linspace(lo, hi, n_points)


def bypass(curve: IVCurve, diode_voltage: float = 0.5) -> IVCurve:
    """Ideal bypass diode across the group of cells that ``curve`` describes.

    Voltage is floored at ``-diode_voltage``. Apply it to the group the diode
    spans, before that group is added in series with others (invariant 1).
    """
    if diode_voltage < 0:
        raise ValueError(f"diode_voltage must be >= 0, got {diode_voltage}")
    return IVCurve(curve.current, np.maximum(curve.voltage, -diode_voltage))


def blocking(
    curve: IVCurve, forward_voltage: float = 0.5, reverse_voltage: float = 1000.0
) -> IVCurve:
    """Ideal blocking diode in series with ``curve``.

    Above the curve's open-circuit voltage the diode blocks: the result leaks
    at most ``1e-6`` of the curve's top current up to ``reverse_voltage``
    above the open-circuit voltage, so it never limits the voltage range a
    ``parallel`` connection shares. The curve's own reverse-bias samples are
    dropped. At non-negative current the voltage is the curve's minus
    ``forward_voltage``. ``curve.current`` must contain 0.0 A.
    """
    if forward_voltage < 0:
        raise ValueError(f"forward_voltage must be >= 0, got {forward_voltage}")
    if reverse_voltage <= 0:
        raise ValueError(f"reverse_voltage must be > 0, got {reverse_voltage}")
    if curve.current[-1] <= 0:
        raise ValueError("a blocked curve needs positive current")
    zero = np.flatnonzero(curve.current == 0.0)
    if zero.size != 1:
        raise ValueError("a blocked curve's current must contain 0.0 A")
    k = int(zero[0])
    leak = 1e-6 * curve.current[-1]
    current = np.concatenate([[-leak], curve.current[k:]])
    voltage = np.concatenate(
        [[curve.voltage[k] + reverse_voltage], curve.voltage[k:] - forward_voltage]
    )
    return IVCurve(current, voltage)


def series(curves: Sequence[IVCurve], n_points: int = 600) -> IVCurve:
    """Curves in series: voltages added at equal current.

    The common current grid covers only the range all operands share, which
    must include zero current and some positive current.
    """
    curves = list(curves)
    if not curves:
        raise ValueError("series needs at least one curve")
    if len(curves) == 1:
        return curves[0]
    lo = max(c.current[0] for c in curves)
    hi = min(c.current[-1] for c in curves)
    if not lo <= 0 < hi:
        raise ValueError(
            f"the operands' shared current range [{lo}, {hi}] A does not include "
            "zero and positive current"
        )
    grid = current_grid(lo, hi, n_points)
    if all(
        c.current.size == grid.size and np.array_equal(c.current, grid) for c in curves
    ):
        # Every operand is already on this grid: adding voltages is exact.
        return IVCurve._trusted(grid, np.sum([c.voltage for c in curves], axis=0))
    # grid lies inside every operand's current range: no end value is repeated.
    voltage = sum(np.interp(grid, c.current, c.voltage) for c in curves)
    return IVCurve(grid, voltage)


def _strictly_decreasing(values: np.ndarray) -> np.ndarray:
    """``values`` made strictly decreasing with the smallest change floats allow.

    Removes upward noise, then lowers sample k by k steps of a few units in the
    last place of the largest magnitude, so flat parts (a bypass floor, the
    breakdown floor) can be inverted.
    """
    monotone = np.minimum.accumulate(values)
    step = 4.0 * np.finfo(float).eps * max(1.0, float(np.max(np.abs(monotone))))
    return monotone - step * np.arange(monotone.size)


def _current_at_voltage(curve: IVCurve, v_grid: np.ndarray) -> np.ndarray:
    """Current of ``curve`` at increasing voltages inside its voltage range."""
    strict = _strictly_decreasing(curve.voltage)
    v = np.clip(v_grid, strict[-1], strict[0])
    return np.interp(v, strict[::-1], curve.current[::-1])


def parallel(curves: Sequence[IVCurve], n_points: int = 600) -> IVCurve:
    """Curves in parallel: currents added at equal voltage.

    Only the voltage range all operands share is used; it must include
    positive voltage.
    """
    curves = list(curves)
    if not curves:
        raise ValueError("parallel needs at least one curve")
    if len(curves) == 1:
        return curves[0]
    v_lo = max(c.voltage.min() for c in curves)
    v_hi = min(c.voltage.max() for c in curves)
    if v_hi <= 0 or v_lo >= v_hi:
        raise ValueError(
            f"the operands' shared voltage range [{v_lo}, {v_hi}] V does not "
            "include positive voltage"
        )
    v_grid = np.unique(np.concatenate([np.clip(c.voltage, v_lo, v_hi) for c in curves]))
    # v_grid lies inside every operand's voltage range: no end value is repeated.
    total = sum(_current_at_voltage(c, v_grid) for c in curves)
    # total falls as voltage rises; reverse so current increases.
    falling = _strictly_decreasing(total)
    grid = current_grid(falling[-1], falling[0], n_points)
    # grid lies inside the summed current's range: no end value is repeated.
    return IVCurve(grid, np.interp(grid, falling[::-1], v_grid[::-1]))


def max_power_point(curve: IVCurve) -> tuple[float, float, float]:
    """Current, voltage and power at the maximum power point.

    The curve is piecewise linear between its samples, so power along each
    segment is a quadratic in the segment parameter; the maximum is taken
    exactly over all segments whose ends both have non-negative current and
    voltage. The result is a point on the curve: power equals current times
    voltage. (A parabola through the best sample and its neighbours, used
    before, overshoots at bypass kinks.) Returns ``(0.0, 0.0, 0.0)`` if no
    point has positive power.
    """
    current, voltage = curve.current, curve.voltage
    valid = (current >= 0) & (voltage >= 0)
    power = np.where(valid, current * voltage, 0.0)
    k = int(np.argmax(power))
    if power[k] <= 0:
        return 0.0, 0.0, 0.0
    best = (float(current[k]), float(voltage[k]), float(power[k]))
    seg = valid[:-1] & valid[1:]
    i0, v0 = current[:-1][seg], voltage[:-1][seg]
    di, dv = np.diff(current)[seg], np.diff(voltage)[seg]
    # p(t) = (i0 + t di)(v0 + t dv); interior maximum where p'(t) = 0 and p'' < 0
    a = di * dv
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(a < 0, -(i0 * dv + v0 * di) / (2 * a), -1.0)
    inside = (t > 0) & (t < 1)
    if np.any(inside):
        ti = t[inside]
        ii = i0[inside] + ti * di[inside]
        vi = v0[inside] + ti * dv[inside]
        pi = ii * vi
        j = int(np.argmax(pi))
        if pi[j] > best[2]:
            best = (float(ii[j]), float(vi[j]), float(pi[j]))
    return best
