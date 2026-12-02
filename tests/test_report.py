"""Results version 2 and the standard PDF report (plan docs/plans/report.md)."""

import json
import re
import sys
import warnings
from pathlib import Path

import numpy as np
import pytest

from cactus import __version__, analysis, cli
from cactus.carbon import read_intensity
from cactus.conditions import CellConditions, conditions_unshaded
from cactus.layout import read_layout, write_layout
from cactus.panelizer import make_layout, modules_for
from cactus.report import make_report
from cactus.report.figures import format_kwh, heatmap_matrix
from cactus.report.unfold import unfold
from cactus.simulate import module_mean_irradiance, simulate
from cactus.topology import Topology
from cactus.weather import read_weather

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[1] / "examples" / "zurich_street"))
import scenario
from test_pipeline import write_epw

EVERY_DAY = 73  # five days: keeps the 3456-cell example fast


@pytest.fixture(scope="module")
def street(tmp_path_factory):
    """The Zurich street example, sampled: layouts, weather and four results files.

    Shading is imitated by halving the irradiance on the facade cells (the
    tests do not run Radiance).
    """
    d = tmp_path_factory.mktemp("street")
    site = scenario.ZURICH
    epw = write_epw(
        d / "zrh_synthetic.epw", site.latitude, site.longitude, site.elevation, tz=1
    )
    weather = read_weather(epw)
    placed = scenario.placed_modules()
    mods = modules_for(placed, scenario.MODULE.name, scenario.MODULE.n_cells)
    day = weather.times.day_of_year.to_numpy()
    hours = np.flatnonzero((day - 1) % EVERY_DAY == 0)
    hps = len(weather.times) / len(hours)
    intensity_file = d / "grid_85.csv"
    intensity_file.write_text("gCO2e-kWh\n85\n")
    intensity, info = read_intensity(intensity_file, weather)
    factors = analysis.load_embodied()
    files = {}
    for wiring, root in scenario.wirings(mods).items():
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            lay = make_layout(
                placed,
                Topology((scenario.MODULE,), root),
                site=site,
                specs=scenario.SPEC,
            )
        lpath = write_layout(lay, d / f"layout_{wiring}.json")
        lay = read_layout(lpath)
        unshaded = conditions_unshaded(lay, weather, hours=hours)
        facade = lay.cell_normals()[:, 2] < 0.5
        shaded = CellConditions(
            unshaded.times,
            np.where(facade[None, :], 0.5, 1.0) * unshaded.irradiance,
            unshaded.temperature,
        )
        runs = {"shaded": (shaded, "sensors")}
        if wiring == "central":
            runs["unshaded"] = (unshaded, "unshaded")
        for shading, (cond, source) in runs.items():
            res = simulate(lay.topology, cond, workers=1, module_detail=True)
            inputs = analysis.run_inputs(epw, lpath, source, every_day=EVERY_DAY)
            extra = {}
            if shading == "shaded":
                extra["unshaded_irradiance"] = module_mean_irradiance(
                    lay.topology, unshaded.irradiance
                )
                extra["unshaded_ideal"] = simulate(
                    lay.topology, unshaded, workers=1, ideal_only=True
                ).modules
                extra["carbon"] = (intensity, info, factors)
            doc = analysis.results_document(res, lay, hps, inputs=inputs, **extra)
            path = d / f"{wiring}_{shading}.json"
            path.write_text(json.dumps(doc, indent=1, allow_nan=False))
            files[f"{wiring}_{shading}"] = path
    return {"dir": d, "epw": epw, "files": files}


def test_results_v2_fields(street):
    doc = analysis.read_results(street["files"]["optimisers_shaded"])
    assert doc["version"] == 2
    s = doc["summary"]
    hps = doc["hours_per_step"]
    assert hps == pytest.approx(8760 / (5 * 24))
    assert len(doc["hourly_w"]) == len(doc["hours"]) == 5 * 24
    assert sum(doc["hourly_w"]) == pytest.approx(s["energy_kwh"] * 1000 / hps, rel=1e-9)
    assert doc["hours"][:3] == [0, 1, 2] and doc["hours"][24] == 73 * 24
    assert len(doc["modules"]) == 144
    for entry in doc["modules"].values():
        assert entry["irradiation_kwh_m2"] > 0
        assert "ideal_kwh" in entry
    roof = [v["irradiation_kwh_m2"] for k, v in doc["modules"].items() if k[0] == "R"]
    wall = [v["irradiation_kwh_m2"] for k, v in doc["modules"].items() if k[0] == "F"]
    assert min(roof) > max(wall)
    inp = doc["inputs"]
    assert inp["weather"]["file"] == "zrh_synthetic.epw"
    assert re.fullmatch(r"[0-9a-f]{64}", inp["weather"]["sha256"])
    assert re.fullmatch(r"[0-9a-f]{64}", inp["layout_sha256"])
    assert inp["irradiance"]["source"] == "sensors"
    assert inp["every_day"] == EVERY_DAY
    central = analysis.read_results(street["files"]["central_shaded"])
    assert "irradiation_kwh_m2" in next(iter(central["modules"].values()))


