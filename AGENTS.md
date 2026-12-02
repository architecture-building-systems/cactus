# CACTUS

Comprehensive Assessment and Computational Toolset for Urban Solar. A Python library for designing and simulating building-integrated photovoltaic arrays: irradiance on cells, cell IV curves from a single-diode model, electrical assembly of cells into modules, strings and arrays with mismatch, and yield and carbon analysis. Users are Justin McCarty and students at ETH Zurich (Architecture and Building Systems). Priorities (Justin, 2026-12-01): a design tool first, a research instrument second, a design-space explorer third; so speed and a Rhino-free path matter, and every number must still be defensible. Remote: `architecture-building-systems/cactus`. Distribution name `solar-cactus`, import name `cactus`. Not yet released.

Related repo: `IPV_Workbench` is the PhD-era predecessor. It is frozen and archived. It is a source of ideas and input data, not of code to copy: it has known errors (see the two review documents listed below).

## Where context lives

| What | Where |
|---|---|
| Identity, commands, layout, invariants, Don't list | this file |
| Decisions, with alternatives and consequences | `docs/decisions/NNN-*.md` |
| Feature plans, their status, and how a plan is handed to a session to build | `docs/plans/` (index and hand-off procedure in `docs/plans/README.md`) |
| Conventions for one area of code | `.claude/rules/<area>.md` (none yet; add when a convention exists in the code) |
| How Justin works, environment quirks, state log | claude.ai Project "CACTUS", `claude/dev-context.md` |
| Review of IPV_Workbench and of the `26_shade_happens` study | claude.ai Project "CACTUS", `claude/ipv-workbench-review-2026-11-10.md` and `claude/shade-happens-review-2026-11-10.md` |
| Open items | GitHub issues |

A fact has one home. Other places link to it.

## Commands

Python 3.13, managed with uv.

```
uv sync                 # create the environment and install dependencies
uv run pytest           # tests
uv run ruff check       # lint
uv run ruff format      # format
uv run cactus library   # built-in module types
uv run cactus check LAYOUT.json
uv run cactus run LAYOUT.json --weather FILE.epw --out DIR --unshaded [--every-day 7]
uv run cactus run LAYOUT.json --weather FILE.epw --out DIR --scene S.rad --carbon GRID.csv [--embodied E.json]
uv run --extra report cactus report DIR/results.json --layout LAYOUT.json --out report.pdf [--compare LABEL=OTHER.json ...]
uv run --with pyarrow --with openpyxl python scripts/r3_shade_happens.py --help   # reference case R3
uv run python scripts/build_module_library.py   # rebuild src/cactus/data/module_library.json
```

When working from a shell that is not Justin's Mac (for example a Linux sandbox), do not create `.venv/` inside the repo. Set `UV_PROJECT_ENVIRONMENT` to a path outside it.

## Layout

