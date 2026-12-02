# Standard report (PDF) plan

Status: Done (ADR-008, merged to main 2026-12-02)
Date: 2026-12-01. Code checked at cactus `example-zurich-street` (from `build-v0.1` 6ba5e30, plus the ADR-007 Radiance change).
Branch for the work: `report`, created from `example-zurich-street` (it needs ADR-007 and the example)
Depends on: `build-v0.1.md` (Built), ADR-007.

## 1. What the code says

1. `analysis.results_document` (format `cactus-results` 1) holds the annual summary (energy, specific yield, monthly kWh), component counts, energy per converter, and energy per module only for module-level runs (`ideal_kwh`). It holds no hourly series and no irradiance.
2. So a report made from a results file alone cannot draw a facade map for a central or string wiring, nor an hourly heatmap, nor a shading loss (that needs the unshaded run).
3. The layout file has every cell's point and normal and each module's surface (`layout.surfaces`), which is enough to unfold surfaces into 2D without Rhino.
4. No plotting dependency exists. The library's core dependencies are numpy, pandas, pvlib and scipy.
5. Justin (2026-12-01): one page plus an appendix; the map is drawn by CACTUS in 2D; the long-term aim is to need neither Rhino nor Grasshopper.

## 2. Critique

1. **The layout code grows without limit.** A report that tries to fit every case turns into a layout engine. Fix one template with fixed blocks; anything else belongs in a notebook. The appendix takes overflow (long tables) on further pages.
2. **Contract change.** The report needs hourly array power and per-module irradiation in the results file. That is a new results version (2) and an ADR. Front ends that read version 1 must keep working, so version 1 is still read.
3. **Comparing runs.** The most useful figure (wiring comparison, shaded against unshaded) needs several results files. The report takes one main result and a list of labelled others. They must share the same layout geometry, which the report checks (same module names) and refuses otherwise.
4. **Fonts.** The Swiss style depends on the typeface. Shipping a font file adds about 300 kB and a licence file (Inter is SIL OFL). Without it, matplotlib falls back to DejaVu Sans, which looks wrong but works.
5. **Testing visuals.** Image comparison tests are brittle across platforms. Test the content (text in the PDF, page count, numbers equal to the results file) and let Justin judge the look once.
6. Cut: interactive output, HTML reports, logos, user templates. Defer: carbon page (needs factors from the caller; shown only when given), multi-language.

## 3. Design

**Command.** `cactus report RESULTS.json --layout LAYOUT.json [--compare LABEL=RESULTS.json ...] [--title TEXT] --out report.pdf`. Also `cactus.report.make_report(...)` for scripts.

**Dependency.** matplotlib as an optional extra: `solar-cactus[report]`. `cactus report` without it raises with the install line.

**Results version 2 (additive).** Add to `results_document`:
- `hourly_w`: array power per simulated hour (W), with `hours` (hour-of-year indices) and `hours_per_step`.
- `modules[name].irradiation_kwh_m2`: annual effective irradiation per module (mean of its cells), for every wiring.
- `modules[name].ideal_kwh` stays as it is (module-level runs only).
- `inputs`: weather file name and its SHA-256, layout SHA-256, irradiance source (`radiance` with `radiance.json` contents, `sensors`, or `unshaded`), sampling (`every_day`).
The reader accepts versions 1 and 2; the report needs 2.

