"""Warning checks on a topology (plan docs/plans/topology.md, 3.5)."""

import numpy as np

from .nodes import Converter, Module, Parallel, Series, _children_of, iter_nodes

#: Largest allowed spread (max / min - 1) of module current class along a series path.
CURRENT_CLASS_TOLERANCE = 0.02


def _modules_under(node) -> list:
    if isinstance(node, Module):
        return [node]
    out = []
    for ch in _children_of(node):
        out += _modules_under(ch)
    return out


def _series_modules(node) -> list:
    """Modules in series along ``node``, not through a Parallel."""
    if isinstance(node, Module):
        return [node]
    if isinstance(node, Series):
        out = []
        for ch in node.children:
            out += _series_modules(ch)
        return out
    return []


def check_topology(topology) -> list[str]:
    """Messages for layouts that are legal but usually mistakes.

    1. Parallel branches with unequal module counts.
    2. Modules in series whose rated currents (maximum power current at
       1000 W/m2 and 25 degC) spread by more than ``CURRENT_CLASS_TOLERANCE``.
    3. A converter with a voltage window whose input, at 1000 W/m2 and
       25 degC, has its maximum power voltage outside the window or its
       open-circuit voltage above the window's top.
    """
    from .solve import module_type_mpp

    messages = []
    parents = {}
    nodes = [(p, n) for p, n, m in iter_nodes(topology) if m is None]
    for path, node in nodes:
        for i, ch in enumerate(_children_of(node)):
            parents[id(ch)] = node
    for path, node in nodes:
        if isinstance(node, Parallel) and not any(
            _contains_converter(ch) for ch in node.children
        ):
            counts = [len(_modules_under(ch)) for ch in node.children]
            if len(set(counts)) > 1:
                messages.append(
                    f"{path}: parallel branches have unequal module counts {counts}"
                )
        if isinstance(node, Series) and not isinstance(parents.get(id(node)), Series):
            mods = _series_modules(node)
            if len(mods) < 2:
                continue
            currents = {
                m.name: module_type_mpp(topology.module_type(m.module_type))[0]
                for m in mods
            }
            lo, hi = min(currents.values()), max(currents.values())
            if lo > 0 and hi / lo - 1 > CURRENT_CLASS_TOLERANCE:
                listed = ", ".join(f"{k} {v:.3f} A" for k, v in currents.items())
                messages.append(
                    f"{path}: modules in series differ in rated current by "
                    f"{100 * (hi / lo - 1):.1f} % ({listed})"
                )
    messages += _window_messages(topology, nodes)
    return messages


def _contains_converter(node) -> bool:
    if isinstance(node, Converter):
        return True
    return any(_contains_converter(ch) for ch in _children_of(node))


def _window_messages(topology, nodes) -> list[str]:
    from ..electrical import max_power_point
    from .solve import _Evaluator, _types, evaluate_cells

    targets = [
        (p, n)
        for p, n in nodes
        if isinstance(n, Converter)
        and n.window is not None
        and not _contains_converter(n.child)
    ]
    if not targets:
        return []
    grid, v = evaluate_cells(topology, np.full(topology.n_cells, 1000.0), 25.0)
    ev = _Evaluator(v, grid, _types(topology), grid.size)
    out = []
    for path, conv in targets:
        curve = ev.curve(conv.child, f"{path}/0", [0], False)
        _, vmp, _ = max_power_point(curve)
        voc = float(np.interp(0.0, curve.current, curve.voltage))
        lo, hi = conv.window
        if not lo <= vmp <= hi or voc > hi:
            out.append(
                f"{path}: input at 1000 W/m2 and 25 degC (Vmp {vmp:.1f} V, Voc {voc:.1f} V) "
                f"is outside the converter's window [{lo:.1f}, {hi:.1f}] V"
            )
    return out