```
src/cactus/electrical/curve.py   IVCurve (voltage on a current grid); current_grid, series, parallel, bypass, blocking, max_power_point
src/cactus/electrical/cell.py    CellParameters, module-to-cell conversion, cell_current_grid, cell curves (pvlib De Soto + Bishop)
src/cactus/topology/nodes.py     Diode, Cells, Module, Series, Parallel, Converter, ModuleType, Topology, iter_nodes
src/cactus/topology/solve.py     solve (root curve), solve_power (with converters), solve_detail (each module's share at the operating point), module_powers, module_type_mpp, ParallelRangeError
src/cactus/topology/checks.py    warnings: unequal parallel counts, current class, converter window
src/cactus/topology/count.py     count_components (same walk as the solve, invariant 7)
src/cactus/topology/serialise.py topology JSON (cactus-topology v1)
src/cactus/topology/build.py     strings, central_inverter, string_inverters, module_converters
src/cactus/devices.py            module types from datasheets or De Soto values; built-in library (src/cactus/data/)
src/cactus/layout.py             Layout, Site, ModuleSpec; layout file (cactus-layout v1)
src/cactus/weather.py            EPW reader (time-zone aware, mid-hour), solar position
src/cactus/conditions.py         cell irradiance (sensor mapping, angular loss) and temperature; unshaded mode
src/cactus/simulate.py           simulate: every lit hour, in processes
src/cactus/radiance.py           annual direct and diffuse irradiance at cells with Radiance: two-phase DDS, traced or DDS sun (ADR-007)
src/cactus/analysis.py           summary, results file (cactus-results v2, reads v1), run_inputs, embodied carbon (load_embodied, converter and module factors), payback, break-even
src/cactus/carbon.py             grid carbon intensity files (hourly UTC / monthly / annual, gCO2e/kWh) aligned to the weather year
src/cactus/report/               PDF report (ADR-008): __init__ make_report, layout (page grid, type), figures (blocks, tables), unfold (surfaces to 2D)
src/cactus/data/fonts/           Inter Regular and SemiBold, OFL.txt (report typeface)
src/cactus/data/embodied.json    embodied carbon defaults with sources (cactus-embodied v1, ADR-009)
src/cactus/panelizer.py          modules on rectangular surfaces, without Rhino
src/cactus/legacy.py             one-off reader for IPV_Workbench panelizer pickles
src/cactus/cli.py                the cactus command
grasshopper/                     Grasshopper components (standard library only) and cactus_gh.py
scripts/                         library builder, reference case R3
tests/                           pytest (electrical/, topology/, test_pipeline.py, test_report.py)
docs/decisions/, docs/plans/     decision records, plans
```

Pipeline: layout file (Grasshopper or `panelizer`) + EPW -> `conditions_*` (Radiance results, `radiance`, or unshaded) -> `simulate` (per hour: `evaluate_cells` on one grid -> tree walk -> `solve_power`) -> `analysis.results_document` -> results file -> `report.make_report` (PDF, optional extra `report`).

## Invariants

These must hold once the electrical core exists. Each gets a test when the code that it constrains is written; add the test name next to the invariant at that point.

1. Bypass diodes act on the group of cells they span. Voltage is clipped per group inside the series sum, never on the summed voltage of a module or string. Test: `tests/electrical/test_curve.py::test_bypass_per_group`.
2. No silent clamping or extrapolation when curves are combined. If one curve does not cover the current (series) or voltage (parallel) range needed, the code raises an error. Every current grid contains 0 A, and the grid for a set of cells is sized to their largest photocurrent (`cell_current_grid`), so open-circuit voltage and low-light power are not lost between grid points. Tests: `tests/electrical/test_curve.py::test_series_needs_shared_range`, `::test_parallel_needs_shared_range`, `::test_combined_grids_contain_zero`, `tests/electrical/test_cell.py::test_grid_spanning_zero_must_contain_zero`, `::test_low_light_accuracy`, `tests/topology/test_topology.py::test_parallel_range_error`.
3. Identity cases: N identical cells in series under uniform conditions give N times the cell voltage at every current; N identical strings in parallel give N times the string current at every voltage. Tests: `tests/electrical/test_curve.py::test_series_identity`, `::test_parallel_identity`, `::test_parallel_identity_full_curve`.
4. The power of any assembly never exceeds the sum of the maximum powers of its parts. Test: `tests/electrical/test_curve.py::test_power_bound`.
5. Solar position is computed with time-zone-aware timestamps. Tests: `tests/test_pipeline.py::test_weather_is_time_zone_aware`.
6. The cell temperature range of any lookup or interpolation covers the temperatures that the temperature model can produce. Out-of-range input raises an error; it is not clamped silently. (No lookup exists: temperatures go straight to the cell model.) Test: `tests/test_pipeline.py::test_hot_cells_are_not_clamped`.
7. One description of the electrical topology drives both the electrical solve and the count of components used for carbon and cost. Tests: `tests/topology/test_topology.py::test_counts_match_solve`, `tests/test_pipeline.py::test_embodied_carbon_counts`.
8. Datasheet parameters given for a whole module are converted to one cell before a cell curve is computed, and the reverse breakdown voltage applies per cell. A lit cell's curve must reach its breakdown region (IPV_Workbench applied the -15 V breakdown to the whole module, which limited each cell to about -0.2 V and hid most mismatch loss). Test: `tests/electrical/test_cell.py::test_cell_reaches_breakdown`.
9. Each module's share comes from the solved operating point passed down the tree (series children share the current, parallel children the voltage). Within each converter, or the root curve, the modules' DC power equals the input power plus blocking-diode losses; the delivered shares sum to the array power. Tests: `tests/topology/test_operating_point.py::test_module_shares_add_up`, `tests/test_report.py::test_module_detail_and_carbon_fields`. The maximum power point is a point on the piecewise-linear curve (P = I V): `tests/electrical/test_curve.py::test_mpp_is_a_point_on_the_curve_at_a_kink`.

