"""Each module's share at the solved operating point (plan docs/plans/report-maps.md,
3.4; invariant 9)."""

import numpy as np
import pytest
from topology_cases import TS, d001_physical, r2a, r2bc, rc, string_of

from cactus.topology import (
    Converter,
    Module,
    Parallel,
    Topology,
    solve_detail,
    solve_power,
)
from cactus.topology.build import module_converters, string_inverters


def _mods(n, prefix="M"):
    return [Module(f"{prefix}{k:02d}", "teraslate-110", 24 * k) for k in range(n)]


def central(n_strings=3, length=4, eff=0.96):
    strings = [
        string_of([f"S{s}M{k}" for k in range(length)], 24 * length * s)
        for s in range(n_strings)
    ]
    return Topology((TS,), Converter("mppt", Parallel(tuple(strings)), efficiency=eff))


def per_string(n_strings=3, length=4, eff=0.97):
    strings = [
        string_of([f"S{s}M{k}" for k in range(length)], 24 * length * s)
        for s in range(n_strings)
    ]
    return Topology((TS,), string_inverters(strings, efficiency=eff))


def optimisers(n=6):
    inner = module_converters(_mods(n), efficiency=0.985)
    return Topology((TS,), Converter("mppt", inner, efficiency=0.97))


CASES = {
    "r2a": r2a,
    "r2b": lambda: r2bc(False),
    "r2c": lambda: r2bc(True),
    "rc_open": lambda: rc(False),
    "rc_blocked": lambda: rc(True),
    "d001": d001_physical,
    "central": central,
    "per_string": per_string,
    "optimisers": optimisers,
}


def _patterns(n):
    rng = np.random.default_rng(42)
    a = rng.uniform(50, 1000, n)
    b = np.full(n, 900.0)
    b[rng.choice(n, n // 5, replace=False)] = rng.uniform(20, 300, n // 5)
    return [a, b]


@pytest.mark.parametrize("name", list(CASES))
def test_module_shares_add_up(name):
    """Invariant 9: within each converter (or the root curve) the modules' DC
    power sums to the input power plus blocking-diode losses; the delivered
    shares sum to the array power."""
    topo = CASES[name]()
    for irr in _patterns(topo.n_cells):
        d = solve_detail(topo, irr, 35.0)
        ref = solve_power(topo, irr, 35.0)
        assert d.power.total == pytest.approx(ref.total, rel=1e-12)
        assert d.delivered.sum() == pytest.approx(d.power.total, rel=1e-9)
        for region, p_in in d.region_input.items():
            idx = [k for k, r in enumerate(d.region_of) if r == region]
            dc = d.dc[idx].sum()
            assert dc == pytest.approx(p_in + d.diode_loss[region], rel=1e-6)
        assert np.all(d.dc <= d.ideal * (1 + 1e-9) + 1e-9)


def test_uniform_string_runs_every_module_at_its_ideal():
    topo = r2a()
    d = solve_detail(topo, np.full(topo.n_cells, 1000.0), 25.0)
    np.testing.assert_allclose(d.dc, d.ideal, rtol=1e-3)


def _string_with_dim(level):
    topo = Topology((TS,), string_of(["A", "B", "C", "D"], 0))
    irr = np.full(topo.n_cells, 1000.0)
    irr[72:96] = 1000.0 * level  # module D
    return solve_detail(topo, irr, 25.0)


def test_mildly_dim_module_drags_its_string():
    d = _string_with_dim(0.85)
    assert np.all(d.dc[:3] < 0.95 * d.ideal[:3])
    assert d.dc[3] < d.ideal[3]


def test_deeply_dim_module_is_bypassed():
    """At 20 % the dim module's bypass diodes conduct: the string runs at the
    bright modules' current, they reach their ideal, the dim module's terminal
    power is negative (two diodes forward biased)."""
    d = _string_with_dim(0.2)
    np.testing.assert_allclose(d.dc[:3], d.ideal[:3], rtol=1e-6)
    assert d.dc[3] < 0
