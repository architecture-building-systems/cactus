"""Phases 3 to 8: devices, layout, weather, conditions, simulation, analysis,
panelizer, Radiance runner (faked), CLI, Grasshopper helpers, legacy reader."""

import dataclasses
import json
import pickle
import shutil
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pvlib
import pytest

from cactus import analysis, cli, conditions, devices, layout, legacy, radiance
from cactus.panelizer import ModuleGeometry, Surface, make_layout, modules_for, panelize
from cactus.simulate import simulate
from cactus.topology import Topology, module_type_mpp, solve
from cactus.topology.build import (
    central_inverter,
    module_converters,
    string_inverters,
    strings,
)
from cactus.weather import read_weather, solar_position

sys.path.insert(0, str(Path(__file__).parents[1] / "grasshopper"))
import cactus_gh

ZURICH = (47.38, 8.54, 408.0)


# --- synthetic weather file -------------------------------------------------------


def write_epw(path, lat=ZURICH[0], lon=ZURICH[1], elev=ZURICH[2], tz=1):
    """A clear-sky EPW: enough columns for pvlib.read_epw."""
    times = pd.date_range(
        "2023-01-01 00:30", periods=8760, freq="h", tz=f"Etc/GMT{-tz:+d}"
    )
    loc = pvlib.location.Location(lat, lon, altitude=elev)
    cs = loc.get_clearsky(times)
    head = [
        f"LOCATION,Test,-,CHE,synthetic,000000,{lat},{lon},{tz},{elev}",
        "DESIGN CONDITIONS,0",
        "TYPICAL/EXTREME PERIODS,0",
        "GROUND TEMPERATURES,0",
        "HOLIDAYS/DAYLIGHT SAVINGS,No,0,0,0",
        "COMMENTS 1,synthetic",
        "COMMENTS 2,",
        "DATA PERIODS,1,1,Data,Sunday, 1/ 1,12/31",
    ]
    rows = []
    for k, t in enumerate(times):
        end = t + pd.Timedelta(minutes=30)
        hour = end.hour or 24
        day = end - pd.Timedelta(minutes=1)
        temp = 10 + 10 * np.sin(2 * np.pi * (k / 8760 - 0.3))
        vals = [
            2023,
            day.month,
            day.day,
            hour,
            60,
            "?",
            f"{temp:.1f}",
            5.0,
            70,
            96000,
            0,
            0,
            300,
            f"{cs['ghi'].iloc[k]:.0f}",
            f"{cs['dni'].iloc[k]:.0f}",
            f"{cs['dhi'].iloc[k]:.0f}",
            0,
            0,
            0,
            0,
            180,
            2.0,
            0,
            0,
            20,
            99999,
            9,
            999999999,
            0,
            0.1,
            0,
            88,
            0.2,
            0,
            0,
        ]
        rows.append(",".join(map(str, vals)))
    Path(path).write_text("\n".join(head + rows) + "\n")
    return path


@pytest.fixture(scope="module")
def epw(tmp_path_factory):
    return write_epw(tmp_path_factory.mktemp("w") / "test.epw")


@pytest.fixture(scope="module")
def weather(epw):
    return read_weather(epw)


TS = devices.library_module_type("teraslate-110")
GEO = ModuleGeometry(0.6, 0.8, rows=6, cols=4)


def facade(n_cols=4, n_rows=2, azimuth=180.0):
    srf = Surface.vertical("south", (0, 0, 0), azimuth, n_cols * 0.62, n_rows * 0.82)
    return panelize(srf, GEO)


def layout_for(placed, root, site=None):
    return make_layout(
        placed, Topology((TS,), root), site=site, specs={TS.name: {"area": 0.48}}
    )


# --- devices ----------------------------------------------------------------------


