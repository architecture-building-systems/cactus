"""Topology as data: module templates, the array tree, its solve and component count."""

from .checks import CURRENT_CLASS_TOLERANCE, check_topology
from .count import ComponentCount, count_components
from .nodes import (
    CONVERTER_KINDS,
    Cells,
    Converter,
    Diode,
    Module,
    ModuleType,
    Parallel,
    Series,
    Topology,
    TopologyWarning,
    iter_nodes,
)
from .serialise import from_dict, from_json, to_dict, to_json
from .solve import (
    ArrayPower,
    ConverterOutput,
    ModuleDetail,
    ParallelRangeError,
    module_powers,
    module_type_mpp,
    solve,
    solve_detail,
    solve_power,
)

__all__ = [
    "CONVERTER_KINDS",
    "CURRENT_CLASS_TOLERANCE",
    "ArrayPower",
    "Cells",
    "ComponentCount",
    "Converter",
    "ConverterOutput",
    "Diode",
    "Module",
    "ModuleDetail",
    "ModuleType",
    "Parallel",
    "ParallelRangeError",
    "Series",
    "Topology",
    "TopologyWarning",
    "check_topology",
    "count_components",
    "from_dict",
    "from_json",
    "iter_nodes",
    "module_powers",
    "module_type_mpp",
    "solve",
    "solve_detail",
    "solve_power",
    "to_dict",
    "to_json",
]
