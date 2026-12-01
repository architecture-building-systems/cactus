"""Converters (phase 2b, plan docs/plans/build-v0.1.md, section 2)."""

import warnings

import numpy as np
import pytest
from topology_cases import TS, shaded, string_of, uniform

from cactus.electrical import max_power_point
from cactus.topology import (
    Converter,
    Module,
    Parallel,
    Series,
    Topology,
    TopologyWarning,
    count_components,
    from_json,
    module_powers,
    solve,
    solve_power,
    to_json,
)


def optimised_r2a(eff=0.985):
    mods = [Module(f"M{k:02d}", "teraslate-110", 24 * k) for k in range(12)]
    return Topology(
        (TS,), Series(tuple(Converter("optimiser", m, efficiency=eff) for m in mods))
    )


def per_string_mppt(window=None):
    a = string_of([f"A{k}" for k in range(7)], 0)
    b = string_of([f"B{k}" for k in range(5)], 168)
    return Topology(
        (TS,),
        Parallel(
            (Converter("mppt", a, window=window), Converter("mppt", b, window=window))
        ),
    )


def test_optimisers_sum_module_powers():
    t = optimised_r2a()
    result = solve_power(t, shaded(288), 25.0)
    modules = module_powers(t, shaded(288), 25.0)
    assert result.total == pytest.approx(0.985 * sum(modules.values()), rel=1e-12)
    assert len(result.converters) == 12
    assert modules["M01"] == pytest.approx(110.15, rel=1e-3)
    assert modules["M00"] < 0.7 * modules["M01"]


def test_optimisers_beat_central_mppt_when_shaded():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        t = optimised_r2a(eff=1.0)
    central = max_power_point(solve(string_r2a(), shaded(288), 25.0))[2]
    assert solve_power(t, shaded(288), 25.0).total > central


def string_r2a():
    return Topology((TS,), string_of([f"M{k:02d}" for k in range(12)], 0))


def test_mppt_per_string_beats_shared_bus():
    with warnings.catch_warnings():
        warnings.simplefilter(
            "error"
        )  # no unequal-count warning across independent MPPTs
        t = per_string_mppt()
    total = solve_power(t, shaded(288), 25.0).total
    assert total > 1138.45  # R2c: both strings on one bus
    a = solve_power(t, shaded(288), 25.0).converters
    assert set(a) == {"root/0", "root/1"}


def test_root_curve_power_is_one_mppt():
    t = string_r2a()
    assert solve_power(t, shaded(288), 25.0).total == pytest.approx(
        max_power_point(solve(t, shaded(288), 25.0))[2], rel=1e-12
    )


def test_window_warning_and_inverter_off():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        per_string_mppt(window=(40.0, 500.0))
    with pytest.warns(TopologyWarning, match="window"):
        t = per_string_mppt(window=(100.0, 500.0))
    out = solve_power(t, uniform(288), 25.0)
    # the 5-module string (Voc about 83 V) never reaches 100 V: that input is off
    assert out.converters["root/1"].output_power == 0.0
    assert out.converters["root/0"].output_power > 0.0


def test_power_clip():
    mods = [
        Converter(
            "microinverter",
            Module(f"M{k}", "teraslate-110", 24 * k),
            max_power=100.0,
            efficiency=0.96,
        )
        for k in range(3)
    ]
    t = Topology((TS,), Parallel(tuple(mods)))
    assert solve_power(t, uniform(72), 25.0).total == pytest.approx(300.0, rel=1e-12)


def test_current_limit():
    t = Topology(
        (TS,), Converter("optimiser", Module("M", "teraslate-110", 0), max_current=4.0)
    )
    c = solve_power(t, uniform(24), 25.0).converters["root"]
    assert c.current <= 4.0
    assert 4.0 * 15.0 < c.input_power <= 4.0 * 16.6


def test_mixed_values_raise():
    mods = [Module(f"M{k}", "teraslate-110", 24 * k) for k in range(2)]
    t = Topology((TS,), Series((Converter("optimiser", mods[0]), mods[1])))
    with pytest.raises(ValueError, match="cannot be combined"):
        solve_power(t, uniform(48), 25.0)
    with pytest.raises(ValueError, match="solve_power"):
        solve(optimised_r2a(), uniform(288), 25.0)


def test_converter_validation():
    m = Module("M", "teraslate-110", 0)
    for kw in (
        {"kind": "turbine"},
        {"efficiency": 0.0},
        {"efficiency": 1.1},
        {"window": (10.0, 5.0)},
        {"max_power": 0.0},
        {"max_current": -1.0},
    ):
        args = {"kind": "mppt", "child": m} | kw
        with pytest.raises(ValueError):
            Converter(**args)


def test_converter_count_and_json():
    t = optimised_r2a()
    c = count_components(t)
    assert c.converters == {"optimiser": 12}
    assert c.bypass_diodes == 24
    back = from_json(to_json(t))
    assert back == t
    assert solve_power(back, shaded(288), 25.0) == solve_power(t, shaded(288), 25.0)
    t2 = per_string_mppt(window=(40.0, 500.0))
    assert from_json(to_json(t2)) == t2
    assert np.isclose(
        solve_power(from_json(to_json(t2)), shaded(288), 25.0).total,
        solve_power(t2, shaded(288), 25.0).total,
    )
