"""Topology: nodes, solve, checks, count, JSON (plan docs/plans/topology.md, 5.3)."""

import dataclasses
import importlib
import json
import warnings

import numpy as np
import pytest
from pvlib import pvsystem, singlediode
from topology_cases import (
    D001,
    TERASLATE,
    TS,
    d001_physical,
    make_teraslate,
    r2a,
    r2bc,
    rc,
    shaded,
    string_of,
    uniform,
)

from cactus.electrical import (
    blocking,
    bypass,
    cell_current_grid,
    cell_curves,
    max_power_point,
    series,
)
from cactus.topology import (
    Cells,
    Diode,
    Module,
    ModuleType,
    Parallel,
    ParallelRangeError,
    Series,
    Topology,
    TopologyWarning,
    check_topology,
    count_components,
    from_dict,
    from_json,
    module_type_mpp,
    solve,
    to_dict,
    to_json,
)

solve_module = importlib.import_module("cactus.topology.solve")

pmp = lambda c: max_power_point(c)[2]
at0 = lambda c: float(np.interp(0.0, c.current, c.voltage))


def pvlib_pmp(values, g=1000.0):
    v = pvsystem.calcparams_desoto(
        g,
        25.0,
        alpha_sc=values["alpha_sc"],
        a_ref=values["a_ref"],
        I_L_ref=values["I_L_ref"],
        I_o_ref=values["I_o_ref"],
        R_sh_ref=values["R_sh_ref"],
        R_s=values["R_s"],
        EgRef=1.121,
        dEgdT=-0.0002677,
    )
    return float(singlediode.bishop88_mpp(*v)[2])


def five_modules():
    cell = TS.cell
    irr = np.full(120, 1000.0)
    grid = cell_current_grid(cell, irr, 25.0)
    curves = cell_curves(cell, irr, 25.0, grid)
    groups = [bypass(series(curves[12 * k : 12 * (k + 1)])) for k in range(10)]
    return series(groups)


# --- blocking -------------------------------------------------------------------


def test_blocking_shape():
    c = five_modules()
    b = blocking(c)
    k = int(np.flatnonzero(c.current == 0.0)[0])
    assert b.current[0] == pytest.approx(-1e-6 * c.current[-1])
    assert b.voltage[0] == pytest.approx(c.voltage[k] + 1000.0)
    np.testing.assert_array_equal(b.voltage[1:], c.voltage[k:] - 0.5)


def test_blocking_power():
    c = five_modules()
    assert pmp(c) == pytest.approx(550.77, rel=5e-4)
    assert pmp(blocking(c)) == pytest.approx(546.72, rel=5e-4)


def test_blocking_errors():
    c = five_modules()
    with pytest.raises(ValueError):
        blocking(c, forward_voltage=-0.1)
    with pytest.raises(ValueError):
        blocking(c, reverse_voltage=0.0)
    from cactus.electrical import IVCurve

    with pytest.raises(ValueError):
        blocking(IVCurve(np.array([-1.0, 0.5, 1.0]), np.array([2.0, 1.0, 0.0])))


# --- nodes ----------------------------------------------------------------------


def test_diode_cells_module_validation():
    bad = [
        lambda: Diode(forward_voltage=-0.1),
        lambda: Diode(reverse_voltage=0.0),
        lambda: Diode(forward_voltage=float("nan")),
        lambda: Cells(0),
        lambda: Cells(True),
        lambda: Cells(2.0),
        lambda: Module("", "t", 0),
        lambda: Module("m", "", 0),
        lambda: Module("m", "t", -1),
        lambda: Module("m", "t", True),
    ]
    for make in bad:
        with pytest.raises(ValueError):
            make()


def test_topology_validation():
    m = lambda name, first: Module(name, "teraslate-110", first)
    bad = [
        lambda: Topology((TS,), Series((m("a", 0), m("b", 12)))),  # overlap
        lambda: Topology((TS,), Series((m("a", 0), m("b", 30)))),  # gap
        lambda: Topology((TS,), Module("a", "nope", 0)),  # unknown type
        lambda: Topology((TS,), Series((m("a", 0), m("a", 24)))),  # duplicate name
        lambda: Topology((TS,), Series((m("a", 0), Cells(3)))),  # Cells in root
        lambda: ModuleType(
            "x", TS.cell, Series((Module("a", "t", 0),))
        ),  # Module in circuit
        lambda: Parallel((m("a", 0),)),
        lambda: Series(()),
        lambda: Topology((TS, TS), m("a", 0)),  # duplicate type
    ]
    for make in bad:
        with pytest.raises(ValueError):
            make()


