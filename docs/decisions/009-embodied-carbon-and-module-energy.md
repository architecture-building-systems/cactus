# ADR-009: Embodied carbon as sourced data, module energy from the operating point
**Date:** 2026-12-02
**Status:** Accepted

## Context
The report needs carbon payback per module and per system (plan `docs/plans/report-maps.md`). Until now CACTUS had no embodied-carbon defaults (AGENTS.md: "no default for a carbon factor") and no per-module energy inside strings, only each module's ideal power. The Shade Happens converter curve turned out to rest on two errors (per-kWp KBOB values divided by kW again; the fit applied without multiplying by capacity). KBOB v9.0 gives inverters per kWp: 144, 115, 92.5, 74.1 kgCO2e/kWp at 2.5, 5, 10, 20 kW (treeze 2016: 358 kg for one 2.5 kW unit, 15-year life). While building, the maximum power point refinement (a parabola through three samples) was found to overshoot at bypass kinks: up to +175 % in a single solve, +1.5 % of annual energy on the Zurich street geometry under fine partial shade.

## Decision
- Embodied factors live in `src/cactus/data/embodied.json` (`cactus-embodied` 1) with their sources, overridable per key by the caller (`--embodied`). Converters: KBOB per kWp, interpolated in log-log between 2.5 and 20 kW, held at the end values outside (Justin), times capacity (rated STC power below the converter), two units per 25-year system life (one replacement, Justin). Modules: 246.7 kgCO2e/m2 for the library types (ACACIA sum, monocrystalline RER frameless; the ACACIA database itself stays out of CACTUS). Shared converters are split over their modules by rated power.
- Payback: 25 years, output falling linearly 0.54 %/yr (McCarty et al. 2025); every kWh offsets grid electricity at the hour's intensity. Grid intensity always comes from the caller (`--carbon`; hourly UTC, monthly or annual, gCO2e/kWh).
- Module energy: the solved operating point is passed down the tree (`solve_detail`); a module's delivered share is its DC power's share of its converter's input, times the converter ratios above. Invariant 9.
- `max_power_point` takes the exact maximum over the piecewise-linear curve, so P = I V at a point on the curve.

## Consequences
Students get a carbon payback without collecting factors; every factor is cited in the report footer. Optimisers below 2.5 kW are probably overestimated (0.44 kW: 63 kg against SolarEdge's EPD 12.8 kg); the footer and the run warnings say so. Module detail costs a down-walk per step (cheap) plus, for shaded runs, an unshaded ideal pass. The MPP fix lowers results where bypass kinks sit next to the maximum (string and module-level wirings under partial shade); the current at the maximum is now resolved to one grid step (tests changed accordingly). Existing results (R3, Zurich street) shift and are re-run.

Rejected alternatives: no defaults (unusable for students); defaults in code (unsourced); the paper's exponential fit and the sheet's "CACTUS Values" (errors, no source); pro-rata module energy (hides where mismatch acts); geometric degradation (the paper's model is linear); keeping the parabola refinement (overshoots at kinks; a guarded hybrid would still not give P = I V).

## Implementation (2026-12-02)
Branch `report-maps`: `carbon.py`, `data/embodied.json`, `analysis.py` (load_embodied, converter_embodied_kg, module_embodied_kg, lifetime_sum, carbon_payback_years with the new signature, breakeven_irradiation, carbon fields), `topology/solve.py` (solve_detail, _Walker), `electrical/curve.py` (max_power_point), `simulate.py` (module_detail, ideal_only), `cli.py` (--carbon, --embodied), report page 2.
