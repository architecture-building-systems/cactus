# ADR-008: Results file version 2 and the standard PDF report
**Date:** 2026-12-01
**Status:** Accepted

## Context
Students and practitioners need one standard document per design: annual and monthly energy, the wiring comparison, hourly production, shading loss and a map of the modules. Results version 1 holds annual and monthly totals only, so a report made from it cannot draw a heatmap, a map for central or string wirings, or name its inputs. Plan: `docs/plans/report.md` (approved by Justin 2026-12-01, answers in its section 7).

## Decision
- Results version 2 is additive to version 1: top-level `hours_per_step`, `hours` (hour of the year of each step), `hourly_w` (array power at each step, W, full precision) and `inputs` (weather file name and SHA-256, layout SHA-256, irradiance source `radiance`/`sensors`/`unshaded` with the Radiance run's `radiance.json`, `every_day`); and `modules[name].irradiation_kwh_m2` (annual effective irradiation, mean of the module's cells, after angular loss) for every wiring. `cactus.analysis.read_results` reads versions 1 and 2; `results_document` writes 2. Format documented in the `cactus.analysis` docstring.
- `cactus report` / `cactus.report.make_report` writes one fixed template: page 1 (title band, key figures, energy per run, monthly energy, day x hour heatmap, unfolded surface map coloured by kWh/m2a, footer with assumptions and input hashes) and an appendix of tables flowing over two columns per page. Runs to compare are given with labels; every results file must have the layout's module names, and must be version 2.
- matplotlib is an optional extra (`solar-cactus[report]`). Inter Regular and SemiBold (SIL OFL) ship in `cactus/data/fonts`. Neutral greys only.
- Shaded and unshaded runs are paired by the layout SHA-256 in `inputs` (same layout file, source `unshaded`); "best wiring" compares runs with the main run's irradiance source and weather file.

## Consequences
A full-year results file is about 210 kB (Zurich street example, central wiring, written with `indent=1`); most of it is the hourly series and hour indices, at most about 255 kB for 8760 non-zero values. Results from version 1 must be run again for a report. The report needs nothing but the results files and the layout, so it is quick to make again. Visual quality is judged by eye; tests check content (text, page count, numbers), not pixels. The wheel grows by about 830 kB (two font files).

Rejected alternatives: the report reruns the simulation (slow, duplicates `cactus run`); the report reads the raw irradiance arrays (hundreds of MB, and not every run has them); HTML first (another dependency and a browser to print); LaTeX (not on student machines); reportlab (more code for the same charts); Rhino captures (Justin's direction away from Rhino); rounding `hourly_w` (the hourly sum would no longer reproduce the annual energy exactly).

## Implementation (2026-12-01)
Branch `report` from `example-zurich-street` (18e6dad). `src/cactus/analysis.py` (version 2, `run_inputs`, `read_results`), `src/cactus/simulate.py` (`SimulationResult.module_irradiance`), `src/cactus/report/` (`__init__`, `layout`, `figures`, `unfold`), `src/cactus/cli.py` (`report`), `examples/zurich_street/report.py`. Tests in `tests/test_report.py`. `grasshopper/cactus_gh.py` reads only `summary` and `modules[...].ideal_kwh`, so it reads version 2 unchanged (`test_cli_and_grasshopper` runs it on a version 2 file).

## Amendment (2026-12-02, plan `report-maps.md`, ADR-009)
Version 2 (still unreleased) gains, without a version bump: per module `irradiation_unshaded_kwh_m2` (shaded runs), `actual_kwh` and `ideal_kwh` (module detail, now any wiring), `ideal_unshaded_kwh` (shaded runs with module detail), `embodied_kg`, `avoided_kg_per_year`, `payback_years` (carbon runs); top-level `carbon`. The report gains page 2 (carbon payback and shading-loss maps) and one dark-grey-yellow colour scale per map, pivot at the break-even irradiation (carbon) or the median. Fields documented in the `cactus.analysis` docstring.
