# Standard report (PDF) plan

Status: Approved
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
Filled in by the building session.