def test_module_detail_and_carbon_fields(street):
    """T15, T16 (plan docs/plans/report-maps.md, 3.6)."""
    doc = analysis.read_results(street["files"]["central_shaded"])
    s, c = doc["summary"], doc["carbon"]
    mods = doc["modules"].values()
    assert sum(m["actual_kwh"] for m in mods) == pytest.approx(
        s["energy_kwh"], rel=1e-6
    )
    assert c["system"]["avoided_kg_per_year"] == pytest.approx(
        0.085 * s["energy_kwh"], rel=1e-9
    )
    for m in mods:
        assert {"embodied_kg", "avoided_kg_per_year", "payback_years"} <= set(m)
        assert m["irradiation_unshaded_kwh_m2"] > 0 and m["ideal_unshaded_kwh"] > 0
    facade = [m for m in mods if m["surface"].startswith("F")]
    # the test halves facade irradiance: the shading loss is about 50 %
    loss = [
        1 - m["irradiation_kwh_m2"] / m["irradiation_unshaded_kwh_m2"] for m in facade
    ]
    assert np.allclose(loss, 0.5)
    assert set(c["surfaces"]) == {"F1", "F2", "F3", "F4", "R"}
    total = c["system"]["embodied_modules_kg"] + c["system"]["embodied_converters_kg"]
    assert total == pytest.approx(sum(m["embodied_kg"] for m in mods), rel=1e-9)
    assert c["breakeven_irradiation_kwh_m2"] > 0
    assert c["intensity"]["resolution"] == "annual"
    unshaded = analysis.read_results(street["files"]["central_unshaded"])
    first = next(iter(unshaded["modules"].values()))
    assert "irradiation_unshaded_kwh_m2" not in first and "carbon" not in unshaded


def test_results_v1_still_read(street, tmp_path):
    doc = json.loads(street["files"]["central_shaded"].read_text())
    v1 = {
        k: v
        for k, v in doc.items()
        if k not in ("hours", "hourly_w", "hours_per_step", "inputs")
    }
    v1["version"] = 1
    v1["modules"] = {k: {"surface": v["surface"]} for k, v in v1["modules"].items()}
    path = tmp_path / "v1.json"
    path.write_text(json.dumps(v1))
    assert analysis.read_results(path)["version"] == 1
    with pytest.raises(ValueError, match="version 2"):
        make_report(path, street["dir"] / "layout_central.json", tmp_path / "r.pdf")
    path.write_text(json.dumps({**v1, "version": 3}))
    with pytest.raises(ValueError, match="version"):
        analysis.read_results(path)
    path.write_text(json.dumps({**v1, "format": "something"}))
    with pytest.raises(ValueError, match="cactus-results"):
        analysis.read_results(path)


def test_unfold_facade_and_roof(street):
    lay = read_layout(street["dir"] / "layout_central.json")
    out = unfold(lay)
    assert sorted(out) == ["F1", "F2", "F3", "F4", "R"]

    def grid(entries):
        polys = [np.asarray(p) for _, p in entries]
        lo = np.min([p.min(axis=0) for p in polys], axis=0)
        hi = np.max([p.max(axis=0) for p in polys], axis=0)
        cols = len({round(float(p[:, 0].min()), 3) for p in polys})
        rows = len({round(float(p[:, 1].min()), 3) for p in polys})
        return cols, rows, hi - lo

    cols, rows, size = grid(out["F1"])
    assert (cols, rows) == (24, 1)
    assert size[0] == pytest.approx(21.46, abs=1e-3)
    assert size[1] == pytest.approx(0.665, abs=1e-3)
    cols, rows, size = grid(out["R"])
    assert (cols, rows) == (12, 4)
    # every module is a 0.875 x 0.665 rectangle, in reading order seen from outside
    for _, p in out["F1"] + out["R"]:
        p = np.asarray(p)
        assert np.ptp(p[:, 0]) == pytest.approx(0.875, abs=1e-3)
        assert np.ptp(p[:, 1]) == pytest.approx(0.665, abs=1e-3)
    first = {name: np.asarray(p)[:, 0].min() for name, p in out["F1"]}
    assert (
        first["F1-R00C00"] < first["F1-R00C23"]
    )  # west on the left, seen from the street


