"""Command-line entry point: ``cactus`` (plan docs/plans/build-v0.1.md, section 8).

    cactus check LAYOUT
    cactus library
    cactus run LAYOUT --weather EPW --out DIR [irradiance source] [options]
    cactus report RESULTS --layout LAYOUT --out PDF [--compare LABEL=RESULTS ...] [--title T]

Irradiance source, one of:
    --unshaded                       weather file only, no shading
    --sensors PTS --direct F --diffuse F
                                     stored results at sensor points (.npy,
                                     .csv or Radiance ASCII matrix, n_hours x n_sensors)
    --scene RAD [RAD ...]            run Radiance on the layout's cells

``run`` writes ``results.json`` (format ``cactus-results``) and ``hourly.csv``
to ``--out`` and prints the summary. ``report`` writes the standard PDF report
(needs the ``report`` extra: ``pip install "solar-cactus[report]"``).
"""

import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np

from . import __version__
from .analysis import results_document, run_inputs
from .conditions import conditions_from_sensors, conditions_unshaded
from .devices import library
from .layout import read_layout
from .simulate import simulate
from .topology import count_components, module_type_mpp
from .weather import read_weather


def _load_values(path) -> np.ndarray:
    p = Path(path)
    if p.suffix == ".npy":
        return np.load(p)
    if p.suffix == ".csv":
        return np.loadtxt(p, delimiter=",")
    from .radiance import read_matrix

    return read_matrix(p)


def _load_layout(path):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        layout = read_layout(path)
    return layout, [str(w.message) for w in caught]


def cmd_check(args) -> int:
    layout, warns = _load_layout(args.layout)
    t = layout.topology
    counts = count_components(t)
    print(f"layout {args.layout}: {len(t.modules)} modules, {t.n_cells} cells")
    print(f"components: {counts}")
    for w in warns:
        print(f"warning: {w}")
    return 0


def cmd_library(args) -> int:
    for name, mt in library().items():
        i, v, p = module_type_mpp(mt)
        print(f"{name}: {mt.n_cells} cells, Pmp {p:.1f} W at {v:.2f} V, {i:.2f} A")
    return 0


def _hours(weather, every_day: int, days: str | None):
    """Rows to simulate: whole days, so the daily cycle is kept (every Nth
    hour would alias with the 24-hour day)."""
    if every_day < 1:
        raise ValueError("--every-day must be >= 1")
    day = weather.times.day_of_year.to_numpy()
    keep = (day - 1) % every_day == 0
    if days:
        keep &= np.isin(day, [int(d) for d in days.split(",")])
    return np.flatnonzero(keep)


def cmd_run(args) -> int:
    layout, warns = _load_layout(args.layout)
    weather = read_weather(args.weather)
    hours = _hours(weather, args.every_day, args.days)
    sources = sum([args.unshaded, args.sensors is not None, args.scene is not None])
    if sources != 1:
        raise ValueError("give exactly one of --unshaded, --sensors or --scene")
    radiance_report = None
    if args.unshaded:
        source = "unshaded"
        cond = conditions_unshaded(layout, weather, albedo=args.albedo, hours=hours)
    elif args.sensors is not None:
        if args.direct is None or args.diffuse is None:
            raise ValueError("--sensors needs --direct and --diffuse")
        source = "sensors"
        pts = np.loadtxt(args.sensors)[:, :3]
        cond = conditions_from_sensors(
            layout,
            weather,
            pts,
            _load_values(args.direct),
            _load_values(args.diffuse),
            k=args.nearest,
            max_distance=args.max_distance,
            hours=hours,
        )
    else:
        from .radiance import annual_irradiance

        source = "radiance"
        work = Path(args.out) / "radiance"
        direct, diffuse = annual_irradiance(
            layout,
            weather,
            args.scene,
            work,
            radiance_bin=args.radiance_bin,
        )
        if (work / "radiance.json").exists():
            radiance_report = json.loads((work / "radiance.json").read_text())
        cond = conditions_from_sensors(
            layout, weather, None, direct, diffuse, hours=hours
        )
    detail = not args.no_module_level
    if args.carbon and not detail:
        raise ValueError("--carbon needs module detail; drop --no-module-level")
    result = simulate(
        layout.topology,
        cond,
        workers=args.workers,
        module_detail=detail,
    )
    unshaded_irr = unshaded_ideal = None
    if source != "unshaded":
        from .simulate import module_mean_irradiance

        free = conditions_unshaded(layout, weather, albedo=args.albedo, hours=hours)
        unshaded_irr = module_mean_irradiance(layout.topology, free.irradiance)
        if detail:
            unshaded_ideal = simulate(
                layout.topology, free, workers=args.workers, ideal_only=True
            ).modules
    carbon = None
    if args.carbon:
        from .analysis import load_embodied
        from .carbon import read_intensity

        intensity, info = read_intensity(args.carbon, weather)
        carbon = (intensity, info, load_embodied(args.embodied))
    hours_per_step = len(weather.times) / max(len(hours), 1)
    inputs = run_inputs(
        args.weather,
        args.layout,
        source,
        every_day=args.every_day,
        radiance=radiance_report,
        days=[int(d) for d in args.days.split(",")] if args.days else None,
    )
    doc = results_document(
        result,
        layout,
        hours_per_step,
        warns,
        inputs,
        unshaded_irradiance=unshaded_irr,
        unshaded_ideal=unshaded_ideal,
        carbon=carbon,
    )
    if "carbon" in doc and doc["carbon"]["outside_range_converters"]:
        doc["warnings"].append(
            f"{doc['carbon']['outside_range_converters']} converters lie outside the "
            "2.5-20 kW range of the inverter carbon data; their per-kWp value is held "
            "at the nearest end"
        )
        warns = doc["warnings"]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(doc, indent=1, allow_nan=False))
    result.frame().to_csv(out / "hourly.csv")
    s = doc["summary"]
    print(
        f"{s['energy_kwh']:.1f} kWh/year, {s['specific_yield_kwh_per_kwp']:.0f} kWh/kWp "
        f"({len(hours)} steps, x{hours_per_step:.2f})"
    )
    if "wiring_loss_fraction" in s:
        print(
            f"loss against module-level conversion: {100 * s['wiring_loss_fraction']:.1f} %"
        )
    if "carbon" in doc:
        c = doc["carbon"]
        pb = c["system"]["payback_years"]
        print(
            f"carbon payback {'beyond the lifetime' if pb is None else f'{pb:.1f} years'}, "
            f"break-even {c['breakeven_irradiation_kwh_m2']:.0f} kWh/m2a"
        )
    for w in warns:
        print(f"warning: {w}")
    print(f"wrote {out / 'results.json'}")
    return 0


