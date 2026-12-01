"""Grasshopper side of CACTUS: build the layout file, run CACTUS, read results.

Standard library only, so it runs in Rhino 8's CPython 3.9 script component
without installing anything. CACTUS itself (Python 3.13) runs as a separate
program; the two exchange the layout and results files (AGENTS.md,
Contracts). The component scripts in this folder are thin wrappers around the
functions below, which are tested outside Rhino (tests/test_grasshopper.py).
"""

import json
import os
import subprocess

WIRINGS = ("central", "strings", "optimisers", "microinverters")


def _module(name, module_type, first_cell):
    return {
        "type": "module",
        "name": name,
        "module_type": module_type,
        "first_cell": first_cell,
    }


def _converter(kind, child, efficiency=1.0, window=None):
    return {
        "type": "converter",
        "kind": kind,
        "efficiency": efficiency,
        "window": window,
        "max_current": None,
        "max_power": None,
        "child": child,
    }


def build_topology(
    names,
    cell_counts,
    module_type,
    wiring,
    string_ids=None,
    blocking=False,
    efficiency=1.0,
    window=None,
):
    """Topology document (``cactus-topology`` version 1) for one module type.

    ``names``: module names in order; ``cell_counts``: cells per module (must
    equal the module type's cell count; CACTUS checks). ``string_ids``: one
    string label per module for ``central`` and ``strings``; modules of one
    string are connected in series in the order given.
    """
    if wiring not in WIRINGS:
        raise ValueError(f"wiring must be one of {WIRINGS}")
    if len(names) != len(cell_counts) or len(set(names)) != len(names):
        raise ValueError("names must be unique and match cell_counts")
    first, modules = 0, []
    for name, n in zip(names, cell_counts):
        modules.append(_module(name, module_type, first))
        first += int(n)
    if wiring in ("optimisers", "microinverters"):
        kind = "optimiser" if wiring == "optimisers" else "microinverter"
        kids = [_converter(kind, m, efficiency) for m in modules]
        root = kids[0] if len(kids) == 1 else {"type": "parallel", "children": kids}
    else:
        if string_ids is None or len(string_ids) != len(names):
            raise ValueError("central and strings wiring need one string id per module")
        order, groups = [], {}
        for sid, m in zip(string_ids, modules):
            if sid not in groups:
                order.append(sid)
                groups[sid] = []
            groups[sid].append(m)
        diode = (
            {"forward_voltage": 0.5, "reverse_voltage": 1000.0} if blocking else None
        )
        strings = [
            {"type": "series", "bypass": None, "blocking": diode, "children": groups[s]}
            for s in order
        ]
        if wiring == "strings":
            kids = [_converter("mppt", s, efficiency, window) for s in strings]
            root = kids[0] if len(kids) == 1 else {"type": "parallel", "children": kids}
        else:
            bus = (
                strings[0]
                if len(strings) == 1
                else {"type": "parallel", "children": strings}
            )
            root = (
                bus
                if (efficiency == 1.0 and window is None)
                else _converter("mppt", bus, efficiency, window)
            )
    return {
        "format": "cactus-topology",
        "version": 1,
        "module_types": [{"name": module_type, "library": module_type}],
        "root": root,
    }


def build_layout(
    names,
    points,
    normals,
    module_type,
    wiring,
    string_ids=None,
    site=None,
    surfaces=None,
    noct=45.0,
    area=None,
    **topology_options,
):
    """Layout document (``cactus-layout`` version 1).

    ``points``: per module, a list of ``[x, y, z]`` cell centres in the module
    type's cell order. ``normals``: per module, one ``[x, y, z]``.
    ``site``: ``{"latitude", "longitude", "elevation", "timezone"}`` or None
    (then the weather file's location is used).
    """
    if not (len(names) == len(points) == len(normals)):
        raise ValueError("names, points and normals need one entry per module")
    topo = build_topology(
        names,
        [len(p) for p in points],
        module_type,
        wiring,
        string_ids,
        **topology_options,
    )
    mods = {}
    for k, name in enumerate(names):
        entry = {
            "points": [list(map(float, p)) for p in points[k]],
            "normals": list(map(float, normals[k])),
        }
        if surfaces is not None:
            entry["surface"] = str(surfaces[k])
        mods[name] = entry
    return {
        "format": "cactus-layout",
        "version": 1,
        "site": site,
        "topology": topo,
        "modules": mods,
        "module_specs": {module_type: {"noct": noct, "iam_a_r": 0.17, "area": area}},
    }


def write_json(doc, path):
    folder = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(folder):
        os.makedirs(folder)
    with open(path, "w") as fp:
        json.dump(doc, fp)
    return path


def run_command(
    cactus_project,
    layout_path,
    weather_path,
    out_dir,
    mode="unshaded",
    every_day=1,
    sensors=None,
    direct=None,
    diffuse=None,
    uv="uv",
):
    """Command line for ``cactus run`` via uv in the CACTUS project folder."""
    cmd = [
        uv,
        "run",
        "--project",
        cactus_project,
        "cactus",
        "run",
        layout_path,
        "--weather",
        weather_path,
        "--out",
        out_dir,
        "--every-day",
        str(int(every_day)),
    ]
    if mode == "unshaded":
        cmd.append("--unshaded")
    elif mode == "sensors":
        if not (sensors and direct and diffuse):
            raise ValueError("mode 'sensors' needs sensors, direct and diffuse files")
        cmd += ["--sensors", sensors, "--direct", direct, "--diffuse", diffuse]
    else:
        raise ValueError("mode must be 'unshaded' or 'sensors'")
    return cmd


def run(cmd, timeout=3600):
    """Run CACTUS; returns (exit code, combined output)."""
    proc = subprocess.run(
        cmd,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout.decode("utf-8", "replace")


def read_results(path, names=None):
    """``(summary, per-module ideal kWh in the order of names)`` from results.json."""
    with open(path) as fp:
        doc = json.load(fp)
    if doc.get("format") != "cactus-results":
        raise ValueError(f"not a CACTUS results file: {path}")
    names = list(doc["modules"]) if names is None else list(names)
    values = [doc["modules"][n].get("ideal_kwh") for n in names]
    return doc["summary"], values