def test_library_and_datasheet_fit():
    lib = devices.library()
    assert set(lib) >= {"teraslate-110", "d001-halfcut-144", "d022-54"}
    assert module_type_mpp(lib["teraslate-110"])[2] == pytest.approx(110.16, rel=5e-4)
    assert module_type_mpp(lib["d001-halfcut-144"])[2] == pytest.approx(
        451.03, rel=5e-4
    )
    fit = devices.module_type_from_datasheet(
        "x",
        13.6,
        8.1,
        16.6,
        8.5,
        0.00039 * 8.5,
        -0.00244 * 16.6,
        n_series=24,
        n_bypass=2,
    )
    # The fit is a numerical root find: its last digits differ between platforms
    # (BLAS, scipy builds), so compare with a tolerance, not exactly.
    for field in dataclasses.fields(TS.cell):
        assert getattr(fit.cell, field.name) == pytest.approx(
            getattr(TS.cell, field.name), rel=1e-6
        ), field.name
    assert fit.circuit == TS.circuit
    assert module_type_mpp(fit)[2] == pytest.approx(module_type_mpp(TS)[2], rel=1e-6)
    with pytest.raises(ValueError):
        devices.bypass_circuit(24, n_bypass=5)
    with pytest.raises(ValueError):
        devices.library_module_type("nope")


# --- layout -----------------------------------------------------------------------


def test_layout_round_trip_and_library_reference():
    placed = facade()
    mods = modules_for(placed, TS.name, TS.n_cells)
    lay = layout_for(
        placed,
        central_inverter(strings(mods, 4)),
        site=layout.Site(*ZURICH, "Europe/Zurich"),
    )
    doc = layout.to_dict(lay)
    back = layout.from_dict(json.loads(json.dumps(doc)))
    assert back.topology == lay.topology
    np.testing.assert_array_equal(back.cell_points(), lay.cell_points())
    doc["topology"]["module_types"] = [{"name": TS.name, "library": "teraslate-110"}]
    assert layout.from_dict(doc).topology == lay.topology


def test_layout_rejects():
    placed = facade(2, 1)
    lay = layout_for(
        placed, central_inverter(strings(modules_for(placed, TS.name, 24), 2))
    )
    good = layout.to_dict(lay)
    name = next(iter(good["modules"]))

    def bad(fn):
        d = json.loads(json.dumps(good))
        fn(d)
        with pytest.raises(ValueError):
            layout.from_dict(d)

    bad(lambda d: d.__setitem__("version", 2))
    bad(lambda d: d["modules"].pop(name))
    bad(lambda d: d["modules"][name]["points"].pop())
    bad(lambda d: d["modules"][name].__setitem__("normals", [0, 0, 0]))
    bad(lambda d: d["modules"][name].__setitem__("colour", 1))
    bad(lambda d: d.__setitem__("extra", 1))
    bad(lambda d: d["module_specs"][TS.name].__setitem__("noct", 200))


# --- weather and conditions --------------------------------------------------------


def test_weather_is_time_zone_aware(weather):
    """Invariant 5: every timestamp carries the file's fixed UTC offset, at mid-hour."""
    assert weather.times.tz is not None
    assert str(weather.times[0]) == "2023-01-01 00:30:00+01:00"
    assert len(weather.times) == 8760
    with pytest.raises(ValueError):
        solar_position(weather.times.tz_localize(None), weather.site)
    noon = weather.times[weather.times.day_of_year == 172][11:13]  # 11:30 and 12:30 LST
    az = solar_position(noon, weather.site)["azimuth"].to_numpy()
    assert az[0] < 180 < az[1]


def test_effective_irradiance_and_temperature():
    normals = np.array([[0.0, -1.0, 0.0], [0.0, 1.0, 0.0]])
    sun = np.array([[0.0, -1.0, 0.0]])  # straight at the first cell, behind the second
    eff = conditions.effective_irradiance(
        np.array([[800.0, 800.0]]), np.array([[100.0, 100.0]]), normals, sun
    )
    sky = pvlib.iam.martin_ruiz_diffuse(90.0, 0.17)["sky"]
    assert eff[0, 0] == pytest.approx(800 + 100 * sky)
    assert eff[0, 1] == pytest.approx(100 * sky)
    t = conditions.cell_temperature(np.array([[800.0]]), np.array([20.0]), 45.0)
    assert t[0, 0] == pytest.approx(20 + 25 / 800 * 800)