def _compare_pairs(items) -> dict:
    out = {}
    for item in items or ():
        label, sep, path = item.partition("=")
        if not sep or not label or not path:
            raise ValueError(f"--compare takes LABEL=RESULTS.json, got {item!r}")
        if label in out:
            raise ValueError(f"--compare label {label!r} given twice")
        out[label] = Path(path)
    return out


def cmd_report(args) -> int:
    compare = _compare_pairs(args.compare)
    from .report import make_report

    out = make_report(
        Path(args.results),
        Path(args.layout),
        Path(args.out),
        compare=compare,
        title=args.title,
    )
    print(f"wrote {out}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="cactus", description="CACTUS BIPV array simulation"
    )
    parser.add_argument("--version", action="version", version=f"cactus {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check", help="validate a layout file")
    p.add_argument("layout")
    p.set_defaults(func=cmd_check)
    p = sub.add_parser("library", help="list built-in module types")
    p.set_defaults(func=cmd_library)
    p = sub.add_parser("run", help="simulate a year")
    p.add_argument("layout")
    p.add_argument("--weather", required=True, help="EPW file")
    p.add_argument("--out", required=True, help="output folder")
    p.add_argument("--unshaded", action="store_true")
    p.add_argument("--albedo", type=float, default=0.2)
    p.add_argument("--sensors")
    p.add_argument("--direct")
    p.add_argument("--diffuse")
    p.add_argument("--nearest", type=int, default=1)
    p.add_argument("--max-distance", type=float, default=0.5)
    p.add_argument("--scene", nargs="+")
    p.add_argument("--radiance-bin")
    p.add_argument(
        "--every-day",
        type=int,
        default=1,
        help="simulate every Nth day (scaled to a year)",
    )
    p.add_argument("--days", help="comma-separated days of year to simulate")
    p.add_argument(
        "--carbon",
        help="grid carbon intensity CSV, gCO2e/kWh: hourly (UTC), monthly or annual",
    )
    p.add_argument(
        "--embodied",
        help="cactus-embodied JSON overriding the built-in embodied carbon factors",
    )
    p.add_argument("--workers", type=int, default=0, help="processes (0 = all CPUs)")
    p.add_argument(
        "--no-module-level", action="store_true", help="skip per-module ideal power"
    )
    p.set_defaults(func=cmd_run)
    p = sub.add_parser("report", help="standard PDF report from a results file")
    p.add_argument("results", help="results.json of the main run (version 2)")
    p.add_argument("--layout", required=True, help="the layout file of the run")
    p.add_argument("--out", required=True, help="PDF to write")
    p.add_argument(
        "--compare",
        nargs="+",
        metavar="LABEL=RESULTS",
        help="other runs of the same modules, each with a label",
    )
    p.add_argument("--title", help="report title (default: the results file's folder)")
    p.set_defaults(func=cmd_report)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, RuntimeError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