# --- solve ----------------------------------------------------------------------


def test_module_alone():
    t = Topology((TS,), Module("M", "teraslate-110", 0))
    c = solve(t, uniform(24), 25.0)
    assert pmp(c) == pytest.approx(110.160, rel=5e-4)
    assert at0(c) == pytest.approx(16.600, abs=0.01)


def test_r2a_uniform():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        t = r2a()
    c = solve(t, uniform(288), 25.0)
    assert pmp(c) == pytest.approx(1321.92, rel=5e-4)
    assert at0(c) == pytest.approx(199.20, abs=0.01)


def test_r2a_shaded_block():
    curve = solve(r2a(), shaded(288), 25.0)
    i, _, p = max_power_point(curve)
    assert p == pytest.approx(1262.79, rel=5e-4)
    # current at the maximum of the sampled curve: within one grid step of the
    # smooth value (changed 2026-12-02 with the exact max_power_point; was 0.01 A)
    assert abs(i - 8.099) <= float(np.max(np.diff(curve.current)))


def test_r2b_blocked():
    _, v, p = max_power_point(solve(r2bc(True), shaded(288), 25.0))
    assert p == pytest.approx(1130.37, rel=1e-3)
    assert v == pytest.approx(69.97, abs=0.3)


def test_r2c_unblocked():
    c = solve(r2bc(False), shaded(288), 25.0)
    assert pmp(c) == pytest.approx(1138.45, rel=1e-3)
    assert c.current[0] > 0


def test_r2_blocking_difference():
    diff = pmp(solve(r2bc(False), shaded(288), 25.0)) - pmp(
        solve(r2bc(True), shaded(288), 25.0)
    )
    assert diff == pytest.approx(8.08, abs=1.0)


def rc_irradiance():
    g = np.full(1008, 1000.0)
    g[960:] = 0.0
    return g


def test_parallel_range_error():
    """Invariant 2: a range-bound maximum power point raises."""
    with pytest.raises(ParallelRangeError, match="root"):
        solve(rc(False), rc_irradiance(), 25.0)


def test_parallel_range_blocked():
    assert pmp(solve(rc(True), rc_irradiance(), 25.0)) == pytest.approx(
        4406.16, rel=5e-4
    )


def test_d001_physical_module():
    c = solve(d001_physical(), uniform(144), 25.0)
    assert pmp(c) == pytest.approx(pvlib_pmp(D001), rel=5e-4)
    assert pvlib_pmp(D001) == pytest.approx(451.03, abs=0.01)


def test_input_shape_errors():
    t = r2a()
    with pytest.raises(ValueError):
        solve(t, np.full(287, 1000.0), 25.0)
    with pytest.raises(ValueError):
        solve(t, uniform(288), np.array([25.0, 25.0]))


def test_error_names_node():
    a = string_of([f"A{k}" for k in range(7)], 0)
    b = string_of([f"B{k}" for k in range(5)], 168)
    t = Topology((TS,), Series((Parallel((a, b)), Module("X", "teraslate-110", 288))))
    with pytest.raises(ValueError) as err:
        solve(t, uniform(312), 25.0)
    assert not isinstance(err.value, ParallelRangeError)
    assert str(err.value).startswith("root")


def test_module_rated_current():
    i, _, p = module_type_mpp(TS)
    # within one step of the module's 600-point cell grid (changed 2026-12-02
    # with the exact max_power_point; was 0.01 A)
    grid = cell_current_grid(TS.cell, np.full(TS.n_cells, 1000.0), 25.0, 600)
    assert abs(i - 8.098) <= float(np.max(np.diff(grid)))
    assert p == pytest.approx(110.16, rel=5e-4)
    assert pvlib_pmp(TERASLATE) == pytest.approx(110.160, abs=1e-3)


# --- checks ---------------------------------------------------------------------


def test_warn_unequal_parallel():
    with pytest.warns(TopologyWarning, match=r"\[7, 5\]") as rec:
        r2bc(True)
    assert len([w for w in rec if issubclass(w.category, TopologyWarning)]) == 1