**Page 1 (A4 portrait, 12-column grid, 15 mm margins, one typeface in two weights, flush left).**
1. Title band: project title, site (lat, lon), weather file, date, CACTUS version.
2. Key figures, one row, kept basic (Justin, question 3): annual energy (kWh), specific yield (kWh/kWp), installed power (kWp), peak hourly power (kW), shading loss (if an unshaded run is given), gain of the best wiring over the first.
3. Wiring comparison: horizontal bars, energy per run, labels and percentages on the bars.
4. Monthly energy: bars for the main run, a line for each compared run.
4a. Hourly production: day x hour heatmap of array power for the main run (moved from the appendix to page 1, Justin, question 3).
5. Surface map: each surface unfolded into its own plane (cells projected onto the plane's horizontal and up-slope axes), modules drawn as rectangles coloured by annual effective irradiation in kWh/m2a (Justin, question 4). One shared colour scale with a labelled bar.
6. Footer: assumptions (Radiance method and settings, angular loss, temperature model, inverter and optimiser efficiencies from the topology), warnings from the run, input hashes.

**Appendix (pages 2+).** Per-converter energy table (string, optimiser or MPPT), per-module table (name, surface, irradiation, energy when module-level), shaded against unshaded monthly per compared run, component counts, carbon block if factors are passed.

**Style.** Neutral (Justin, question 2): black, one mid grey and one light grey; the main run in black, compared runs in greys; the map in a single-hue grey-to-black sequential scale (light = low), no chart borders, thin rules between blocks, numbers right-aligned with thin-space thousands separators. All sizes on a 4 mm baseline grid.

Rejected: HTML first (another dependency and a browser to print); LaTeX (not installed on student machines); reportlab (more code for the same charts); Rhino captures (Justin's direction away from Rhino).

## 4. Brief for the building session

### 4.1 Files to create or change
- `src/cactus/analysis.py`: results version 2 fields; reader for 1 and 2.
- `src/cactus/simulate.py` / `conditions.py` only if needed to carry per-module irradiation into the result.
- `src/cactus/report/__init__.py`, `layout.py` (grid and blocks), `figures.py` (each block as a function on an Axes), `unfold.py` (2D surface unfolding).
- `src/cactus/data/fonts/` with Inter Regular and SemiBold and `OFL.txt` (Justin, question 1).
- `src/cactus/cli.py`: `report` subcommand.
- `pyproject.toml`: `[project.optional-dependencies] report = ["matplotlib"]`; `pypdf` in the dev group.
- `examples/zurich_street/`: write `report.pdf` from its runs.
- `docs/decisions/008-results-v2-and-report.md`.

### 4.2 Functions
- `unfold(layout) -> dict[surface, list[(module_name, polygon_2d)]]`: axes from the surface's mean normal; horizontal axis = normal x up (east-west for a facade), vertical = up-slope; metres. Raises if a surface's normals differ by more than 5 degrees (not planar).
- `make_report(main: Path, layout: Path, out: Path, compare: dict[str, Path] = {}, title: str | None = None) -> Path`: raises `ValueError` if a compared file has different module names, or a results file is version 1.
- Block functions: `key_figures(ax, docs)`, `wiring_bars(ax, docs)`, `monthly(ax, docs)`, `surface_map(ax, layout, doc)`, `footer(ax, doc)`, appendix functions.

### 4.3 Tests to write first
- `test_results_v2_fields`: a short simulated run has `hourly_w` summing to `energy_kwh` x 1000 / hours_per_step (rel 1e-9) and irradiation for every module.
- `test_results_v1_still_read`.
- `test_unfold_facade_and_roof`: the Zurich street geometry unfolds F1 to a 24 x 1 strip (width 21.46 m, height 0.665 m, within 1 mm) and the roof to 12 x 4.
- `test_report_pdf`: report from the example's runs: page count 2 or more; page 1 text contains the main run's annual kWh as printed, every compare label, the weather file name and CACTUS version.
- `test_hourly_heatmap_sums`: the heatmap's values summed times hours_per_step equal annual energy (rel 1e-9).
- `test_report_refuses_mismatched_layouts`.

### 4.4 Out of scope
Carbon factors and defaults, HTML, user templates, Rhino or Grasshopper output, translations.

### 4.5 Finished means
`cactus report` makes the Zurich street report; Justin has looked at it once and accepted the look; tests and ruff pass; ADR-008 written; results version 2 documented in `analysis.py` and in AGENTS.md's contract table.

## 5. Cross-repo asks
None. `grasshopper/cactus_gh.py` reads results; it must accept version 2 (it reads only the summary, so likely no change; check).

## 6. ADR outline
ADR-008: results file version 2 (hourly series, per-module irradiation, input hashes) and the standard report. Context: report needs; decision: additive version 2, read 1 and 2; consequences: results files grow by about 70 kB per year of hourly values; rejected: report reruns the simulation; report reads the raw arrays.

## 7. Questions for Justin

1. Font: ship Inter (OFL, about 300 kB) in the package, or use a system font if present and fall back to DejaVu Sans?
2. Accent colour: one ETH-like colour, or neutral (black and one grey)?
3. Does the key-figures row need anything else for students (for example self-consumption, which needs a load profile and is not in CACTUS)?
4. Units for irradiation on the map: kWh/m2 per year (proposed) or as a share of the best module?
5. Should the example commit its `report.pdf`, or only the script that makes it (proposed: only the script; PDFs are build output)?

Answers (Justin, 2026-12-01):
1. Ship Inter.
2. Neutral colours.
3. Keep it basic: overall productivity, hourly production, shading. (Peak power and the hourly heatmap added to page 1.)
4. kWh/m2a.
5. Commit only the script; the PDF is build output.


## 8. Build report
Built 2026-12-01/02 on branch `report` (from `example-zurich-street` 18e6dad). Work done in the cloud container (device shell disk full) and on the Mac through Rhino's Python; files copied back and checked byte for byte.

### Done
- Results version 2 (`analysis.py`): `hours_per_step`, `hours`, `hourly_w`, `inputs`, `modules[*].irradiation_kwh_m2`; `run_inputs` (hashes, source, sampling), `read_results` (versions 1 and 2, raises otherwise), format in the module docstring. `SimulationResult.module_irradiance` added in `simulate.py` (mean cell irradiance per module, every step). `conditions.py` unchanged.
- `cactus.report`: `make_report`, `layout.py` (A4, 12 columns, 4 mm baseline, Inter, greys), `figures.py` (key figures, energy per run, monthly, hourly heatmap, surface map, footer, appendix tables), `unfold.py`. Appendix tables flow through two columns per page.
- `cactus report` subcommand (`--compare LABEL=RESULTS ...`, `--title`); `cactus run` now writes `inputs`.
- Inter 4.1 Regular and SemiBold TTF plus `OFL.txt` in `src/cactus/data/fonts/` (from the rsms/inter v4.1 release zip, unmodified).
- `pyproject.toml`: extra `report = ["matplotlib"]`; dev group gets `pypdf` and `matplotlib`.
- Example: `run.py` records `inputs`; new `report.py` (main run central shaded, the other five compared); README updated. PDF not committed.
- ADR-008 (status Proposed, for review). AGENTS.md: commands, layout, pipeline, results contract row.
- Tests `tests/test_report.py`: `test_results_v2_fields`, `test_results_v1_still_read`, `test_unfold_facade_and_roof`, `test_unfold_refuses_non_planar`, `test_hourly_heatmap_sums`, `test_report_pdf`, `test_report_cli`, `test_report_refuses_mismatched_layouts`. The tests were written before the code, but their first run was after the code existed, so I did not see them fail first.

### Checks
Cloud container (Python 3.13, uv):
```
uv sync: Checked 28 packages
uv run pytest: 98 passed, 1 skipped, 10 warnings in 45.22s
uv run ruff check: All checks passed!
uv run ruff format --check: 67 files already formatted
```
Mac (repo `.venv`, run through Rhino's Python):
```
98 passed, 1 skipped, 10 warnings in 17.39s
All checks passed!
67 files already formatted
```
The skip on both is `tests/test_pipeline.py:442` (Radiance not installed): not on the container, and on the Mac the subprocess PATH lacked `/usr/local/radiance/bin`. Not rerun with Radiance on PATH.

Real run: `run.py .local/zurich_street --weather ~/Nextcloud/Projects/26_shade_happens/zrh.epw` (its DNI and DHI match the stored `radiance/sky.wea` exactly; the other `zrh.epw` copies on the Mac differ), reusing the stored Radiance results, then `report.py`. Energies reproduce `results.md` to the kWh: central 10031, string 10339, optimisers 11038, unshaded 16263 / 16286 / 16041 kWh. Report: 3 pages, 77 kB, at `.local/zurich_street/report.pdf`. Results files are about 210 kB each.

Not done: **Justin has not yet looked at the report** (part of "finished means").

### Choices the plan did not fix (please confirm)
1. **Unfold axis.** The plan says horizontal = normal x up. That mirrors the drawing seen from outside, and contradicts `panelizer.Surface` (up x normal, "left to right seen from outside"). I followed the code: up x normal. On a horizontal surface the horizontal axis is east and vertical north.
2. Module outline: the rectangle around the cell centres widened by half the cell pitch; a module with a single row or column of cells borrows the pitch of the other axis. Modules are assumed aligned with the surface axes.
3. Planarity: each cell normal against the surface's mean normal (5 degrees), not pairwise. Modules with no surface name are grouped as "(no surface)".
4. Surfaces stacked vertically on the map, highest first; one colour scale over all modules.
5. Main run label: the results file's folder name when the file is `results.json`, otherwise its stem; default title is that label. No `--label` option for the main run.
6. Shaded/unshaded pairing by layout SHA-256 in `inputs`; "best wiring" compares runs with the main run's irradiance source and weather hash.
7. Footer gets the layout as a third argument (`footer(ax, doc, layout)`) to show angular loss, NOCT and converter efficiencies.
8. `results_document` raises if the result has no module irradiance; `inputs=None` writes `null` and the report prints "not recorded".
9. `hourly_w` at full precision: rounding breaks the rel 1e-9 sum test.
10. Carbon block left out: `make_report` has no carbon argument and section 4.4 puts carbon factors out of scope.

### Notes (not changed)
- Font size is about 830 kB, not the 300 kB in the critique; subsetting would cut it but modifies the font files.
- With six runs the monthly legend is crowded (five lines in two greys and four dash styles). The look is for Justin to judge.
- On the example the roof saturates the map's colour scale and the facade spread shows only in light greys; a per-surface scale would show more but breaks the one shared scale in the plan.
- `grasshopper/cactus_gh.py` reads version 2 unchanged (checks `format` only); `test_cli_and_grasshopper` covers it.
- Sampled runs leave white days in the heatmap by design.

### Questions back to planning
1. Confirm item 1 (unfold axis follows the panelizer, against the plan text).
2. Should the main run get its own label (`--label`) instead of the folder name?

Answers (Justin, 2026-12-02):
1. Unfold axis: follow the panelizer (up x normal). Accepted.
2. Main run label: the folder name is fine; no `--label`.
3. Look accepted. The roof will always dominate a shared scale: give separate legends (scope of the follow-up plan).
4. New request: carbon payback per module, roof separate from facades, as a second unfolded map; and a third unfolded map of each module's contribution to system loss. Follow-up plan, not yet written.
