"""Component count from the same tree the solve walks (invariant 7)."""

from collections import Counter
from dataclasses import dataclass

from .nodes import Cells, Converter, Module, Series, iter_nodes


@dataclass(frozen=True)
class ComponentCount:
    modules: dict
    cells: int
    bypass_diodes: int
    blocking_diodes: int
    converters: dict = None

    def __post_init__(self):
        if self.converters is None:
            object.__setattr__(self, "converters", {})


def count_components(topology) -> ComponentCount:
    modules = Counter()
    converters = Counter()
    cells = bypass = block = 0
    for _, node, _ in iter_nodes(topology):
        if isinstance(node, Module):
            modules[node.module_type] += 1
        elif isinstance(node, Cells):
            cells += node.count
        elif isinstance(node, Series):
            bypass += node.bypass is not None
            block += node.blocking is not None
        elif isinstance(node, Converter):
            converters[node.kind] += 1
    return ComponentCount(dict(modules), cells, bypass, block, dict(converters))
