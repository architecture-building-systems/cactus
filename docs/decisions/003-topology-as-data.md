# ADR-003: Topology as one description for the electrical solve and the component count
**Date:** 2026-12-01
**Status:** Accepted (defaults in `docs/plans/topology.md` section 8 and `docs/plans/build-v0.1.md` section 9 confirmed by Justin 2026-12-01)

## Context
In `26_shade_happens` the topology lived in ad-hoc scripts, and the power model and the carbon model assumed different hardware (one MPPT per size class against a converter per string). Invariant 7.

## Decision
- A frozen dataclass tree: `ModuleType` templates (cell parameters and a circuit of `Series`, `Parallel`, `Cells`) and an array tree of `Series`, `Parallel`, `Module`, `Converter`. Diodes are attributes of the node they act on. Each module owns a contiguous block of cells.
- One current grid per tree and time step. Blocking diodes are built from the string's own samples. `ParallelRangeError` when a parallel connection's maximum power point is on the edge of the shared voltage range.
- A `Converter` is a boundary: below it IV curves, above it power, which adds. Constant efficiency, optional voltage window, current and power limits.
- Warnings: unequal module counts in parallel (not across converters), series modules whose rated currents differ by more than 2 %, converter inputs outside the window at 1000 W/m2.
- `count_components` walks the same tree as the solve (tested by patching the solve's functions).
- JSON with a type tag per node, format `cactus-topology`, version 1 (version 0 read).

## Consequences
Wiring options are compared by swapping the root; the carbon count cannot disagree with the solve. Cross ties are not expressible (Justin dropped them, 2026-11-11). Constant efficiencies understate part-load losses.

Rejected alternatives: explicit diode nodes; one leaf per cell in the array tree; a grid per branch or per module; a `converter` field on every node; part-load efficiency curves without data.