def test_hot_cells_are_not_clamped():
    """Invariant 6: no lookup range; any temperature reaches the cell model."""
    t = Topology((TS,), modules_for(facade(1, 1), TS.name, 24)[0])
    p25 = solve(t, np.full(24, 1000.0), 25.0)
    p85 = solve(t, np.full(24, 1000.0), 85.0)
    v25 = float(np.interp(0.0, p25.current, p25.voltage))
    v85 = float(np.interp(0.0, p85.current, p85.voltage))
    assert v85 < v25 - 0.0024 * 16.6 * 60 * 0.8  # roughly beta x Voc x 60 K


def test_nearest_sensor_distance_check():
    with pytest.raises(ValueError, match="nearest sensor"):
        conditions.nearest_sensors(
            np.zeros((1, 3)), np.array([[5.0, 0, 0]]), max_distance=1.0
        )
    idx = conditions.nearest_sensors(
        np.array([[0.1, 0, 0]]), np.array([[0.0, 0, 0], [1, 0, 0]])
    )
    assert idx.tolist() == [[0]]


# --- simulation ---------------------------------------------------------------------


def test_uniform_facade_wirings_agree(weather):
    placed = facade()
    mods = modules_for(placed, TS.name, TS.n_cells)
    hours = np.flatnonzero(weather.times.day_of_year == 172)
    totals = {}
    for name, root in {
        "central": central_inverter(strings(mods, 4)),
        "strings": string_inverters(strings(mods, 4)),
        "optimisers": module_converters(mods),
    }.items():
        lay = layout_for(placed, root)
        cond = conditions.conditions_unshaded(lay, weather, hours=hours)
        res = simulate(lay.topology, cond, module_level=(name == "optimisers"))
        totals[name] = res.energy_kwh
        if name == "optimisers":
            assert res.modules.sum() / 1000 == pytest.approx(res.energy_kwh, rel=1e-9)
            assert res.power[cond.irradiance.max(axis=1) < 1.0].sum() == 0
    assert totals["central"] > 0.5
    assert totals["strings"] == pytest.approx(totals["central"], rel=1e-3)
    assert totals["optimisers"] == pytest.approx(totals["central"], rel=1e-3)


def test_workers_give_same_result(weather):
    placed = facade(2, 1)
    lay = layout_for(
        placed, central_inverter(strings(modules_for(placed, TS.name, 24), 2))
    )
    hours = np.flatnonzero(weather.times.day_of_year == 100)
    cond = conditions.conditions_unshaded(lay, weather, hours=hours)
    a = simulate(lay.topology, cond, workers=1, chunk=4)
    b = simulate(lay.topology, cond, workers=2, chunk=4)
    np.testing.assert_array_equal(a.power, b.power)


# --- analysis -------------------------------------------------------------------------


def test_carbon_payback():
    # avoided kg per year, embodied kg (signature changed 2026-12-02, report-maps.md)
    assert analysis.carbon_payback_years(
        100, 250, degradation_per_year=0, lifetime_years=25
    ) == pytest.approx(2.5)
    assert analysis.carbon_payback_years(1, 250, lifetime_years=30) == float("inf")
    with pytest.raises(ValueError):
        analysis.carbon_payback_years(-1, 1)


def test_embodied_carbon_counts():
    placed = facade(2, 1)
    lay = layout_for(placed, module_converters(modules_for(placed, TS.name, 24)))
    c = analysis.embodied_carbon_kg(
        lay, analysis.CarbonFactors(100.0, {"optimiser": 10.0})
    )
    assert c["modules"] == pytest.approx(2 * 0.48 * 100)
    assert c["converters"] == pytest.approx(20.0)
    with pytest.raises(ValueError):
        analysis.embodied_carbon_kg(lay, analysis.CarbonFactors(100.0, {}))


