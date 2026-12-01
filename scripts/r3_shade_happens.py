"""Reference case R3: the 26_shade_happens west facade, re-run with CACTUS.

Inputs (read-only, from the study folder): the Workbench panelizer pickle, the
stored Radiance results at the 15855-sensor grid (direct and diffuse), the
sensor grid, the EPW, the device's diode map and the interconnection maps.

Wirings (all with the same module curves; see docs/plans/build-v0.1.md, section 4):

* MLC: an optimiser on every module (the study's I1).
* SPR-string: each row string on its own MPPT input.
* SPR-bus: row strings of one module size in parallel on one MPPT input,
  blocking diode on each string (the study's I3 hardware, as Justin
  described it: series strings connected in parallel).

Run from the repo root:

    uv run --with pyarrow --with openpyxl python scripts/r3_shade_happens.py \
        --study PATH/26_shade_happens --sensors PTS --out OUT [--every 3]   (every 3rd day, scaled to a year)
"""

import argparse
import json
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from cactus.analysis import summary
from cactus.conditions import conditions_from_sensors
from cactus.layout import Layout, ModuleSpec
from cactus.legacy import read_pickle, read_workbench_surface
from cactus.simulate import simulate
from cactus.topology import Module, Topology, count_components, solve_power
from cactus.topology.build import module_converters, string_inverters
from cactus.topology.nodes import Converter, Diode, Parallel, Series
from cactus.weather import read_weather

# IPV_Workbench device D022 (cactus_devices.csv): module-level values, 54 cells.
D022 = {
    "I_L_ref": 9.711588,
    "I_o_ref": 1.77e-11,
    "R_s": 0.139058,
    "R_sh_ref": 116.405067,
    "a_ref": 1.396773,
    "alpha_sc": 0.00291,
}
SBE = "cactus/sbe23"


def grid_map(xlsx, sheet, name):
    df = (
        pd.read_excel(xlsx, sheet_name=sheet, index_col=0)
        .stack()
        .dropna()
        .reset_index()
    )
    df.columns = ["row", "col", name]
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--study", required=True)
    ap.add_argument("--sensors", required=True)
    ap.add_argument(
        "--direct", help=".npy (8760 x sensors); default: the study's direct.lz4"
    )
    ap.add_argument("--diffuse")
    ap.add_argument("--out", required=True)
    ap.add_argument("--every", type=int, default=1, help="simulate every Nth day")
    ap.add_argument("--workers", type=int, default=0)
    ap.add_argument("--only", nargs="+", help="wirings to run (default: all)")
    args = ap.parse_args()
    study = Path(args.study)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    doc = read_pickle(
        study
        / SBE
        / "inputs/hosts/B3333/base/panelizer/D022_solar_glass_B3333_raw.pickle"
    )
    maps = (
        study
        / SBE
        / "inputs/shared/cell_module_data/map_files/monoSi_hof_basic_portrait_maps.xlsx"
    )
    diode_map = pd.read_excel(maps, sheet_name="subdiode", header=None).to_numpy()
    types, legacy = read_workbench_surface(
        doc, "{3333;0}", D022, 54, 1, diode_map, "d022"
    )
    by_index = {m.index: m for m in legacy}

    xlsx = study / "interconnection_maps.xlsx"
    grid = grid_map(xlsx, "module_index", "index").merge(
        grid_map(xlsx, "row_strings", "string")
    )
    grid = grid.merge(grid_map(xlsx, "module_size", "size")).astype(int)
    if set(grid["index"]) != set(by_index):
        raise ValueError(
            "interconnection map and panelizer export list different modules"
        )

    # cells numbered in module index order
    n_of = {t.name: t.n_cells for t in types}
    first, nodes = 0, {}
    for m in sorted(legacy, key=lambda x: x.index):
        nodes[m.index] = Module(m.name, m.module_type, first)
        first += n_of[m.module_type]

    strings = []
    for (size, s), g in grid.groupby(["size", "string"]):
        mods = tuple(nodes[i] for i in g.sort_values("col")["index"])
        strings.append((size, mods))

    wirings = {"MLC": module_converters([nodes[i] for i in sorted(nodes)])}
    wirings["SPR-string"] = string_inverters([Series(m) for _, m in strings])
    bus = []
    for size in sorted({sz for sz, _ in strings}):
        ss = [Series(m, blocking=Diode()) for sz, m in strings if sz == size]
        bus.append(Converter("mppt", ss[0] if len(ss) == 1 else Parallel(tuple(ss))))
    wirings["SPR-bus"] = Parallel(tuple(bus))

    weather = read_weather(study / "zrh.epw")
    sensors = np.loadtxt(args.sensors)[:, :3]
    if args.direct:
        direct, diffuse = (
            np.load(args.direct, mmap_mode="r"),
            np.load(args.diffuse, mmap_mode="r"),
        )
    else:
        irr = study / SBE / "outputs/B3333/base/irradiance/3333_0"
        direct = pd.read_feather(irr / "direct.lz4").iloc[:, 1:].to_numpy(np.float32)
        diffuse = pd.read_feather(irr / "diffuse.lz4").iloc[:, 1:].to_numpy(np.float32)
    hours = np.flatnonzero(
        (np.arange(8760) // 24) % args.every == 0
    )  # every Nth whole day
    from scipy.spatial import cKDTree

    pts = np.vstack([m.points for m in legacy])
    dist = cKDTree(sensors).query(pts)[0]
    report = {
        "every": args.every,
        "cell_to_sensor_m": {
            f"p{q}": float(np.percentile(dist, q)) for q in (50, 90, 95, 99, 100)
        },
        "wirings": {},
    }
    print("cell to nearest sensor (m):", report["cell_to_sensor_m"], flush=True)
    for name, root in wirings.items():
        if args.only and name not in args.only:
            continue
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            topo = Topology(tuple(types), root)
        layout = Layout(
            topo,
            {m.name: m.points for m in legacy},
            {m.name: m.normals for m in legacy},
            weather.site,
            module_specs={t.name: ModuleSpec(noct=47.0) for t in types},
        )
        cond = conditions_from_sensors(
            layout,
            weather,
            sensors,
            direct,
            diffuse,
            k=1,
            max_distance=2.0,
            hours=hours,
        )
        t0 = time.time()
        k = int(np.argmax(cond.irradiance.max(axis=1)))
        solve_power(topo, cond.irradiance[k], cond.temperature[k])
        print(name, "one step", round(time.time() - t0, 3), "s", flush=True)
        t0 = time.time()
        res = simulate(topo, cond, workers=args.workers, module_level=(name == "MLC"))
        s = summary(res, layout, hours_per_step=8760 / len(hours))
        s["seconds"] = round(time.time() - t0, 1)
        s["warnings"] = [str(w.message) for w in caught]
        s["components"] = str(count_components(topo))
        report["wirings"][name] = s
        res.frame().to_csv(out / f"r3_{name}.csv")
        print(
            name,
            round(s["energy_kwh"]),
            "kWh",
            round(s["specific_yield_kwh_per_kwp"]),
            "kWh/kWp",
            s["seconds"],
            "s",
            flush=True,
        )
    (out / "r3_summary.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
