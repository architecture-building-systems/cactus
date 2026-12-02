"""Topology to and from JSON (plan docs/plans/topology.md, 3.6).

Every node carries a ``type`` tag and is decoded through one table. Unknown
tags, unknown keys and missing required keys raise ``ValueError``. Floats are
written with Python's shortest exact repr, so a round trip is exact.
"""

import dataclasses
import json

from ..electrical import CellParameters
from .nodes import (
    Cells,
    Converter,
    Diode,
    Module,
    ModuleType,
    Parallel,
    Series,
    Topology,
)

FORMAT = "cactus-topology"
#: Version written. Version 0 (phase 2a, no converters) has the same schema
#: without the "converter" node and is still read.
VERSION = 1
READABLE_VERSIONS = (0, 1)

_CELL_FIELDS = [f.name for f in dataclasses.fields(CellParameters)]


def _diode_to(d):
    return (
        None
        if d is None
        else {
            "forward_voltage": d.forward_voltage,
            "reverse_voltage": d.reverse_voltage,
        }
    )


def _diode_from(d, where):
    if d is None:
        return None
    _keys(d, {"forward_voltage", "reverse_voltage"}, set(), where)
    return Diode(**d)


def _keys(d, allowed, required, where):
    if not isinstance(d, dict):
        raise ValueError(f"{where}: expected an object, got {type(d).__name__}")
    extra = set(d) - allowed
    if extra:
        raise ValueError(f"{where}: unknown keys {sorted(extra)}")
    missing = required - set(d)
    if missing:
        raise ValueError(f"{where}: missing keys {sorted(missing)}")


def _int(value, where):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{where}: expected an integer, got {value!r}")
    return value


# --- node codecs ---------------------------------------------------------------
# tag -> (class, encode(node) -> dict, decode(dict, where) -> node)


def _enc_series(n):
    return {
        "type": "series",
        "bypass": _diode_to(n.bypass),
        "blocking": _diode_to(n.blocking),
        "children": [node_to_dict(c) for c in n.children],
    }


def _dec_series(d, where):
    _keys(d, {"type", "bypass", "blocking", "children"}, {"children"}, where)
    return Series(
        tuple(node_from_dict(c, f"{where}/{i}") for i, c in enumerate(d["children"])),
        bypass=_diode_from(d.get("bypass"), f"{where}.bypass"),
        blocking=_diode_from(d.get("blocking"), f"{where}.blocking"),
    )


def _enc_parallel(n):
    return {"type": "parallel", "children": [node_to_dict(c) for c in n.children]}


def _dec_parallel(d, where):
    _keys(d, {"type", "children"}, {"children"}, where)
    return Parallel(
        tuple(node_from_dict(c, f"{where}/{i}") for i, c in enumerate(d["children"]))
    )


def _enc_cells(n):
    return {"type": "cells", "count": n.count}


def _dec_cells(d, where):
    _keys(d, {"type", "count"}, {"count"}, where)
    return Cells(_int(d["count"], f"{where}.count"))


def _enc_module(n):
    return {
        "type": "module",
        "name": n.name,
        "module_type": n.module_type,
        "first_cell": n.first_cell,
    }


def _dec_module(d, where):
    _keys(
        d,
        {"type", "name", "module_type", "first_cell"},
        {"name", "module_type", "first_cell"},
        where,
    )
    return Module(
        d["name"], d["module_type"], _int(d["first_cell"], f"{where}.first_cell")
    )


def _enc_converter(n):
    return {
        "type": "converter",
        "kind": n.kind,
        "efficiency": n.efficiency,
        "window": None if n.window is None else list(n.window),
        "max_current": n.max_current,
        "max_power": n.max_power,
        "child": node_to_dict(n.child),
    }


def _dec_converter(d, where):
    allowed = {
        "type",
        "kind",
        "efficiency",
        "window",
        "max_current",
        "max_power",
        "child",
    }
    _keys(d, allowed, {"kind", "child"}, where)
    kw = {
        k: d[k]
        for k in ("efficiency", "window", "max_current", "max_power")
        if d.get(k) is not None
    }
    return Converter(d["kind"], node_from_dict(d["child"], f"{where}/0"), **kw)


NODE_CODECS = {
    "converter": (Converter, _enc_converter, _dec_converter),
    "series": (Series, _enc_series, _dec_series),
    "parallel": (Parallel, _enc_parallel, _dec_parallel),
    "cells": (Cells, _enc_cells, _dec_cells),
    "module": (Module, _enc_module, _dec_module),
}


def register_node(tag, cls, encode, decode):
    """Add a node type to the JSON table (used by phase 2b's converters)."""
    NODE_CODECS[tag] = (cls, encode, decode)


def node_to_dict(node) -> dict:
    for cls, enc, _ in NODE_CODECS.values():
        if type(node) is cls:
            return enc(node)
    raise ValueError(f"cannot serialise node type {type(node).__name__}")


def node_from_dict(d, where="root"):
    if not isinstance(d, dict) or "type" not in d:
        raise ValueError(f"{where}: a node needs a 'type'")
    codec = NODE_CODECS.get(d["type"])
    if codec is None:
        raise ValueError(f"{where}: unknown node type {d['type']!r}")
    return codec[2](d, where)


# --- documents -----------------------------------------------------------------


def module_type_to_dict(mt: ModuleType) -> dict:
    return {
        "name": mt.name,
        "cell": dataclasses.asdict(mt.cell),
        "circuit": node_to_dict(mt.circuit),
    }


def module_type_from_dict(d, where) -> ModuleType:
    _keys(d, {"name", "cell", "circuit"}, {"name", "cell", "circuit"}, where)
    _keys(d["cell"], set(_CELL_FIELDS), set(_CELL_FIELDS[:6]), f"{where}.cell")
    return ModuleType(
        d["name"],
        CellParameters(**d["cell"]),
        node_from_dict(d["circuit"], f"{where}.circuit"),
    )


def to_dict(topology: Topology) -> dict:
    return {
        "format": FORMAT,
        "version": VERSION,
        "module_types": [module_type_to_dict(mt) for mt in topology.module_types],
        "root": node_to_dict(topology.root),
    }


def from_dict(d) -> Topology:
    _keys(
        d,
        {"format", "version", "module_types", "root"},
        {"format", "version", "module_types", "root"},
        "document",
    )
    if d["format"] != FORMAT:
        raise ValueError(f"format must be {FORMAT!r}, got {d['format']!r}")
    if d["version"] not in READABLE_VERSIONS or isinstance(d["version"], bool):
        raise ValueError(
            f"version must be one of {READABLE_VERSIONS}, got {d['version']!r}"
        )
    types = tuple(
        module_type_from_dict(m, f"module_types/{i}")
        for i, m in enumerate(d["module_types"])
    )
    return Topology(types, node_from_dict(d["root"]))


def to_json(topology: Topology, indent: int | None = 1) -> str:
    return json.dumps(to_dict(topology), indent=indent, allow_nan=False)


def from_json(text: str) -> Topology:
    return from_dict(json.loads(text))
