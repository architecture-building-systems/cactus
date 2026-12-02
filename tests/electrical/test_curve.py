"""Combining curves (plan docs/plans/electrical-core.md, 4.3 and 10.5)."""

import numpy as np
import pytest
from pvlib import pvsystem, singlediode

from cactus.electrical import (
    IVCurve,
    bypass,
    cell_curves,
    current_grid,
    max_power_point,
    parallel,
    series,
)

GROUP_SIZE = 24


def pmp(curve):
    return max_power_point(curve)[2]


def string_of(curve, n):
    return series([curve] * n)


def test_series_identity(cell, grid):
    """Invariant 3: N identical cells in series give N times the cell voltage."""
    (one,) = cell_curves(cell, 1000.0, 25.0, grid)
    ten = series([one] * 10)
    np.testing.assert_allclose(ten.current, grid, rtol=0, atol=1e-12)
    np.testing.assert_allclose(ten.voltage, 10 * one.voltage, rtol=0, atol=1e-9)


def test_parallel_identity(unshaded):
    """Invariant 3: N identical strings in parallel give N times the current."""
    three = parallel([unshaded] * 3)
    i1, _, p1 = max_power_point(unshaded)
    i3, _, p3 = max_power_point(three)
    assert p3 == pytest.approx(3 * p1, rel=2e-4)
    # The exact maximum of a piecewise-linear curve may sit anywhere on the flat
    # top: compare the currents within one step of the resampled grid (changed
    # 2026-12-02 with the exact max_power_point; before, rel 1e-3).
    step = float(np.max(np.diff(three.current)))
    assert abs(i3 - 3 * i1) <= step


def _current_at(curve, v):
    strict = curve.voltage - 1e-9 * (curve.current - curve.current[0])
    return np.interp(v, strict[::-1], curve.current[::-1])


def test_parallel_identity_full_curve(unshaded):
    """Invariant 3: N identical strings in parallel give N times the current at
    every voltage (Justin, 2026-11-11: relative tolerance 1e-3)."""
    three = parallel([unshaded] * 3)
    v_oc = np.interp(0.0, unshaded.current, unshaded.voltage)
    v = np.linspace(0.0, 0.99 * v_oc, 200)
    np.testing.assert_allclose(
        _current_at(three, v), 3 * _current_at(unshaded, v), rtol=1e-3
    )


def test_module_matches_pvlib(d001_module, unshaded):
    m = d001_module
    module = parallel([unshaded, unshaded])
    values = pvsystem.calcparams_desoto(
        1000.0,
        25.0,
        alpha_sc=m["alpha_sc"],
        a_ref=m["a_ref"],
        I_L_ref=m["I_L_ref"],
        I_o_ref=m["I_o_ref"],
        R_sh_ref=m["R_sh_ref"],
        R_s=m["R_s"],
        EgRef=1.121,
        dEgdT=-0.0002677,
    )
    p_ref = float(singlediode.bishop88_mpp(*values)[2])
    assert p_ref == pytest.approx(451.03, abs=0.01)
    assert pmp(module) == pytest.approx(p_ref, rel=5e-4)


def test_bypass_per_group(cell, grid, unshaded):
    """Invariant 1: the bypass diode clips the group it spans, inside the series sum."""
    irradiance = np.full(72, 1000.0)
    irradiance[0] = 200.0
    curves = cell_curves(cell, irradiance, 25.0, grid)
    groups = [
        bypass(series(curves[g * GROUP_SIZE : (g + 1) * GROUP_SIZE])) for g in range(3)
    ]
    shaded = series(groups)
    ratio = pmp(shaded) / pmp(unshaded)
    assert 0.650 <= ratio <= 0.660
    assert groups[0].voltage.min() >= -0.5


def test_power_bound(cell, grid, substring):
    """Invariant 4: an assembly never exceeds the sum of its parts' maximum powers."""
    rng = np.random.default_rng(0)
    for _ in range(50):
        irradiance = rng.uniform(0, 1100, 72)
        parts = sum(pmp(c) for c in cell_curves(cell, irradiance, 25.0, grid))
        assert pmp(substring(irradiance)) <= parts + 1e-6


def test_unequal_parallel_strings(unshaded):
    array = parallel([string_of(unshaded, 4), string_of(unshaded, 11)])
    ratio = pmp(array) / (15 * pmp(unshaded))
    assert 0.53 <= ratio <= 0.58


def test_equal_parallel_strings(unshaded):
    array = parallel([string_of(unshaded, 10)] * 5)
    ratio = pmp(array) / (50 * pmp(unshaded))
    assert ratio == pytest.approx(1.0, rel=1e-3)