# --- panelizer ------------------------------------------------------------------------


def test_panelizer_geometry():
    srf = Surface.vertical("s", (0, 0, 0), 180.0, 2.0, 1.0)
    np.testing.assert_allclose(srf.normal, [0, -1, 0], atol=1e-12)
    placed = panelize(srf, GEO, gap=0.02)
    assert (
        len(placed) == 3
    )  # three 0.6 m modules fit in 2.0 m, one row of 0.8 m in 1.0 m
    pts = placed[0].points
    assert pts.shape == (24, 3)
    np.testing.assert_allclose(pts[:, 1], 0.0, atol=1e-12)  # on the plane y = 0
    # column order: the first 6 cells share one column
    assert np.ptp(pts[:6] @ np.array(srf.x_dir)) == pytest.approx(0.0, abs=1e-12)
    with pytest.raises(ValueError):
        panelize(Surface.vertical("t", (0, 0, 0), 180.0, 0.3, 0.3), GEO)


# --- Radiance runner (tools faked) -------------------------------------------------------


def test_radiance_files(weather, tmp_path):
    wea = radiance.write_wea(weather, tmp_path / "x.wea").read_text().splitlines()
    assert wea[2] == f"longitude {-weather.site.longitude:.4f}"
    assert wea[3] == "time_zone -15.0"
    assert wea[6].startswith("1 1 0.500 ")
    assert "h=r6" in radiance.sky_file(6)
    with pytest.raises(ValueError, match="not on PATH|not found"):
        radiance._tool("definitely-not-a-radiance-tool", None)


def test_radiance_matrix_and_scene_checks(tmp_path):
    m = np.arange(12, dtype=float).reshape(3, 4)
    assert np.array_equal(
        radiance.read_matrix(radiance.write_matrix(tmp_path / "m", m)), m
    )
    (tmp_path / "a.mtx").write_text("#?RADIANCE\nFORMAT=ascii\n\n1 2\n3 4\n")
    assert radiance.read_matrix(tmp_path / "a.mtx").tolist() == [[1, 2], [3, 4]]
    opaque = tmp_path / "opaque.rad"
    opaque.write_text(
        "void plastic glass 0 0 5 .2 .2 .2 0 0\nglass polygon p 0 0 9 0 0 0 1 0 0 1 1 0\n"
    )
    assert radiance.transmitting_materials([opaque]) == []  # "glass" only as a name
    glazed = tmp_path / "glazed.rad"
    glazed.write_text("void glass pane 0 0 3 .9 .9 .9\n")
    assert radiance.transmitting_materials([glazed]) == ["glazed.rad: glass pane"]
    generated = tmp_path / "gen.rad"
    generated.write_text("!genbox grey b 1 1 1\n")
    assert len(radiance.transmitting_materials([generated])) == 1
    with pytest.raises(ValueError, match="-ab 1"):
        radiance.RadianceSettings(direct_sky=("-ab", "0"))
    with pytest.raises(ValueError, match="sun_method"):
        radiance.RadianceSettings(sun_method="fast")


def _fake_radiance(monkeypatch, n_cells, visibility=1.0):
    """Fake tools: total 150, direct sky 100 (so diffuse 50) and rtrace visibility."""
    calls = []

    def fake_run(cmd, stdout_path=None, stdin_path=None, input_bytes=None, env=None):
        calls.append(Path(cmd[0]).name)
        if stdout_path is None:  # rtrace: one RGB triple per ray
            n = len(input_bytes) // 24
            return np.full(3 * n, visibility, dtype=np.float32).tobytes()
        name = Path(stdout_path).name
        if name.endswith(".ill"):
            value = {"total.ill": 150.0, "direct_sky.ill": 100.0, "sun.ill": 400.0}[
                name
            ]
            radiance.write_matrix(stdout_path, np.full((8760, n_cells), value))
        else:
            Path(stdout_path).write_text("")
        return None

    monkeypatch.setattr(radiance, "_run", fake_run)
    monkeypatch.setattr(radiance, "_tool", lambda n, b: n)
    return calls


