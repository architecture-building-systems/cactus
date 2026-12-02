"""Run the Zurich street example: Radiance once, then every wiring, shaded and unshaded.

    uv run python examples/zurich_street/run.py OUT --weather zrh.epw \
        --radiance-bin /usr/local/radiance/bin [--quick] [--sun-method auto|trace|dds]
        [--processes N] [--every-day N] [--workers N]

Reads the files ``scenario.py`` wrote into OUT. Writes OUT/radiance/ (the
Radiance run, reused when it exists), OUT/<wiring>_<shaded|unshaded>/
results.json, OUT/summary.json and OUT/modules.json (energy per module, for
drawing). ``report.py`` turns these into the PDF report. ``--carbon FILE``
(gCO2e/kWh, hourly UTC / monthly / annual) adds carbon payback to the shaded
runs; module detail (on unless ``--no-module-detail``) gives each module's
share at the operating point. ``--quick`` runs Radiance with one ambient bounce to check the scene
first. ``--sun-method dds`` runs the slower sun-coefficient method instead of
the traced sun, for comparison (ADR-007).
"""

import argparse
import json
import time
from pathlib import Path

import numpy as np

from cactus.analysis import load_embodied, results_document, run_inputs
from cactus.carbon import read_intensity
from cactus.conditions import conditions_from_sensors, conditions_unshaded
from cactus.layout import read_layout
from cactus.radiance import RadianceSettings, annual_irradiance
from cactus.simulate import module_mean_irradiance, simulate
from cactus.weather import read_weather

WIRINGS = ("central", "string", "optimisers")


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--weather", required=True)
    ap.add_argument("--radiance-bin")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--sun-method", default="auto", choices=("auto", "trace", "dds"))
    ap.add_argument("--processes", type=int, default=1)
    ap.add_argument("--every-day", type=int, default=1)
    ap.add_argument("--workers", type=int, default=0)
    ap.add_argument("--carbon", help="grid carbon intensity CSV (gCO2e/kWh)")
    ap.add_argument("--embodied", help="cactus-embodied JSON overriding the defaults")
    ap.add_argument(
        "--no-module-detail",
        action="store_true",
        help="skip per-module shares (faster; no carbon)",
    )
    args = ap.parse_args()
    out = Path(args.out)
    weather = read_weather(args.weather)
    layouts = {w: read_layout(out / f"layout_{w}.json") for w in WIRINGS}
    ref = layouts["optimisers"]

    rad = out / ("radiance_quick" if args.quick else "radiance")
    if (rad / "direct.npy").exists() and (rad / "diffuse.npy").exists():
        log(f"reusing {rad}")
        direct, diffuse = np.load(rad / "direct.npy"), np.load(rad / "diffuse.npy")
    else:
        quick = ("-ab", "1", "-ad", "1024", "-lw", "1e-3")
        settings = RadianceSettings(
            total=quick if args.quick else RadianceSettings.total,
            sun_method=args.sun_method,
            processes=args.processes,
        )
        log(f"Radiance on {ref.topology.n_cells} cells -> {rad}")
        t0 = time.time()
        direct, diffuse = annual_irradiance(
            ref, weather, [out / "scene.rad"], rad, settings, args.radiance_bin
        )
        np.save(rad / "direct.npy", direct)
        np.save(rad / "diffuse.npy", diffuse)
        log(f"Radiance done in {time.time() - t0:.0f} s")

    day = weather.times.day_of_year.to_numpy()
    hours = np.flatnonzero((day - 1) % args.every_day == 0)
    scale = len(weather.times) / len(hours)
    summary = {
        "every_day": args.every_day,
        "quick_radiance": args.quick,
        "radiance": json.loads((rad / "radiance.json").read_text())
        if (rad / "radiance.json").exists()
        else None,
        "runs": {},
    }
    detail = not args.no_module_detail
    carbon = None
    if args.carbon:
        if not detail:
            raise SystemExit("--carbon needs module detail")
        intensity, info = read_intensity(args.carbon, weather)
        carbon = (intensity, info, load_embodied(args.embodied))
    modules = {}
    for shading in ("shaded", "unshaded"):
        for w in WIRINGS:
            lay = layouts[w]
            if shading == "shaded":
                cond = conditions_from_sensors(
                    lay, weather, None, direct, diffuse, hours=hours
                )
            else:
                cond = conditions_unshaded(lay, weather, hours=hours)
            t0 = time.time()
            res = simulate(
                lay.topology, cond, workers=args.workers, module_detail=detail
            )
            extra = {}
            if shading == "shaded":
                free = conditions_unshaded(lay, weather, hours=hours)
                extra["unshaded_irradiance"] = module_mean_irradiance(
                    lay.topology, free.irradiance
                )
                if detail:
                    extra["unshaded_ideal"] = simulate(
                        lay.topology, free, workers=args.workers, ideal_only=True
                    ).modules
                extra["carbon"] = carbon
            inputs = run_inputs(
                args.weather,
                out / f"layout_{w}.json",
                "radiance" if shading == "shaded" else "unshaded",
                every_day=args.every_day,
                radiance=summary["radiance"] if shading == "shaded" else None,
            )
            doc = results_document(res, lay, scale, inputs=inputs, **extra)
            d = out / f"{w}_{shading}"
            d.mkdir(exist_ok=True)
            (d / "results.json").write_text(json.dumps(doc, indent=1))
            s = doc["summary"]
            summary["runs"][f"{w}_{shading}"] = {
                "energy_kwh": s["energy_kwh"],
                "specific_yield": s["specific_yield_kwh_per_kwp"],
                "monthly_kwh": s["monthly_kwh"],
                "seconds": round(time.time() - t0, 1),
            }
            if doc.get("carbon"):
                c = doc["carbon"]
                summary["runs"][f"{w}_{shading}"]["carbon"] = {
                    "payback_years": c["system"]["payback_years"],
                    "breakeven_irradiation_kwh_m2": c["breakeven_irradiation_kwh_m2"],
                    "embodied_kg": c["system"]["embodied_modules_kg"]
                    + c["system"]["embodied_converters_kg"],
                    "avoided_kg_per_year": c["system"]["avoided_kg_per_year"],
                    "outside_range_converters": c["outside_range_converters"],
                }
            if w == "optimisers" and detail:
                modules[shading] = {
                    k: v["ideal_kwh"] for k, v in doc["modules"].items()
                }
            log(
                f"{w} {shading}: {s['energy_kwh']:.0f} kWh, {s['specific_yield_kwh_per_kwp']:.0f} kWh/kWp"
            )
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    (out / "modules.json").write_text(json.dumps(modules, indent=1))
    log("done")


if __name__ == "__main__":
    main()
