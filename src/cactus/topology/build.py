"""Builders for common wirings (plan docs/plans/build-v0.1.md, section 4).

All take a list of ``Module`` nodes in the order they should be strung.
"""

from .nodes import Converter, Diode, Parallel, Series


def strings(modules, length: int, blocking: bool = False) -> list[Series]:
    """Consecutive modules in series strings of ``length`` (the last may be shorter)."""
    if length < 1:
        raise ValueError("string length must be >= 1")
    mods = list(modules)
    if not mods:
        raise ValueError("no modules")
    kw = {"blocking": Diode()} if blocking else {}
    return [
        Series(tuple(mods[i : i + length]), **kw) for i in range(0, len(mods), length)
    ]


def central_inverter(strings_, window=None, efficiency: float = 1.0, max_power=None):
    """All strings in parallel on one inverter input."""
    s = list(strings_)
    child = s[0] if len(s) == 1 else Parallel(tuple(s))
    if window is None and efficiency == 1.0 and max_power is None:
        return child
    return Converter(
        "mppt", child, efficiency=efficiency, window=window, max_power=max_power
    )


def string_inverters(strings_, window=None, efficiency: float = 1.0, max_power=None):
    """One MPPT input per string; outputs add."""
    convs = tuple(
        Converter("mppt", s, efficiency=efficiency, window=window, max_power=max_power)
        for s in strings_
    )
    return convs[0] if len(convs) == 1 else Parallel(convs)


def module_converters(
    modules, kind: str = "optimiser", efficiency: float = 1.0, max_power=None
):
    """One converter per module (optimisers or microinverters); outputs add."""
    convs = tuple(
        Converter(kind, m, efficiency=efficiency, max_power=max_power) for m in modules
    )
    return convs[0] if len(convs) == 1 else Parallel(convs)