def test_warn_current_class():
    hi = make_teraslate("teraslate-hi", 1.05)
    mods = [Module(f"a{k}", "teraslate-110", 24 * k) for k in range(6)]
    mods += [Module(f"b{k}", "teraslate-hi", 24 * (k + 6)) for k in range(6)]
    with pytest.warns(TopologyWarning, match="rated current"):
        Topology((TS, hi), Series(tuple(mods)))
    near = make_teraslate("teraslate-near", 1.01)
    mods = mods[:6] + [
        Module(f"b{k}", "teraslate-near", 24 * (k + 6)) for k in range(6)
    ]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        Topology((TS, near), Series(tuple(mods)))


def test_check_topology_returns_messages():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        t = r2bc(True)
    msgs = check_topology(t)
    assert msgs == ["root: parallel branches have unequal module counts [7, 5]"]
    assert check_topology(r2a()) == []


# --- count ----------------------------------------------------------------------


def test_counts():
    c = count_components(r2a())
    assert (c.modules, c.cells, c.bypass_diodes, c.blocking_diodes) == (
        {"teraslate-110": 12},
        288,
        24,
        0,
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        c = count_components(r2bc(True))
    assert (c.modules, c.cells, c.bypass_diodes, c.blocking_diodes) == (
        {"teraslate-110": 12},
        288,
        24,
        2,
    )
    c = count_components(d001_physical())
    assert (c.cells, c.bypass_diodes, c.blocking_diodes) == (144, 3, 0)


def test_counts_match_solve(monkeypatch):
    """Invariant 7: the solve uses exactly the components the count reports."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        cases = [(r2bc(True), shaded(288)), (d001_physical(), uniform(144))]
    for t, irr in cases:
        calls = {"bypass": 0, "blocking": 0, "cells": []}
        real = (
            solve_module.bypass,
            solve_module.blocking,
            solve_module.cell_voltage_at_current,
        )

        def by(*a, calls=calls, real=real, **k):
            calls["bypass"] += 1
            return real[0](*a, **k)

        def bl(*a, calls=calls, real=real, **k):
            calls["blocking"] += 1
            return real[1](*a, **k)

        def cv(params, g, temp, grid, *a, calls=calls, real=real, **k):
            calls["cells"].append(np.size(g))
            return real[2](params, g, temp, grid, *a, **k)

        monkeypatch.setattr(solve_module, "bypass", by)
        monkeypatch.setattr(solve_module, "blocking", bl)
        monkeypatch.setattr(solve_module, "cell_voltage_at_current", cv)
        solve(t, irr, 25.0)
        monkeypatch.undo()
        n = count_components(t)
        assert calls["bypass"] == n.bypass_diodes
        assert calls["blocking"] == n.blocking_diodes
        assert sum(calls["cells"]) == n.cells


# --- JSON -----------------------------------------------------------------------


def test_json_round_trip():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for t, irr in ((r2bc(True), shaded(288)), (d001_physical(), uniform(144))):
            text = to_json(t)
            back = from_json(text)
            assert back == t
            assert to_json(back) == text
            assert max_power_point(solve(back, irr, 25.0)) == max_power_point(
                solve(t, irr, 25.0)
            )


def test_json_document():
    d = to_dict(r2a())
    assert d["format"] == "cactus-topology"
    assert d["version"] == 1
    assert d["root"]["type"] == "series"
    assert len(d["root"]["children"]) == 12
    assert all(c["type"] == "module" for c in d["root"]["children"])


def test_json_rejects():
    base = to_dict(r2a())

    def mutated(fn):
        d = json.loads(json.dumps(base))
        fn(d)
        return d

    cases = [
        lambda d: d["root"].__setitem__("type", "tree"),
        lambda d: d["root"].__setitem__("colour", "red"),
        lambda d: d["root"]["children"][0].pop("first_cell"),
        lambda d: d["module_types"][0]["circuit"]["children"][0]["children"][
            0
        ].__setitem__("count", True),
        lambda d: d.__setitem__("version", 2),
        lambda d: d.pop("format"),
    ]
    for fn in cases:
        with pytest.raises(ValueError):
            from_dict(mutated(fn))
    bad = dataclasses.replace(TS.cell, R_sh_ref=float("nan"))
    with pytest.raises(ValueError):
        t = Topology(
            (ModuleType("teraslate-110", bad, TS.circuit),),
            Module("M", "teraslate-110", 0),
        )
        to_json(t)
