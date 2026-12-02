"""Carbon intensity files, embodied carbon and payback (plan docs/plans/report-maps.md)."""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cactus import analysis
from cactus.carbon import read_intensity
from cactus.weather import read_weather

sys.path.insert(0, str(Path(__file__).parent))
from test_pipeline import write_epw


@pytest.fixture(scope="module")
def weather(tmp_path_factory):
    d = tmp_path_factory.mktemp("w")
    return read_weather(write_epw(d / "w.epw", 47.4, 8.5, 400.0, tz=1))


def _hourly(path, year=2023, header="Datetime (UTC),gCO2e-kWh"):
    times = pd.date_range(f"{year}-01-01 00:00", f"{year}-12-31 23:00", freq="h")
    values = np.arange(1, len(times) + 1, dtype=float)
    lines = [header] + [
        f"{t:%d.%m.%Y %H:%M},{v:g}" for t, v in zip(times, values, strict=True)
    ]
    path.write_text("\n".join(lines) + "\n")
    return path


# --- T1-T6 intensity files ------------------------------------------------------------


def test_hourly_shifted_from_utc(tmp_path, weather):
    values, info = read_intensity(_hourly(tmp_path / "h.csv"), weather)
    assert values.shape == (8760,)
    assert values[0] == pytest.approx(8760 / 1000)  # local 00:30 = UTC 23:00 of 31 Dec
    assert values[1] == pytest.approx(1 / 1000)
    assert values.mean() == pytest.approx(4380.5 / 1000, rel=1e-12)
    assert info["resolution"] == "hourly" and info["offset_hours"] == 1
    assert info["mean_kg_per_kwh"] == pytest.approx(4.3805)


def test_leap_year_drops_29_february(tmp_path, weather):
    values, _ = read_intensity(_hourly(tmp_path / "leap.csv", year=2024), weather)
    assert values.shape == (8760,)
    # local 1 March 00:30 (hour 1416) takes UTC 28 Feb 23:00, row value 1416
    assert values[1416] == pytest.approx(1.416)


def test_electricity_maps_export_uses_lca_column(tmp_path, weather):
    times = pd.date_range("2023-01-01", periods=8760, freq="h")
    frame = pd.DataFrame(
        {
            "Datetime (UTC)": times.strftime("%d.%m.%Y %H:%M"),
            "Country": "Switzerland",
            "Zone Name": "Switzerland",
            "Zone Id": "CH",
            "Carbon Intensity gCO₂eq/kWh (direct)": 10.0,
            "Carbon Intensity gCO₂eq/kWh (LCA)": 85.0,
            "Low Carbon Percentage": 90.0,
            "Renewable Percentage": 60.0,
            "Data Source": "Electricity Maps",
            "Data Estimated": True,
            "Data Estimation Method": "x",
        }
    )
    path = tmp_path / "em.csv"
    frame.to_csv(path, index=False)
    values, info = read_intensity(path, weather)
    assert np.allclose(values, 0.085)
    assert "(LCA)" in info["column"]


def test_monthly(tmp_path, weather):
    path = tmp_path / "m.csv"
    path.write_text(
        "month,gCO2e-kWh\n" + "".join(f"{m},{10 * m}\n" for m in range(1, 13))
    )
    values, info = read_intensity(path, weather)
    assert info["resolution"] == "monthly"
    assert np.allclose(values[744 : 744 + 672], 0.020)  # February
    assert values[0] == pytest.approx(0.010)


def test_annual(tmp_path, weather):
    path = tmp_path / "a.csv"
    path.write_text("gCO2e-kWh\n85\n")
    values, info = read_intensity(path, weather)
    assert info["resolution"] == "annual" and np.allclose(values, 0.085)


def test_bad_files(tmp_path, weather):
    p = _hourly(tmp_path / "short.csv")
    p.write_text("\n".join(p.read_text().splitlines()[:-1]) + "\n")
    with pytest.raises(ValueError, match="rows"):
        read_intensity(p, weather)
    with pytest.raises(ValueError, match="UTC"):
        read_intensity(_hourly(tmp_path / "local.csv", header="Datetime,g"), weather)
    p = tmp_path / "two.csv"
    p.write_text("x,y\n1,2\n")
    with pytest.raises(ValueError, match="column"):
        read_intensity(p, weather)


# --- T7-T11 embodied carbon and payback ----------------------------------------------


@pytest.mark.parametrize(
    "kwp, expected",
    [
        (2.5, 360.0),
        (5, 575.0),
        (10, 925.0),
        (20, 1482.0),
        (0.275, 39.6),
        (0.44, 63.36),
        (7.0710678, 729.298),
        (15.86, 1265.762),
        (40, 2964.0),
    ],
)
def test_converter_embodied(kwp, expected):
    table = analysis.load_embodied()["converter"]
    one = analysis.converter_embodied_kg(kwp, table, replacements=1)
    assert one == pytest.approx(expected, rel=1e-5)
    assert analysis.converter_embodied_kg(kwp, table) == pytest.approx(
        2 * expected, rel=1e-5
    )


def test_lifetime_sum_and_payback():
    assert analysis.lifetime_sum(0.0054, 25) == pytest.approx(23.38)
    pb = analysis.carbon_payback_years
    assert pb(100, 1000, 0.0054, 25) == pytest.approx(10.256871, rel=1e-6)
    assert pb(100, 2337, 0.0054, 25) < 25
    assert pb(100, 2339, 0.0054, 25) == float("inf")
    defaults = analysis.load_embodied()
    assert pb(100, 1000) == pb(
        100, 1000, defaults["degradation_per_year"], defaults["lifetime_years"]
    )


def test_breakeven_is_payback_at_lifetime():
    k, area, intensity, embodied = 0.15, 160.0, 0.085, 50000.0
    h = analysis.breakeven_irradiation(embodied, area, k, intensity)
    assert analysis.carbon_payback_years(
        k * area * h * intensity, embodied
    ) == pytest.approx(25.0, abs=1e-6)


def test_embodied_override(tmp_path):
    p = tmp_path / "e.json"
    p.write_text(json.dumps({"modules": {"teraslate-110": {"kgco2e_per_m2": 100.0}}}))
    merged = analysis.load_embodied(p)
    assert merged["modules"]["teraslate-110"]["kgco2e_per_m2"] == 100.0
    assert merged["modules"]["d001-halfcut-144"]["kgco2e_per_m2"] == 246.7
    assert merged["converter"]["per_kwp"]["2.5"] == 144


def test_converter_carbon_split_by_rated_power():
    """T8: a central converter over four modules is split by rated power; the
    module values add up to modules + converters."""
    from test_pipeline import TS, facade, layout_for

    from cactus.panelizer import modules_for
    from cactus.topology import Converter, Series, module_type_mpp

    placed = facade(4, 1)
    mods = modules_for(placed, TS.name, 24)
    lay = layout_for(placed, Converter("mppt", Series(tuple(mods)), efficiency=0.97))
    factors = analysis.load_embodied()
    out = analysis.module_embodied_kg(lay, factors)
    kwp = 4 * module_type_mpp(TS)[2] / 1000
    conv = analysis.converter_embodied_kg(kwp, factors["converter"])
    assert out["converters_kg"] == pytest.approx(conv, rel=1e-12)
    own = 246.7 * 0.48
    for name in out["modules"]:
        assert out["modules"][name] == pytest.approx(own + conv / 4, rel=1e-12)
    assert sum(out["modules"].values()) == pytest.approx(4 * own + conv, rel=1e-12)
    assert out["outside_range"] == 1  # 0.44 kWp is below 2.5 kW