def test_radiance_traced_sun_with_fake_tools(weather, tmp_path, monkeypatch):
    placed = facade(1, 1)
    lay = layout_for(placed, modules_for(placed, TS.name, 24)[0])
    scene = tmp_path / "scene.rad"
    scene.write_text("void plastic grey 0 0 5 .2 .2 .2 0 0\n")
    calls = _fake_radiance(monkeypatch, 24)
    settings = radiance.RadianceSettings(rays_per_call=5000)  # several rtrace calls
    direct, diffuse = radiance.annual_irradiance(
        lay, weather, [scene], tmp_path / "rad", settings
    )
    assert direct.shape == diffuse.shape == (8760, 24)
    assert float(diffuse.min()) == float(diffuse.max()) == 50.0
    sun = radiance.sun_vectors(weather.times, weather.site)
    expected = weather.data["dni"].to_numpy()[:, None] * np.maximum(
        sun @ lay.cell_normals().T, 0
    )
    assert np.allclose(direct, expected, rtol=1e-5, atol=1e-3)
    assert calls.count("rtrace") > 1 and calls.count("rcontrib") == 0
    report = json.loads((tmp_path / "rad" / "radiance.json").read_text())
    assert report["sun_method"] == "trace" and report["clipped"]["values"] == 0


def test_radiance_auto_uses_dds_for_glass(weather, tmp_path, monkeypatch):
    placed = facade(1, 1)
    lay = layout_for(placed, modules_for(placed, TS.name, 24)[0])
    scene = tmp_path / "scene.rad"
    scene.write_text("void glass pane 0 0 3 .9 .9 .9\n")
    calls = _fake_radiance(monkeypatch, 24)
    direct, _ = radiance.annual_irradiance(lay, weather, [scene], tmp_path / "rad")
    assert (
        float(direct.max()) == 400.0
        and calls.count("rcontrib") == 1
        and "rtrace" not in calls
    )
    assert (tmp_path / "rad" / "suns.rad").read_text().startswith("void light solar")
    with pytest.raises(ValueError, match="transmitting"):
        radiance.annual_irradiance(
            lay,
            weather,
            [scene],
            tmp_path / "rad2",
            radiance.RadianceSettings(sun_method="trace"),
        )


@pytest.mark.skipif(shutil.which("rtrace") is None, reason="Radiance is not installed")
def test_radiance_real_open_plane_and_wall(weather, tmp_path):
    """With Radiance: an open plane gets DNI x cos every hour; a wall in front gets
    none from the front; the traced and DDS sun agree on the annual total."""
    placed = facade(1, 1)
    lay = layout_for(placed, modules_for(placed, TS.name, 24)[0])
    ground = tmp_path / "ground.rad"
    ground.write_text(
        "void plastic grey 0 0 5 .2 .2 .2 0 0\n"
        "grey polygon g 0 0 12 -50 -50 -0.5 50 -50 -0.5 50 50 -0.5 -50 50 -0.5\n"
    )
    fast = radiance.RadianceSettings(
        total=("-ab", "1", "-ad", "256"), direct_sky=("-ab", "1", "-ad", "256")
    )
    direct, _ = radiance.annual_irradiance(
        lay, weather, [ground], tmp_path / "open", fast
    )
    sun = radiance.sun_vectors(weather.times, weather.site)
    expected = weather.data["dni"].to_numpy()[:, None] * np.maximum(
        sun @ lay.cell_normals().T, 0
    )
    assert np.allclose(direct, expected, rtol=1e-4, atol=1e-2)
    dds = dataclasses.replace(fast, sun_method="dds")
    direct_dds, _ = radiance.annual_irradiance(
        lay, weather, [ground], tmp_path / "dds", dds
    )
    assert direct_dds.sum() == pytest.approx(direct.sum(), rel=0.03)
    wall = tmp_path / "wall.rad"  # 20 m high, 20 m wide, 2 m south of the facade
    wall.write_text(
        ground.read_text()
        + "grey polygon w 0 0 12 -10 -2 -1 10 -2 -1 10 -2 20 -10 -2 20\n"
    )
    blocked, _ = radiance.annual_irradiance(
        lay, weather, [wall], tmp_path / "wall", fast
    )
    assert blocked.sum() < 0.05 * direct.sum()