def test_series_of_parallel(unshaded):
    tier = parallel([unshaded, unshaded])
    stack = series([tier, tier])
    assert pmp(stack) == pytest.approx(4 * pmp(unshaded), rel=5e-4)


def test_series_needs_shared_range():
    """Invariant 2: no silent extrapolation when the current ranges do not cover zero."""
    a = IVCurve(np.array([-1.0, 1.0, 2.0]), np.array([1.0, 0.5, 0.0]))
    b = IVCurve(np.array([0.5, 1.5, 3.0]), np.array([1.0, 0.5, 0.0]))
    with pytest.raises(ValueError):
        series([a, b])
    with pytest.raises(ValueError):
        series([])


def test_parallel_needs_shared_range():
    """Invariant 2: parallel raises if the operands share no positive voltage."""
    current = np.array([0.0, 1.0, 2.0])
    dead = IVCurve(current, np.array([0.0, -0.5, -1.0]))
    with pytest.raises(ValueError):
        parallel([dead, dead])
    high = IVCurve(current, np.array([3.0, 2.5, 2.0]))
    low = IVCurve(current, np.array([1.0, 0.5, 0.0]))
    with pytest.raises(ValueError):
        parallel([high, low])
    with pytest.raises(ValueError):
        parallel([])


def test_ivcurve_validation():
    with pytest.raises(ValueError):
        IVCurve(np.array([0.0, 2.0, 1.0]), np.array([1.0, 0.5, 0.0]))
    with pytest.raises(ValueError):
        IVCurve(np.array([0.0, 1.0, 2.0]), np.array([0.0, 0.5, 1.0]))
    with pytest.raises(ValueError):
        IVCurve(np.array([0.0, 1.0, 2.0]), np.array([1.0, 0.0]))


def test_mpp_of_dead_curve():
    dead = IVCurve(np.array([-1.0, 0.0, 1.0, 2.0]), np.array([0.0, -0.1, -0.2, -0.5]))
    assert max_power_point(dead) == (0.0, 0.0, 0.0)


# Addendum A (plan section 10.5): grids.


def test_current_grid():
    g = current_grid(-3.0, 9.0, 600)
    assert g.size == 600
    assert np.all(np.diff(g) > 0)
    assert g[0] == -3.0
    assert g[-1] == 9.0
    assert np.count_nonzero(g == 0.0) == 1
    assert np.count_nonzero(g < 0.0) == 150


def test_current_grid_one_sided():
    np.testing.assert_array_equal(current_grid(0.0, 9.0, 10), np.linspace(0.0, 9.0, 10))
    np.testing.assert_array_equal(current_grid(1.0, 2.0, 5), np.linspace(1.0, 2.0, 5))


def test_current_grid_errors():
    with pytest.raises(ValueError):
        current_grid(-3.0, 9.0, 2)
    with pytest.raises(ValueError):
        current_grid(1.0, 1.0, 600)
    with pytest.raises(ValueError):
        current_grid(2.0, 1.0, 600)


def test_combined_grids_contain_zero(cell, grid, unshaded):
    """Invariant 2: every grid built when combining contains 0 A."""
    (one,) = cell_curves(cell, 1000.0, 25.0, grid)
    tier = parallel([unshaded] * 3)
    for curve in (series([one] * 10), tier, series([tier, tier])):
        assert curve.current.size == 600
        assert np.count_nonzero(curve.current == 0.0) == 1


def test_mpp_is_a_point_on_the_curve_at_a_kink():
    """At a bypass kink the best sample's neighbours straddle the bend; the
    maximum must be a point of the piecewise-linear curve (P = I V), never
    above it (found in plan docs/plans/report-maps.md, build report)."""
    curve = IVCurve(
        np.array([0.0, 0.90693292, 0.93618882, 0.96544472, 1.0]),
        np.array([16.0, 15.44978446, 15.39236029, 10.78338419, 0.0]),
    )
    i, v, p = max_power_point(curve)
    assert p == pytest.approx(i * v, rel=1e-12)
    t = np.linspace(0.0, 1.0, 100001)
    dense = max(
        float(np.max((a0 + t * (a1 - a0)) * (b0 + t * (b1 - b0))))
        for a0, a1, b0, b1 in zip(
            curve.current[:-1], curve.current[1:], curve.voltage[:-1], curve.voltage[1:]
        )
    )
    assert p == pytest.approx(dense, rel=1e-8)
    assert p < 14.5