## Contracts

Front ends and CACTUS exchange files (ADR-001, ADR-005). Both sides change together, and a change bumps the version.

| File | Format, version | Defined in | Written by | Read by |
|---|---|---|---|---|
| Layout | `cactus-layout` 1 | `src/cactus/layout.py` (module docstring) | `grasshopper/cactus_gh.py`, `cactus.panelizer` | `cactus check`, `cactus run` |
| Topology (inside the layout) | `cactus-topology` 1 (0 read) | `src/cactus/topology/serialise.py` | same | same |
| Results | `cactus-results` 2 (1 read; ADR-008) | `src/cactus/analysis.py` (module docstring, `results_document`, `read_results`) | `cactus run`, `examples/zurich_street/run.py` | `grasshopper/cactus_gh.py`, `cactus report` |
| Module library | `cactus-module-library` 1 | `src/cactus/devices.py` | `scripts/build_module_library.py` | `cactus.devices` |
| Embodied carbon | `cactus-embodied` 1 | `src/cactus/data/embodied.json`, `analysis.load_embodied` | by hand, with sources | `cactus run --carbon`, `--embodied` overrides |

Cell order inside a module is the depth-first order of its type's `Cells` leaves. Built-in types from `bypass_circuit` have consecutive cells per bypass group; the panelizer numbers cells column by column.

## Releases

Not defined yet.

## Architecture Decision Records

Write a record in `docs/decisions/` only if the decision (a) chooses between real alternatives that someone could revisit, (b) constrains future work, or (c) changes a contract. Everything else goes in the commit message. Use the next free number. When a record replaces an older one, update the older record's status. Format:

```
# ADR-NNN: Short title
**Date:** YYYY-MM-DD
**Status:** Proposed | Accepted | Superseded by ADR-NNN

## Context
## Decision
## Consequences        (end with "Rejected alternatives:" and why)
## Implementation      (optional, dated)
```

## Don't

- Don't copy code from `IPV_Workbench` without checking it against the review documents. Rebuild and test instead.
- Don't try to reproduce `IPV_Workbench` numbers. Justin chose a clean break (2026-11-10); corrected results are expected to differ.
- Don't exchange data with front ends as Python pickles.
- Don't put strings of unequal module count in parallel, or modules of different current class in series, without the library warning about it.
- Don't replace a wrong input with a default and continue. Raise an error.
- Don't build a current grid with `np.linspace` or with a fixed range in amps. Use `cell_current_grid` for cells and `current_grid` elsewhere.
- Don't hardcode personal absolute paths.
- Don't sample every Nth hour; it aliases with the day. Sample whole days (`--every-day`).
- Don't fork worker processes after numpy and pvlib are loaded; `simulate` uses spawn.
- Don't put a carbon factor in code. Embodied factors come from sourced data (`cactus/data/embodied.json` or the caller's `--embodied` file); grid intensity always comes from the caller (ADR-009).
- Don't edit before a plan is agreed. Present a plan with numbered questions and wait.
- Don't commit unless Justin asks.