# --- CLI and Grasshopper helpers ------------------------------------------------------------


def test_cli_and_grasshopper(epw, tmp_path, capsys):
    placed = facade()
    names = [p.name for p in placed]
    doc = cactus_gh.build_layout(
        names,
        [p.points.tolist() for p in placed],
        [p.normal.tolist() for p in placed],
        "teraslate-110",
        "central",
        string_ids=[n[-3:] for n in names],
        area=0.48,
    )
    path = cactus_gh.write_json(doc, tmp_path / "layout.json")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert cli.main(["check", str(path)]) == 0
        code = cli.main(
            [
                "run",
                str(path),
                "--weather",
                str(epw),
                "--out",
                str(tmp_path / "out"),
                "--unshaded",
                "--every-day",
                "30",
                "--workers",
                "1",
            ]
        )
    assert code == 0
    summary, per_module = cactus_gh.read_results(
        tmp_path / "out" / "results.json", names
    )
    assert summary["energy_kwh"] > 0 and len(per_module) == len(names)
    assert summary["hours_per_step"] == pytest.approx(8760 / (13 * 24))
    for wiring in ("strings", "optimisers", "microinverters"):
        d = cactus_gh.build_layout(
            names,
            [p.points.tolist() for p in placed],
            [p.normal.tolist() for p in placed],
            "teraslate-110",
            wiring,
            string_ids=[0] * 4 + [1] * 4,
        )
        layout.from_dict(d)  # valid for CACTUS
    assert "--unshaded" in cactus_gh.run_command("/c", "l.json", "w.epw", "out")
    assert (
        cli.main(
            ["run", str(path), "--weather", str(epw), "--out", str(tmp_path / "o2")]
        )
        == 2
    )


# --- legacy reader --------------------------------------------------------------------------


def test_legacy_reader(tmp_path):
    rows, cols = 2, 3
    pts = [[c, 0.0, r] for r in range(rows) for c in range(cols)]
    module = {
        "Details": {"panelizer_n_rows": rows, "panelizer_n_cols": cols},
        "CellsXYZ": pts,
        "CellsNormals": [[0, -1, 0]] * 6,
    }
    doc = {
        "Host": {
            "Surfaces": {"{9;0}": {"Modules": {"{9;0;1}": module, "{9;0;0}": module}}}
        }
    }
    f = tmp_path / "x.pickle"
    f.write_bytes(pickle.dumps(doc))
    dmap = np.array([[0, 1, 1], [0, 1, 1], [0, 1, 1]])
    values = {
        "I_L_ref": 9.7,
        "I_o_ref": 1.8e-11,
        "R_s": 0.14,
        "R_sh_ref": 116.0,
        "a_ref": 1.4,
        "alpha_sc": 0.003,
    }
    types, mods = legacy.read_workbench_surface(
        legacy.read_pickle(f), "{9;0}", values, 54, 1, dmap, "d"
    )
    assert [m.index for m in mods] == [0, 1]
    assert len(types) == 1 and types[0].n_cells == 6
    sizes = [ch.children[0].count for ch in types[0].circuit.children]
    assert sizes == [2, 4]
    # cell i sits at flipud(arange(6).reshape(2, 3)) == i; column 0 holds cells 3 and 0
    np.testing.assert_allclose(sorted(mods[0].points[:2, 0]), [0.0, 0.0])
