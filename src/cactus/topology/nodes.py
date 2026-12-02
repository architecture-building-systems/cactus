"""Topology as data: a tree of series and parallel connections.

A ``ModuleType`` is a template: cell parameters and a circuit of ``Series``,
``Parallel`` and ``Cells``. A ``Topology`` is the array: module types and a
root tree of ``Series``, ``Parallel`` and ``Module``. Diodes are attributes
of the node they act on (invariant 1 stated as data). Each module owns a
contiguous block of cell indices into the per-time-step irradiance and
temperature arrays.

Plan: docs/plans/topology.md, section 3.1.
"""

import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field

import numpy as np

from ..electrical import CellParameters


class TopologyWarning(UserWarning):
    """A layout that is legal but usually a design mistake."""


def _is_int(value) -> bool:
    return isinstance(value, (int, np.integer)) and not isinstance(value, bool)


@dataclass(frozen=True)
class Diode:
    """Ideal diode. A bypass diode uses the forward voltage; a blocking diode both."""

    forward_voltage: float = 0.5
    reverse_voltage: float = 1000.0

    def __post_init__(self):
        if not (
            np.isfinite(self.forward_voltage) and np.isfinite(self.reverse_voltage)
        ):
            raise ValueError("diode voltages must be finite")
        if self.forward_voltage < 0:
            raise ValueError(
                f"forward_voltage must be >= 0, got {self.forward_voltage}"
            )
        if self.reverse_voltage <= 0:
            raise ValueError(f"reverse_voltage must be > 0, got {self.reverse_voltage}")


@dataclass(frozen=True)
class Cells:
    """``count`` cells of the enclosing module in series. Leaf of a module template."""

    count: int

    def __post_init__(self):
        if not _is_int(self.count) or self.count < 1:
            raise ValueError(f"Cells.count must be an int >= 1, got {self.count!r}")


@dataclass(frozen=True)
class Module:
    """One module, owning cells ``first_cell`` .. ``first_cell + n_cells - 1``."""

    name: str
    module_type: str
    first_cell: int

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("Module.name must be a non-empty string")
        if not isinstance(self.module_type, str) or not self.module_type:
            raise ValueError("Module.module_type must be a non-empty string")
        if not _is_int(self.first_cell) or self.first_cell < 0:
            raise ValueError(
                f"Module.first_cell must be an int >= 0, got {self.first_cell!r}"
            )


@dataclass(frozen=True)
class Series:
    """Children in series. ``bypass``: a diode across this node. ``blocking``: a
    diode in series with this node, applied after the bypass."""

    children: tuple
    bypass: Diode | None = None
    blocking: Diode | None = None

    def __post_init__(self):
        object.__setattr__(self, "children", tuple(self.children))
        if len(self.children) < 1:
            raise ValueError("Series needs at least one child")
        for d in (self.bypass, self.blocking):
            if d is not None and not isinstance(d, Diode):
                raise ValueError("bypass and blocking must be Diode or None")


@dataclass(frozen=True)
class Parallel:
    """Children in parallel."""

    children: tuple

    def __post_init__(self):
        object.__setattr__(self, "children", tuple(self.children))
        if len(self.children) < 2:
            raise ValueError("Parallel needs at least two children")


CONVERTER_KINDS = ("optimiser", "microinverter", "mppt")


@dataclass(frozen=True)
class Converter:
    """A boundary where the solve takes the maximum power point of ``child``
    and passes power, not a curve, upward.

    ``kind``: "optimiser" (module DC-DC), "microinverter" or "mppt" (one
    inverter input). The kind is a label for counting; all kinds solve the
    same way. ``efficiency``: constant fraction of input power delivered.
    ``window`` (V) and ``max_current`` (A) restrict the operating point when
    ``child`` is an IV curve; with converters below, the child's power is
    passed through. ``max_power`` (W) clips the output. Above converters,
    powers add in ``Series`` and ``Parallel``.
    """

    kind: str
    child: object
    efficiency: float = 1.0
    window: tuple | None = None
    max_current: float | None = None
    max_power: float | None = None

    def __post_init__(self):
        if self.kind not in CONVERTER_KINDS:
            raise ValueError(
                f"Converter.kind must be one of {CONVERTER_KINDS}, got {self.kind!r}"
            )
        if not (0 < self.efficiency <= 1):
            raise ValueError(f"efficiency must be in (0, 1], got {self.efficiency}")
        if self.window is not None:
            object.__setattr__(self, "window", tuple(float(x) for x in self.window))
            lo, hi = self.window if len(self.window) == 2 else (None, None)
            if lo is None or not (0 <= lo < hi):
                raise ValueError(
                    f"window must be (v_min, v_max) with 0 <= v_min < v_max, got {self.window}"
                )
        for name in ("max_current", "max_power"):
            value = getattr(self, name)
            if value is not None and not value > 0:
                raise ValueError(f"{name} must be > 0, got {value}")
        if isinstance(self.child, Cells):
            raise ValueError("a converter cannot wrap Cells directly")


