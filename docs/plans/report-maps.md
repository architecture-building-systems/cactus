# Report maps: carbon payback, shading loss, one colour scale — plan
Status: Done (ADR-009, merged to main 2026-12-02)
Date: 2026-12-02. Code checked at cactus `report` ebb3dee (results version 2, report built, awaiting review).
Branch for the work: `report-maps`, created from `report` once `report.md` is reviewed.
Depends on: `report.md` (Built), ADR-008.
Sources read: `26_shade_happens` (paper McCarty et al. 2025, `optimiser_gwp.xlsx`, `notebooks/analysis.py`, `funcs.py`); KBOB Ökobilanzdaten im Baubereich v9.0 (sheet "Gebäudetechnik Technique", IDs 34.032-34.035); Tschümperlin, Stolz, Frischknecht (2016) *Life cycle assessment of low power solar inverters (2.5 to 20 kW)*, treeze for SFOE / IEA PVPS; `parametric-bipv-app` (ACACIA); `CH2023_grid_emissions.csv` (Electricity Maps).

## 1. What the code and sources say

1. Results v2 hold per-module irradiation for every wiring and `ideal_kwh` (module at its own MPP) only for module-level runs. Nothing records what a module actually delivers inside a string.
2. `solve_power` finds each converter's MPP on the combined curve; it never passes the operating point back down to the modules. `module_powers` gives each module's own MPP (the ideal) at about the cost of the solve again.
3. `analysis.CarbonFactors` / `embodied_carbon_kg` / `carbon_payback_years` exist: factors from the caller; payback with geometric degradation, 40-year default lifetime, 0.5 %/yr. AGENTS.md: "Don't add a default for a carbon factor or a grid intensity".
4. The module library (`cactus-module-library` 1) has no embodied carbon. Module area is in the layout's `module_specs`.
5. **KBOB v9.0 inverters** (IDs 34.032-34.035, "Herstellung inkl. Entsorgung", reference "Max. Leistung, kWp", THG total): 144, 115, 92.5, 74.1 kgCO2e **per kWp** for 2.5, 5, 10, 20 kW inverters. Per unit: 360, 575, 925, 1482 kg.
6. **treeze / IEA PVPS 2016**: functional unit one inverter, **lifetime 15 years**; new 2.5 kW inverter 358 kgCO2e (matches KBOB 144 x 2.5 = 360). Sizes were extrapolated from one average inventory with mass M = 6.03 P^0.68, so impacts per unit scale as P^0.68: 360 (P/2.5)^0.68 reproduces KBOB within 0.3 %. Below 2.5 kW and above 20 kW the study gives nothing (the 500 W and 500 kW datasets were not updated). The printed board assembly drives 59 % of climate impact.
7. **Shade Happens converter carbon has two errors that partly cancel.** (a) `optimiser_gwp.xlsx` divides the per-kWp KBOB values by kW again (57.6 = 144/2.5) and the paper fits `66.352 e^(-0.155 x)` "kgCO2e/kWp" to those; (b) `analysis.compute_embodied_carbon_optimizers` applies that function to each group's capacity without multiplying by capacity. Net effect, corrected with section 3.2: a 0.275 kW module optimiser 39.6 kg (code: 63.6); a 3 kW string converter 407 kg (code: 41.7). MLC converter carbon was overstated about 1.6x; string schemes' about 10x understated. Modules (~50 t) still dominate, so the ranking in Figure 8 likely holds; the CPT values of the string schemes rise.
8. The sheet's "CACTUS Values" block (28 / 48 / 96.8 kgCO2e/kW) has no source and is not used.
9. **ACACIA** layer scores are per m² of module with quantities already applied (frame 2.63 kg Al x 7.4 = 19.4 kgCO2e/m²); a module total is the sum of chosen layers. Monocrystalline, RER, frameless: glass 10.65 + tempering 1.56 + EVA 2.81 + PET 3.16 + cell 224.99 + junction box 1.59 + wires 0.07 + assembly electricity 1.89 = **246.7 kgCO2e/m²** (the Workbench's 245.82 is very likely this sum). ACACIA derives from ecoinvent; the database stays out of CACTUS (Justin, 2026-12-02).
10. The attached carbon file is the "Carbon Intensity gCO2eq/kWh (LCA)" column of the Electricity Maps CH 2023 export: 8760 hourly values, UTC, mean 84.9 g/kWh, range 21.7-345.5. The weather file is local standard time (UTC+1 in Zurich).

## 2. Critique

1. **Converter carbon outside 2.5-20 kW is an assumption.** Justin (2026-12-02): physical makeup does not change below 2.5 kW or above 20 kW, so the per-kWp intensity is held at the end values (144 below, 74.1 above). For a 0.44 kW optimiser that gives 63 kg against SolarEdge's EPD of 12.8 kg (A1-A5) for the S440: conservative by up to 5x for optimisers. Stated in the report footer and the run's warnings whenever a converter lies outside 2.5-20 kW.
2. **Converter lifetime (15 years) is shorter than the system lifetime (25 years).** The paper ignored replacement. Question 1.
3. **Per-module actual power touches the electrical core.** Guarded by invariant 9 (module powers sum to converter input power).
4. **Shading loss compares two irradiance models** (Radiance with reflections against the isotropic unshaded model). Reflections can make the loss negative; the map is signed and the footer says what is compared.
5. **Break-even irradiation will sit above most of the Zurich facade** at CH 2023 intensity (85 g/kWh). That is the finding.
6. **A real grid year with a typical weather year.** Stated in the footer.
7. Cut: ACACIA database, other impact categories, grid projections, cost. Defer: ACACIA as a separate optional package (own plan); per-kind converter data (optimisers from EPDs).

## 3. Design

### 3.1 Carbon intensity (`src/cactus/carbon.py`)
`read_intensity(path, weather) -> (np.ndarray (8760,), dict)`; kgCO2e/kWh indexed by the weather's hour of year (local standard time); the dict holds `file`, `sha256`, `resolution` (`hourly`/`monthly`/`annual`), `mean_kg_per_kwh`, `offset_hours`.
- Values are grams per kWh in every file (Justin); divided by 1000.
- **Hourly**: a timestamp column whose header contains "UTC" (`dd.mm.yyyy HH:MM` or ISO 8601). Value column: the only numeric column, or, if several (Electricity Maps export), the one whose header contains "(LCA)"; otherwise `ValueError`. 8784 rows: drop the 24 rows of 29 February. Then exactly 8760 consecutive hours, else `ValueError`. Alignment: `aligned = np.roll(values, offset_hours)` where `offset_hours` is the weather's UTC offset (+1 for Zurich): local hour 0 of 1 January takes the file's last row (UTC 31 Dec 23:00).
- **Monthly**: 12 rows (month 1-12, value): every hour of a month gets its value.
- **Annual**: one row, one value.
- A file whose header lacks "UTC" but has 8760 rows raises `ValueError` ("hourly carbon files need UTC timestamps").

### 3.2 Embodied carbon data (`src/cactus/data/embodied.json`, format `cactus-embodied` 1)
```
{"format": "cactus-embodied", "version": 1,
 "converter": {"per_kwp": {"2.5": 144, "5": 115, "10": 92.5, "20": 74.1},
               "unit": "kgCO2e/kWp", "lifetime_years": 15, "units_per_system_lifetime": 2,
               "outside_range": "hold end values",
               "source": "KBOB Ökobilanzdaten im Baubereich v9.0, IDs 34.032-34.035 (Herstellung inkl. Entsorgung); Tschümperlin et al. 2016, treeze for SFOE"},
 "modules": {"d001-halfcut-144": {"kgco2e_per_m2": 246.7, "source": "ACACIA (Galimshina et al. 2024): monocrystalline, RER, glass + tempering, EVA, PET, no frame"},
             "teraslate-110": {"kgco2e_per_m2": 246.7, "source": "as d001"},
             "<third library type>": {"kgco2e_per_m2": 246.7, "source": "as d001"}},
 "lifetime_years": 25, "degradation_per_year": 0.0054,
 "source_lifetime": "McCarty et al. 2025 (Shade Happens)"}
```
`converter_embodied_kg(capacity_kwp)`: per-kWp intensity interpolated linearly in log(capacity)-log(intensity) between the four points, held constant outside, times capacity, times `units_per_system_lifetime` (2: one replacement in 25 years, Justin 2026-12-02). Capacity = rated STC power of the modules below the converter (same walk as `count_components`).

Allocation to modules: a converter's carbon is split over the modules below it by rated power. Module carbon = `kgco2e_per_m2` x module area. Overrides: `cactus run --embodied FILE` with any subset of the same keys (module types, converter table, lifetime, degradation). A module type without a value anywhere raises `ValueError`.

AGENTS.md "Don't" changes to: "Don't put a carbon factor in code. Embodied factors come from sourced data (`cactus/data/embodied.json` or the caller's file); grid intensity always comes from the caller." (ADR-009.)

### 3.3 Payback with linear degradation
`carbon_payback_years(avoided_kg_per_year, embodied_kg, degradation_per_year=None, lifetime_years=None)`: output in year y (0-based) = avoided x (1 - d y); defaults from `embodied.json`; `inf` if not repaid within the lifetime. Replaces the geometric form (callers updated). `lifetime_sum(d, L) = sum_{y<L} (1 - d y)` (23.38 for 25 years at 0.54 %).

### 3.4 Module operating point (`topology/solve.py`)
After each converter's MPP is found, walk down its subtree: series children share the current, each child's voltage read from its curve at that current; parallel children share the voltage, each child's current read from its curve at that voltage. Use the interpolation the combine functions use; out of range raises (invariant 2). A module's DC power = I x V at its terminals. Delivered power = DC power x product of the efficiencies of the converters above it.
`simulate(..., module_detail=False)`: with `True`, `SimulationResult.module_actual_w` (n_times, n_modules, delivered W) and `modules` (ideal, as `module_level` today). `module_level` stays as an alias.
**Invariant 9**: per step, module DC powers under each converter sum to that converter's input power (rel 1e-6), and delivered module powers sum to `result.power` (rel 1e-6).

### 3.5 Run options
`cactus run ... [--module-detail] [--carbon INTENSITY.csv] [--embodied FILE]`. `--carbon` implies `--module-detail`. Every non-unshaded run also stores unshaded irradiation per module (`conditions_unshaded`, no solve). A shaded run with module detail also computes the unshaded ideal per module (`conditions_unshaded` + `module_powers`). `examples/zurich_street/run.py` gets `--carbon` and `--embodied` passed through.

### 3.6 Results v2 additions (v2 unreleased: extended, ADR-008 amended)
Per module: `irradiation_unshaded_kwh_m2` (non-unshaded runs); with module detail `actual_kwh` (delivered), `ideal_kwh`, `ideal_unshaded_kwh` (shaded runs); with carbon `embodied_kg` (module + allocated converters), `avoided_kg_per_year`, `payback_years` (null = beyond lifetime).
Top level `carbon` (carbon runs): `intensity` (3.1 dict), `factors` (resolved `embodied.json` content with sources), `lifetime_years`, `degradation_per_year`, `system` {`embodied_modules_kg`, `embodied_converters_kg`, `avoided_kg_per_year`, `payback_years`}, `surfaces` {name: same keys}, `breakeven_irradiation_kwh_m2`, `outside_range_converters` (count).
Avoided per year = sum over steps of delivered energy x intensity at that hour x `hours_per_step`.

### 3.7 Colour scale (one legend per map) — `report/figures.py`
`PivotNorm(vmin, pivot, vmax)`: maps [vmin, pivot] to [0, 0.5] and [pivot, vmax] to [0.5, 1], linear in each half; a pivot outside [vmin, vmax] is clipped to the nearest end for the mapping. Colormap: 0 -> #1f1f1f, 0.5 -> #bdbdbd, 1 -> #f2c200. The colour bar marks the pivot with a tick and label.
- Irradiation map (page 1): pivot = `breakeven_irradiation_kwh_m2` when the main run has carbon, else the median module value; label "break-even" or "median".
- Carbon map (page 2): payback years; reversed (short = yellow); pivot = lifetime; modules with null payback drawn at the dark end; bar end labelled "never".
- Loss map (page 2): irradiation shading loss = 1 - irradiation / irradiation_unshaded, %, signed, pivot = median.
Break-even irradiation = (embodied modules + converters) / (sum of module areas x k x I_w x `lifetime_sum`), with k = delivered kWh / sum(module area x irradiation) (kWh per kWh of irradiation) and I_w = avoided per year / delivered kWh.

### 3.8 Report page 2 "Carbon and shading" (`report/__init__.py`)
Page 2 sits between page 1 and the appendix. Carbon runs: carbon map, table (embodied modules / converters, avoided per year, payback: system and each surface), loss map, footer (intensity file name, SHA-256 first 12, mean g/kWh, resolution, offset, "grid year with a typical weather year", factor sources, converter range note with count outside 2.5-20 kW, lifetime, degradation). Non-carbon shaded runs: loss map and its footer. Unshaded main run: no page 2. Appendix adds, with module detail, a table of electrical shading loss per module (ideal unshaded, ideal shaded, kWh and %).

Rejected: separate roof/facade legends; classifying by tilt; carbon at report time; pro-rata module energy; ACACIA in the package; the paper's exponential fit; the sheet's "CACTUS Values".

## 4. Phased plan

| Phase | Work | Files | Tests (section 8.3) |
|---|---|---|---|
| A | Intensity reader | `carbon.py` | T1-T6 |
| B | Embodied data, converter factor, allocation, payback; ADR-009, AGENTS.md | `data/embodied.json`, `analysis.py` | T7-T11 |
| C | Operating point walk, module detail | `topology/solve.py`, `simulate.py` | T12-T14 |
| D | Run options, results fields | `cli.py`, `analysis.py`, `examples/zurich_street/run.py` | T15-T16 |
| E | Colour scale, page 2 | `report/figures.py`, `report/__init__.py` | T17-T19 |
| F | Zurich example with CH 2023 on the Mac, timings | — | real run, numbers in build report |

## 5. Cross-repo asks
- parametric-bipv-app (later, own plan): use CACTUS once ACACIA is packaged separately. Nice-to-have.
- 26_shade_happens: finding 7 affects the published Figure 4, Figure 7 and the CPT values. Justin's call; nothing for CACTUS.

## 6. ADR outline
- ADR-009: embodied carbon as sourced data (KBOB per kWp, held outside 2.5-20 kW; ACACIA module sum); grid intensity from the caller; per-module energy from the operating point; linear degradation, 25 years. Rejected: no defaults; defaults in code; pro-rata energy; the paper's fit; geometric degradation.
- ADR-008 amendment: results v2 module detail and carbon fields.

## 7. Questions for Justin
1. Converter replacement: KBOB/treeze inverters last 15 years, the system 25. Count converters (a) once (as the paper), (b) twice (one replacement), or (c) pro rata, 25/15 = 1.67x? Proposed: (b), since a replacement is a whole unit.
   Justin (2026-12-02): count twice (b).

Answers (Justin, 2026-12-02): per-module energy from the actual operating point; loss map = irradiation shading loss always, electrical with module detail; one legend dark-grey-yellow (#f2c200), pivot at the median without carbon; carbon file hourly/monthly/annual, grams, no leap years (drop 29 Feb); carbon at run time, module detail optional; GWP only; ACACIA kept separate; library modules European monocrystalline, frameless (framed is rare; D001 the default); KBOB values per kWp (confirmed in KBOB v9.0 and treeze 2016); converter intensity held constant below 2.5 kW and above 20 kW; lifetime 25 years and 0.54 %/yr linear (paper).

## 8. Brief for the building session
All questions answered; converters counted twice (one replacement in 25 years).

### 8.1 Files
- create `src/cactus/carbon.py`, `src/cactus/data/embodied.json`, `docs/decisions/009-embodied-carbon-and-module-energy.md`, `tests/test_carbon.py`, `tests/topology/test_operating_point.py`
- change `src/cactus/analysis.py`, `src/cactus/topology/solve.py`, `src/cactus/simulate.py`, `src/cactus/cli.py`, `src/cactus/report/figures.py`, `src/cactus/report/__init__.py`, `examples/zurich_street/run.py`, `examples/zurich_street/report.py` (pass `--carbon`), `docs/decisions/008-results-v2-and-report.md` (amendment), `AGENTS.md` (Layout, Don't, invariant 9, contract row: embodied data file), `tests/test_report.py`

### 8.2 Functions (inputs -> outputs)
- `carbon.read_intensity(path, weather) -> (np.ndarray[8760] kg/kWh, dict)` (3.1)
- `analysis.load_embodied(override: Path | None = None) -> dict` merged defaults + override (3.2)
- `analysis.converter_embodied_kg(capacity_kwp, table, replacements=None) -> float`: per-unit value times `replacements` (default `table["units_per_system_lifetime"]` = 2) (3.2, q1)
- `analysis.module_embodied_kg(layout, factors) -> dict[name, float]` modules + allocated converters; also returns converter total and count outside range
- `analysis.lifetime_sum(d, L) -> float`; `analysis.carbon_payback_years(avoided_kg_per_year, embodied_kg, d, L) -> float` (3.3)
- `analysis.breakeven_irradiation(doc_fields...) -> float` (3.7)
- `topology.solve.module_operating_powers(topology, ...) -> np.ndarray` per module DC W at the solved point (3.4)
- `simulate(..., module_detail=False)`; `SimulationResult.module_actual_w`
- `analysis.results_document(..., carbon=None)` adds 3.6 fields; `carbon` = (intensity array, intensity dict, factors)
- `report.figures.PivotNorm`, `pivot_colours()`, `carbon_map(ax, layout, doc, cax)`, `loss_map(ax, layout, doc, cax)`, `carbon_table(ax, doc)`

### 8.3 Tests first (expected values)
- T1 hourly synthetic file, header `Datetime (UTC),gCO2e-kWh`, value_i = i + 1 (i = 0..8759), weather UTC+1: `aligned[0] == 8760/1000`, `aligned[1] == 1/1000`, mean == 4380.5/1000 (rel 1e-12).
- T2 8784-row file (2024, value = row index + 1): result has 8760 values; 29 February rows are dropped before the roll, so local 1 March 00:30 (hour index 1416) takes the file's UTC 28 Feb 23:00 row (value 1416, i.e. 1.416 kg/kWh).
- T3 Electricity Maps export columns (copy the header of `CH2023_grid_emissions.csv`, synthetic values): the "(LCA)" column is used.
- T4 monthly: 12 values 10..120 g: every February hour == 0.020.
- T5 annual: one value 85 -> all 0.085.
- T6 errors: 8759 rows; no "UTC" in an hourly header; two numeric columns without "(LCA)".
- T7 `converter_embodied_kg(..., replacements=1)` per unit: 2.5 -> 360.0; 5 -> 575.0; 10 -> 925.0; 20 -> 1482.0; 0.275 -> 39.6; 0.44 -> 63.36; 7.0710678 -> 729.298 (rel 1e-5); 15.86 -> 1265.762 (rel 1e-5); 40 -> 2964.0. With the default (2 units per system lifetime) each value doubles.
- T8 allocation: central converter over 4 modules of 110 Wp (0.44 kWp): each module gets 63.36 x replacements / 4; modules + converters sum equals the total (rel 1e-12).
- T9 `lifetime_sum(0.0054, 25) == 23.38`; payback(avoided 100, embodied 1000) == 10.256871 (rel 1e-6); payback(100, 2337) < 25; payback(100, 2339) == inf.
- T10 break-even consistency: payback(k x A x H* x I_w, embodied) == 25 within 1e-6 years.
- T11 missing module value raises; `--embodied` override replaces one module's value only.
- T12 invariant 9 on every topology in `tests/topology/topology_cases.py` under two random irradiance patterns (seeded).
- T13 identity: uniform conditions, a series string: every module's DC power == its ideal (rel 1e-3, grid interpolation).
- T14 bypass case: one module in a 4-module string at 20 % irradiance: the three bright modules' DC power < their ideal, and the dim module's DC power <= its ideal.
- T15 results fields present per 3.6 for the street fixture (`tests/test_report.py`), with carbon from a synthetic annual file of 85 g: system `avoided_kg_per_year == 0.085 x energy_kwh` (rel 1e-9); module `actual_kwh` sum == `energy_kwh` (rel 1e-6).
- T16 irradiation_unshaded present for shaded runs, absent for unshaded runs.
- T17 `PivotNorm(0, 10, 100)`: 0 -> 0, 10 -> 0.5, 55 -> 0.75, 100 -> 1; pivot 200 -> values map into [0, 0.5].
- T18 report with carbon: page 2 text contains "Carbon payback", "Shading loss", the intensity file name, "break-even"; page count = 1 + 1 + appendix.
- T19 report without carbon, shaded main: page 2 has "Shading loss" and not "Carbon payback"; unshaded main: no page 2 (page 2 text starts with the appendix title).

### 8.4 Out of scope
ACACIA data, other impact categories, grid projections, per-kind converter data, cost, Grasshopper changes (it reads `summary` only).

### 8.5 Finished means
All tests pass, ruff clean; Zurich example rerun on the Mac with `CH2023_grid_emissions.csv` (from `26_shade_happens`, not committed) for all six runs, report written; build report lists system payback for each wiring, break-even irradiation, number of facade modules below it, converters outside range, run times with and without module detail; ADR-009 written; Justin has looked at page 2.

## 9. Build report
Built 2026-12-02 on `report-maps` (from `report` 4157bd2), in the same session as the planning, at Justin's request ("do it all"). Work in the cloud container; files copied to the Mac and checked byte for byte; Mac run through Rhino's Python.

### Done
- `carbon.py` (3.1), `data/embodied.json` and `analysis` factors, allocation, payback with the new signature, break-even (3.2, 3.3), `solve_detail` and the operating-point walk (3.4), `simulate(module_detail, ideal_only)`, `cactus run --carbon --embodied`, results fields (3.6), `PivotNorm` and one dark-grey-yellow scale, page 2, electrical shading-loss table (3.7, 3.8), example `run.py` (`--carbon`, `--embodied`, `--no-module-detail`), ADR-009, ADR-008 amendment, AGENTS.md (layout, invariant 9, contract row, Don't).
- Tests T1-T19 in `tests/test_carbon.py`, `tests/topology/test_operating_point.py`, `tests/test_report.py`.

### Change outside the plan (Justin approved in chat, 2026-12-02)
**`max_power_point` overshot at bypass kinks.** It fitted a parabola through the best sample and its neighbours; where those straddle a kink the fitted peak lies far above the curve (one case: 21.4 W reported, curve never above 14.4 W, and I x V = 12.7 W). Random per-cell shade: wrong in 25 of 33 solves, up to +175 %. Now the exact maximum over the piecewise-linear curve (P = I V). Regression test `test_mpp_is_a_point_on_the_curve_at_a_kink`. Effect on the Zurich street example (full year, Radiance): central 10031 -> 10031, string MPPT 10339 -> 10311 kWh (-0.3 %), optimisers 11038 -> 10939 kWh (-0.9 %); unshaded runs within 1 kWh. R3 (`build-v0.1.md`) is affected too and was not rerun.
Three existing assertions changed with it, each recorded in the test: the MPP current in `test_parallel_identity`, `test_r2a_shaded_block`, `test_module_rated_current` is now checked to one grid step instead of rel 1e-3 / 0.01 A (the exact maximum of a sampled curve sits on a sample; power still within the old tolerances).

### Plan corrections found while building
1. **Invariant 9 as written was wrong for blocked strings**: the modules' DC power exceeds the converter input by the blocking-diode loss (I x 0.5 V). Stated now as DC sum = input + diode loss; holds to 6e-8 or better in every case, random shade included (after the MPP fix; before it, up to 68 % off). Delivered shares split each converter's input in proportion to DC power, so they sum to the array power exactly.
2. **T14's expectation was wrong**: at 20 % irradiance the dim module's bypass diodes conduct and the bright modules run exactly at their ideal (dim module about -8 W). The drag shows at mild shade (85 %: bright modules at 93 % of ideal). Tests cover both.
3. `test_carbon_payback` in `test_pipeline.py` moved to the new signature (avoided kg/yr, embodied kg).

### Checks
Cloud container: `uv sync` Checked 28 packages; `uv run pytest` 133 passed, 1 skipped (Radiance absent); ruff check: All checks passed; format: 72 files already formatted.
Mac (Radiance on PATH): 134 passed, 0 skipped; ruff clean.

### Zurich street, full year, CH 2023 hourly (Electricity Maps LCA column, mean 84.9 g/kWh; energy-weighted 74.7 g/kWh)
| Run | kWh | Embodied kg (converters) | Avoided kg/a | Payback | Break-even kWh/m2a | Converters outside 2.5-20 kW |
|---|---|---|---|---|---|---|
| central shaded | 10031 | 23203 (2532) | 750 | never | 1001 | 0 |
| string MPPT shaded | 10311 | 25239 (4568) | 770 | never | 1060 | 12 |
| optimisers shaded | 10939 | 27771 (7100) | 815 | never | 1102 | 144 |
Central, by surface: roof 16.9 years; facades F1-F4 never (avoided 38-120 kg/a against 3867 kg each). All 96 facade modules lie below the break-even irradiation; the roof's 48 above.
Run time per run (6 workers): shaded 35 s without module detail, 76 s with it (the unshaded ideal pass is most of the difference); unshaded runs unchanged (37 s).

### Notes (not changed)
- `examples/zurich_street/run.py` does not add the out-of-range converter warning to `warnings` (the CLI does); the report footer states the count either way.
- The Electricity Maps header in `CH2023_grid_emissions.csv` is double-encoded (`gCOâ‚‚eq`); the "(LCA)" match still finds it.
- R3 not rerun after the MPP fix.
- ACACIA database not packaged (Justin: separate, maybe encrypted later).

### Questions back to planning
None open.