def test_unfold_refuses_non_planar(street):
    lay = read_layout(street["dir"] / "layout_central.json")
    surfaces = {name: "all" for name in lay.points}
    bent = type(lay)(
        lay.topology, lay.points, lay.normals, lay.site, surfaces, lay.module_specs
    )
    with pytest.raises(ValueError, match="planar"):
        unfold(bent)


def test_hourly_heatmap_sums(street):
    doc = analysis.read_results(street["files"]["central_shaded"])
    m = heatmap_matrix(doc)
    assert m.shape == (365, 24)
    assert np.isnan(m[1]).all() and not np.isnan(m[0]).any()
    assert np.nansum(m) * doc["hours_per_step"] / 1000 == pytest.approx(
        doc["summary"]["energy_kwh"], rel=1e-9
    )


def test_report_pdf(street, tmp_path):
    pypdf = pytest.importorskip("pypdf")
    f = street["files"]
    compare = {
        "String MPPT": f["string_shaded"],
        "Optimisers": f["optimisers_shaded"],
        "Central, unshaded": f["central_unshaded"],
    }
    out = make_report(
        f["central_shaded"],
        street["dir"] / "layout_central.json",
        tmp_path / "report.pdf",
        compare=compare,
        title="Zurich street canyon",
    )
    reader = pypdf.PdfReader(out)
    assert len(reader.pages) >= 2
    page1 = " ".join(reader.pages[0].extract_text().split())
    page1 = page1.replace(" ", " ")
    main = analysis.read_results(f["central_shaded"])
    printed = format_kwh(main["summary"]["energy_kwh"]).replace(" ", " ")
    assert printed in page1
    for label in compare:
        assert label in page1
    assert "zrh_synthetic.epw" in page1
    assert __version__ in page1
    assert "Zurich street canyon" in page1


def test_report_cli(street, tmp_path):
    f = street["files"]
    out = tmp_path / "cli.pdf"
    code = cli.main(
        [
            "report",
            str(f["central_shaded"]),
            "--layout",
            str(street["dir"] / "layout_central.json"),
            "--compare",
            f"Optimisers={f['optimisers_shaded']}",
            "--out",
            str(out),
        ]
    )
    assert code == 0 and out.stat().st_size > 10_000
    assert (
        cli.main(
            [
                "report",
                str(f["central_shaded"]),
                "--layout",
                str(street["dir"] / "layout_central.json"),
                "--compare",
                "no-equals-sign",
                "--out",
                str(out),
            ]
        )
        == 2
    )


def test_report_refuses_mismatched_layouts(street, tmp_path):
    f = street["files"]
    doc = json.loads(f["string_shaded"].read_text())
    doc["modules"]["X-extra"] = {"surface": None, "irradiation_kwh_m2": 1.0}
    other = tmp_path / "other.json"
    other.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="module names"):
        make_report(
            f["central_shaded"],
            street["dir"] / "layout_central.json",
            tmp_path / "r.pdf",
            compare={"Other": other},
        )
    # the layout itself must match the main run as well
    lay_doc = json.loads((street["dir"] / "layout_central.json").read_text())
    name = next(iter(lay_doc["modules"]))
    doc = json.loads(f["central_shaded"].read_text())
    doc["modules"]["renamed"] = doc["modules"].pop(name)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="module names"):
        make_report(bad, street["dir"] / "layout_central.json", tmp_path / "r.pdf")


def test_pivot_norm():
    """T17."""
    from cactus.report.figures import pivot_norm

    n = pivot_norm(0, 10, 100)
    np.testing.assert_allclose(n([0, 10, 55, 100]), [0, 0.5, 0.75, 1])
    m = pivot_norm(0, 200, 100)
    assert float(np.max(m([0, 50, 100]))) <= 0.5


def test_report_page_two(street, tmp_path):
    """T18, T19: carbon and shading page."""
    pypdf = pytest.importorskip("pypdf")
    f = street["files"]
    lay = street["dir"] / "layout_central.json"

    def text(main, name):
        out = make_report(main, lay, tmp_path / name)
        r = pypdf.PdfReader(out)
        return [" ".join(p.extract_text().split()) for p in r.pages]

    pages = text(f["central_shaded"], "c.pdf")
    assert "Carbon payback" in pages[1] and "Shading loss" in pages[1]
    assert "grid_85.csv" in pages[1] and "break-even" in pages[1]
    assert "break-even" in pages[0]
    doc = json.loads(f["central_shaded"].read_text())
    del doc["carbon"]
    nocarbon = tmp_path / "nocarbon.json"
    nocarbon.write_text(json.dumps(doc))
    pages = text(nocarbon, "n.pdf")
    assert "Shading loss" in pages[1] and "Carbon payback" not in pages[1]
    assert "median" in pages[0]
    pages = text(f["central_unshaded"], "u.pdf")
    assert "Carbon and shading" not in pages[1]