def _walk(node) -> Iterator:
    yield node
    for child in getattr(node, "children", ()):
        yield from _walk(child)


def _children_of(node) -> tuple:
    """Children of any node type, including 2b's converter nodes (``child``)."""
    if hasattr(node, "children"):
        return node.children
    if hasattr(node, "child"):
        return (node.child,)
    return ()


@dataclass(frozen=True)
class ModuleType:
    """A module template: cell parameters and a circuit of Series, Parallel, Cells."""

    name: str
    cell: CellParameters
    circuit: object

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("ModuleType.name must be a non-empty string")
        if not isinstance(self.cell, CellParameters):
            raise ValueError("ModuleType.cell must be CellParameters")
        if not isinstance(self.circuit, (Cells, Series, Parallel)):
            raise ValueError("ModuleType.circuit must be Cells, Series or Parallel")
        nodes = list(_walk(self.circuit))
        if any(not isinstance(n, (Cells, Series, Parallel)) for n in nodes):
            raise ValueError(
                "a module circuit may hold only Series, Parallel and Cells"
            )
        if not any(isinstance(n, Cells) for n in nodes):
            raise ValueError("a module circuit needs at least one Cells")

    @property
    def n_cells(self) -> int:
        return sum(n.count for n in _walk(self.circuit) if isinstance(n, Cells))


@dataclass(frozen=True)
class Topology:
    """The array: module types and a root tree of Series, Parallel and Module."""

    module_types: tuple
    root: object
    _types: dict = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(self):
        object.__setattr__(self, "module_types", tuple(self.module_types))
        types = {}
        for mt in self.module_types:
            if not isinstance(mt, ModuleType):
                raise ValueError("module_types must hold ModuleType")
            if mt.name in types:
                raise ValueError(f"duplicate module type name {mt.name!r}")
            types[mt.name] = mt
        object.__setattr__(self, "_types", types)

        names = set()
        blocks = []
        for path, node, module in iter_nodes(self):
            if module is not None:
                continue  # inside a module template: checked by ModuleType
            if isinstance(node, Cells):
                raise ValueError(f"{path}: Cells may appear only inside a module type")
            if isinstance(node, Module):
                if node.name in names:
                    raise ValueError(f"duplicate module name {node.name!r}")
                names.add(node.name)
                blocks.append(
                    (
                        node.first_cell,
                        self.module_type(node.module_type).n_cells,
                        node.name,
                    )
                )
        if not blocks:
            raise ValueError("a topology needs at least one module")
        blocks.sort()
        expected = 0
        for first, n, name in blocks:
            if first != expected:
                kind = "overlaps" if first < expected else "leaves a gap before"
                raise ValueError(
                    f"module {name!r} {kind} cell {expected} (first_cell={first})"
                )
            expected = first + n

        from .checks import check_topology

        for message in check_topology(self):
            warnings.warn(message, TopologyWarning, stacklevel=3)

    def module_type(self, name: str) -> ModuleType:
        try:
            return self._types[name]
        except KeyError:
            raise ValueError(f"unknown module type {name!r}") from None

    @property
    def modules(self) -> tuple:
        return tuple(n for _, n, m in iter_nodes(self) if isinstance(n, Module))

    @property
    def n_cells(self) -> int:
        return sum(self.module_type(m.module_type).n_cells for m in self.modules)


def _segment(child, index: int) -> str:
    return child.name if isinstance(child, Module) else str(index)


def iter_nodes(topology) -> Iterator[tuple[str, object, Module | None]]:
    """Every node depth first as ``(path, node, module)``.

    Each module's circuit is inlined directly after the ``Module``; ``module``
    is the enclosing ``Module`` for template nodes and ``None`` otherwise.
    Paths: ``root``, ``root/0``, ``root/0/A01``, ``root/0/A01:circuit/1``.
    """

    def visit(node, path, module):
        if module is not None and isinstance(node, Module):
            raise ValueError(f"{path}: a module circuit may not hold a Module")
        yield path, node, module
        if isinstance(node, Module):
            mt = topology._types.get(node.module_type)
            if mt is None:
                raise ValueError(f"{path}: unknown module type {node.module_type!r}")
            yield from visit(mt.circuit, f"{path}:circuit", node)
            return
        for i, child in enumerate(_children_of(node)):
            yield from visit(child, f"{path}/{_segment(child, i)}", module)

    yield from visit(topology.root, "root", None)
