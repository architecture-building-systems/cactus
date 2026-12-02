# Topology as data plan (phase 2a)

Status: Done (ADR-003, merged to main 2026-12-02)
Date: 2026-11-11. Code checked at cactus `main` 3bb2762.
Branch for the work: `phase-2a-topology`
Depends on: `electrical-core.md` (Done)

Justin's answers when phase 1 closed (2026-11-11):

1. Phase 2 is split. 2a: series/parallel tree, bypass and blocking diodes, warning checks, the deferred parallel range check, reference case R2. 2b: converters (optimisers, per-string MPPT, microinverters). This plan covers 2a only.
2. Cross ties are not needed. Left out of 2a and listed as deferred.
3. The topology is a plain dataclass tree that serialises to JSON from the start. Phase 3 adds versioning and the legacy-pickle reader only.
4. R2 is a hand-checkable array of about 12 modules with expected values worked out in the plan before any code, based on the `bipv_heat` 12-module string if the data allows. One MPPT on one string is `max_power_point` on the string, so it fits 2a. The plan decides between the measured string, a synthetic variant, or both (section 3.7).

Numbers in this plan were computed on Python 3.13 in the cloud container with the phase 1 code at 3bb2762 and a throwaway prototype of the solve described in section 3 (not committed). "Reference" means an independent calculation with pvlib's `v_from_i` / `i_from_v` on module- or group-level De Soto values, without any cactus `series` or `parallel` call.

## 1. What the code says

### 1.1 Phase 1 code

1. `IVCurve`, `series`, `parallel`, `bypass` and `max_power_point` already compose. A tree solve is a post-order walk: a block of cells becomes `series` of cell curves, a series node becomes `series` of its children (then `bypass` if it has a diode across it), a parallel node becomes `parallel`, and the root goes to `max_power_point`. None of these functions has to change.
2. `cell_voltage_at_current` computes every cell of one parameter set on one grid in one call. A solve makes one call per module type.
3. `series` uses only the current range all operands share and requires it to include 0 A. So every cell that sits on a series path must be on the same grid, sized for the largest current that path carries. A grid per module would be wrong: a module at 100 W/m2 next to modules at 1000 W/m2 would get a grid ending at 1.36 A, and the whole string would stop at 1.36 A instead of bypassing that module at 8 A.
4. `parallel` uses only the voltage range all operands share. Its top is set by the operand with the lowest maximum voltage, which is that operand's voltage at its most negative grid current (-0.5 times the grid's reference current). Measured with the R2 module (section 3.7):
   - Strings of 7 and 5 modules in parallel, no blocking diodes: the shared range ends at 87.3 V with 3.90 A still flowing, so the array curve never reaches open circuit. The maximum power point is inside the range (70.4 V) and matches the reference to 0.02 %.
   - Eight strings of 5 modules at 1000 W/m2 in parallel with one dark string of 2 modules, no blocking diodes: the maximum power point sits on the top edge of the range (2142.6 W at 33.68 V). The true answer is somewhere above the edge and the result is silently wrong. This is review finding 3 of `electrical-core.md` section 9, made concrete.
5. Blocking diodes cannot be expressed yet. A string behind a blocking diode carries no current above its open-circuit voltage at any voltage up to the diode's reverse rating: a vertical segment at 0 A. On a current grid this is one extra sample at a tiny negative current. Building the diode as its own curve and calling `series` resamples the string and costs 0.07 % of power in R2b; building the blocked curve directly from the string's samples costs 0.016 % (section 3.4).
6. Missing for 2a: node types, a module template, cell index ranges, a solve over a tree, a component count, the two warnings, the range check, a rated current per module type, JSON.

### 1.2 The `bipv_heat` data (bipv-heat-analysis, read-only)

Checked 2026-11-11 by reading files in `01_experimental_phase`, `notebook/module` and the p01 paper. `AGENTS.md` does not say measured data is missing; `migration.md` section 7 does, and is corrected in this change.

Correction to the premise: the 12 modules were not on an MPPT tracker. They were wired in series to a PVPM IV tracer (Photovoltaik Engineering), which sweeps the string every 30 or 60 s and reports the maximum power point of each sweep. The "MPPT_*" channels in the sensor list are that sweep maximum. So there are full IV sweeps, and there is no tracker efficiency in the loop.

| Item | Exists? | Where and what |
|---|---|---|
| Module make | yes | 3S Swiss Solar Solutions TeraSlate, size S, 110 Wp, mono "G12 PERC half cell" |
| Datasheet values | partly | `single_module_tests_IV/teraslate_110Wp_data.txt`: Isc 8.5 A, Voc 16.6 V, Imp 8.1 A, Vmp 13.6 V, alpha 0.00039 /K, beta -0.00244 /K, gamma -0.00319 /K, 24 cells, 2 bypass diodes. No NOCT, shunt resistance, saturation current or cell layout. Series resistance 0.29 ohm there is an estimate, not a datasheet value. `BIPV_modules_documentation_de.pdf` is the mounting manual, no electrical data. |
| Array IV sweeps | yes | `full_array_experiments/yes_pv/pvpm/<experiment>/`: 5192 `.TXT` sweeps over 78 experiment folders (July to September 2025), 12 modules in series. Some folders also hold `.SUI` (PVPM binary, same sweeps). |
| Sweep format | yes | `;`-separated, CRLF. Rows 1-100: voltage V, current A, power W from 0 V to near Voc. Row 101: Voc. Row 102: module temperature degC, effective irradiance W/m2. Row 105: Vmpp, Impp, Pmpp. Row 106: Voc, Isc. First quadrant only; no reverse bias. |
| Example sweep | | idx-021 (1000 W/m2 set, chamber 20 degC), 31-07-2025 10:09:58: Voc 183.66 V, Isc 8.607 A, Pmp 989.98 W at 161.43 V, 6.13 A; 55.6 degC; 983.6 W/m2. Two visible steps (near 87 V and 170 V): bypass diodes conducting. |
| Irradiance | point only | One calibrated mono-Si reference cell per sweep (PVPM). The LEDSS log has three pyranometer columns, but they read about -1560 W/m2 throughout idx-021 (not connected). |
| Irradiance uniformity | indirect | No in-situ map during the array tests. Facility figure: about 14 % uniformity over 2 x 3 m (p01 paper). March 2026 positional sweep of one module (4 x 5 grid, 12 positions coincide with the array's 4 x 3): module Isc / (Isc_STC x G_ref / 1000) from 0.7 (left edge) to 1.1, Isc CV 8.5 % after temperature correction. Within-module gradients are not resolved. |
| Module temperature | partly | Per sweep: one PVPM sensor (module not recorded). cDAQ, 1 s: 12 PT100 on the four centre-column modules (top, centre, bottom of each), none on the outer columns. idx-021 at 10:09:50: 50.7 to 55.7 degC across those 12. The p01 paper says each module had an RTD; the sensor list says centre column only. The column order of the cDAQ files was taken from the sensor list and not checked against the channel file. |
| Sampling | yes | Sweeps 30 or 60 s; cDAQ 1 s; LEDSS log 0.025 s (set power per channel, arm position). |
| Processed data | not read | 119 `.feather` files in `2_processed_experiment_data` (no pyarrow in the device shell). |
| Single-module sweeps | yes | March 2026: positional (`20260316`, 177 sweeps), partial shading (`20260317`), angle of incidence (`20260320`); 2024 outdoor reference (TDMS, xlsx). |
| Reverse-bias or per-module curves in the array | no | Only the string terminal is swept. |

What the model gives against the example sweep (12 TeraSlate in series, uniform, at the sweep's 983.6 W/m2 and 55.6 degC, fitted parameters from section 3.7): Voc 184.10 V (measured 183.66, -0.24 %), Isc 8.46 A (8.61, +1.7 %), Pmp 1178.3 W (990.0, -16 %). The p01 paper's reconstruction from the 12 positional-sweep curves reaches 1092.9 W against 977.9 W measured (idx-021).

## 2. Critique

Risks, highest first:

1. **One grid per solve (section 3.3) costs low-light accuracy in dim branches.** A branch at 100 W/m2 in a tree whose brightest cell is at 1000 W/m2 is solved on a grid scaled to 1000 W/m2. ADR-004 measured about 2.5 % error for that case; the branch is about 10 % of array power, so about 0.25 % of the array. Accepted for 2a; R3 in phase 4 shows whether it matters. The alternative (a grid per branch) fails worse, see 3.3.
2. **The range check catches a maximum power point on the edge, not a truncated curve.** In R2c the array curve stops at 87.3 V with 3.9 A flowing. Its maximum power point is right, its open-circuit voltage is not. 2a documents that the root curve's voltage at 0 A is not the array's open-circuit voltage when unequal strings are paralleled without blocking diodes, and raises only when the maximum power point itself is range-bound. 26_shade_happens (strings of 4 and 11 on one bus) falls in the first group, not the second.
3. **The measured string cannot validate topology in 2a.** The topology of one string is trivial; what the data tests is the module model and the light field. Per-module irradiance is unknown to about +-15 % and within-module gradients are unknown; the uniform model is 16 % above the measurement, and the paper's per-position reconstruction is still 12 % above. Temperature is known to about +-3 K (centre column only), which is +-0.8 % in Voc. Only Voc (within about 1 %) and an upper bound on Pmp are checkable. Used as a test, the measured string would either have a tolerance wide enough to pass anything or would fail for reasons outside 2a.
4. **JSON from day one fixes a schema before phase 3 designs the layout file.** Stress-tested in 3.6. The real costs are small: files written now have no compatibility promise, and phase 3 must embed the topology as one part of a larger file. Mitigated by a `format` and `version: 0` field (question 3) and by making `to_dict` the main interface.
5. **The fitted TeraSlate parameters have an ideality factor of 0.93** (a_ref 0.5735 V for 24 cells). Below 1 is not physical, but the fit reproduces all four datasheet points exactly. Fine for a synthetic R2. A measured-data validation (V1, phase 4) should fit from sweeps instead.
6. **Warnings at construction will fire on every unequal-string layout**, which is most of 26_shade_happens. One warning per parallel node, as the Don't list asks. Users can filter `TopologyWarning`.

Cut:

- Cross ties (Justin, 2026-11-11).
- A grid per branch or per module (see 3.3).
- A datasheet-fitting function in the library. R2 stores its fitted values as test constants with provenance, like D001.
- A separate "string" node type. A string is a `Series` of modules.
- File read/write helpers. `to_json` returns a string.

Defer:

- Converters and the "string outside a converter's voltage window" warning: 2b.
- Cross ties: no phase yet.
- Measured validation V1 (the `bipv_heat` string with a per-module light field from the positional sweep): phase 4, where irradiance and temperature maps exist.
- A voltage-class warning (parallel branches with equal module counts but different module types): not asked for; add with 2b's window check if wanted.
- Part numbers on diodes for carbon and cost: phase 7. Counts only in 2a.
- Cell maps (where each cell sits on the module) and geometry: phase 3.

Keep: phase 1 functions unchanged; one new curve function (`blocking`); invariants 1 to 4 and 8 untouched.

## 3. Design

### 3.1 Nodes

All frozen dataclasses in `src/cactus/topology/nodes.py`. Children are tuples (lists are converted), so trees compare by value.

| Type | Fields | Meaning |
|---|---|---|
| `Diode` | `forward_voltage=0.5` V, `reverse_voltage=1000.0` V | Ideal diode. A bypass diode uses the forward voltage. A blocking diode uses both. |
| `Cells` | `count` | `count` cells of the enclosing module in series. Leaf of a module template only. |
| `Module` | `name`, `module_type`, `first_cell` | One module. Its cells are `first_cell` to `first_cell + n_cells - 1` in the solve's cell arrays. Leaf of the array tree only. |
| `Series` | `children`, `bypass=None`, `blocking=None` | Children in series. `bypass`: a diode across this node. `blocking`: a diode in series with this node, applied after the bypass. |
| `Parallel` | `children` (at least 2) | Children in parallel. |
| `ModuleType` | `name`, `cell` (`CellParameters`), `circuit` | A module template. `circuit` is a tree of `Series`, `Parallel` and `Cells`. `n_cells` is the sum of its `Cells` counts. Cells are taken in depth-first order of the `Cells` leaves. |
| `Topology` | `module_types`, `root` | The array. `root` is a tree of `Series`, `Parallel` and `Module`. `n_cells` is the sum over modules. |

How things are referenced:

- Cells by index into the per-time-step irradiance and temperature arrays. A module owns a contiguous block, so the tree holds one integer per module, not one entry per cell. Which physical cell is which index inside a module is phase 3's cell map.
- Modules by name (unique) and by module type name (must exist in `module_types`).
- Diodes as attributes of the node they act on. This is invariant 1 stated as data: a bypass diode belongs to the group it spans.

The TeraSlate module: `Series((Series((Cells(12),), bypass=Diode()), Series((Cells(12),), bypass=Diode())))`. The physical D001 half-cell module: `Series` of three `Series((Parallel((Cells(24), Cells(24))),), bypass=Diode())`, a parallel inside a series.

`Topology.__post_init__` raises `ValueError` for: duplicate module type or module names; an unknown module type; a `Cells` in the array tree or a `Module` in a template; module cell blocks that overlap or leave gaps in `0 .. n_cells - 1`. It then runs the warning checks (3.5). `ModuleType.__post_init__` checks its circuit has at least one `Cells` and no `Module`.

Rejected:

- Explicit diode nodes in the tree: a bypass diode is not in series or parallel with anything in the sense the tree means; as a node it would need special rules about what it spans.
- One leaf per cell in the array tree: 288 leaves for R2, thousands for a facade, and the module structure repeated in every module.
- Implicit cell order (cells numbered in tree order): ties the irradiance arrays to the order a front end happens to write modules in. An explicit offset is checked.
- Module-level datasheet values in `ModuleType`: the solve needs cell values, and converting needs N_s and N_p, which the circuit already states. Phase 3's device-table reader does the conversion once with `cell_parameters_from_module`.

### 3.2 Solve

`solve(topology, irradiance, temperature, n_points=600) -> IVCurve` for one time step. Irradiance is one value per cell (W/m2); temperature a scalar or one value per cell (degC).

1. Build one current grid (3.3).
2. For each module type, one `cell_voltage_at_current` call for all its cells.
3. Walk the tree post-order: `Cells` -> `series` of its cell curves; `Module` -> its type's circuit with its cell offset; `Series` -> `series` of children, then `bypass` if set, then `blocking` if set; `Parallel` -> `parallel` of children, then the range check (3.4) if every ancestor is a `Parallel`.
4. Errors from `series` and `parallel` are re-raised with the node's path (for example `root/1/B03:circuit/0`).

The maximum power point of the root is `max_power_point(solve(...))`. That is one MPPT on the whole array, which is what the `bipv_heat` string had.

### 3.3 One grid per solve

The grid is `cell_current_grid` over all cells of the topology; with several module types, the type whose grid ends highest. Reasons, from finding 3 and finding 4: every series path needs a grid sized for the current it carries, and a parallel branch's reverse range (-0.5 of the grid's reference) must be comparable to what the other branches can push into it. A grid per branch fails both ways: a dark string on its own grid can sink only -4 mA, so every dark string without a blocking diode would trip the range check.

Rejected: a grid per module (finding 3); a grid per child of a parallel node (dark branches above); a wider negative range for every grid (moves points away from the maximum power region at every irradiance to serve a rare case).

This replaces the carried-forward note "cell grids per assembly" with "one grid per tree and time step" (question 5).

### 3.4 Blocking diodes and the parallel range check

`blocking(curve, forward_voltage=0.5, reverse_voltage=1000.0)` in `curve.py`. With k the index where `curve.current == 0.0` and `d = 1e-6 * curve.current[-1]`:

- current: `[-d]` followed by `curve.current[k:]`
- voltage: `[curve.voltage[k] + reverse_voltage]` followed by `curve.voltage[k:] - forward_voltage`

Above its open-circuit voltage the blocked string leaks at most `d` up to the diode's reverse rating, so it never limits a parallel's shared range. Its own reverse-bias samples are dropped, which is correct behind a blocking diode. Measured: 5 modules, unblocked 550.770 W, blocked 546.722 W (550.770 - 0.5 x 8.098). Output length is one plus the number of non-negative grid points; with the scaled grid that number is the same at every time step.

Rejected: a diode curve combined with `series` (resamples, 0.07 % in R2b); a flag on `parallel` that treats some operands as zero above their Voc (special case inside a phase 1 function).

Range check (review finding 3): at every `Parallel` whose ancestors are all `Parallel`, let `c` be the result and `p = where(c.current >= 0 and c.voltage >= 0, c.current * c.voltage, 0)`. If `c.current[0] > 0` and `argmax(p) == 0` and `p[0] > 0`, raise `ParallelRangeError` (a `ValueError`) naming the node, the edge voltage and the current still flowing, and saying that a blocking diode on the short or dark branch, or fewer parallel branches, avoids it. A `Parallel` below a `Series` needs no check: if its curve does not reach 0 A, `series` already raises.

Rejected: a warning (the number is wrong, and the Don't list says raise); checking every truncated curve (would fire on R2c and on 26_shade_happens, where the maximum power point is right).

### 3.5 Warning checks

`check_topology(topology) -> list[str]`, called from `Topology.__post_init__`, which issues each message with `warnings.warn(message, TopologyWarning)`.

1. **Parallel strings of unequal module count.** For each `Parallel` in the array tree: count the modules under each child. If the counts differ, warn with the node path and the counts.
2. **Series modules of different current class.** For each `Series` in the array tree whose parent is not a `Series`: collect the modules in series along it (children that are `Module`s, and modules inside child `Series`, not through a `Parallel`). The current class of a module type is its maximum power current at 1000 W/m2 and 25 degC, computed by `module_type_mpp` from its own circuit and cached. Warn if max / min - 1 > `CURRENT_CLASS_TOLERANCE` (0.02, question 2), naming the modules and currents.

Rejected for 2: a stored datasheet Imp on `ModuleType` (a second value that can disagree with the cell parameters; one home per fact); a declared bin label (not in any datasheet we have).

### 3.6 JSON

`serialise.py`: `to_dict`, `from_dict`, `to_json(topology, indent=1) -> str`, `from_json(text) -> Topology`.

```json
{"format": "cactus-topology", "version": 0,
 "module_types": [{"name": "teraslate-110",
   "cell": {"I_L_ref": 8.50245580073773, "...": "all 11 CellParameters fields"},
   "circuit": {"type": "series", "bypass": null, "blocking": null, "children": [
     {"type": "series", "bypass": {"forward_voltage": 0.5, "reverse_voltage": 1000.0},
      "blocking": null, "children": [{"type": "cells", "count": 12}]}, "..."]}}],
 "root": {"type": "parallel", "children": [
   {"type": "series", "bypass": null,
    "blocking": {"forward_voltage": 0.5, "reverse_voltage": 1000.0},
    "children": [{"type": "module", "name": "A01", "module_type": "teraslate-110", "first_cell": 0}, "..."]}]}}
```

Rules: every node has a `type` tag; decoding goes through one table from tag to class; unknown tags, unknown keys and missing required keys raise `ValueError`; `bypass` and `blocking` may be missing (read as null); `count` and `first_cell` must be integers and not booleans; `json.dumps(..., allow_nan=False)`, so a NaN parameter raises. Python writes floats as their shortest exact repr, so the round trip is exact.

Stress test against phase 3:

| Phase 3 needs | Does 2a's JSON hold up? |
|---|---|
| A layout file with geometry, cell maps, sensor mapping and topology | Yes, if the topology is one section of it. `to_dict` returns a plain dict for that. A standalone topology file is a convenience, not the format. |
| Versioning | Files written in 2a carry `version: 0`, meaning no compatibility promise. Phase 3 defines version 1 and decides whether to read 0. Without the field, phase 3 would have to treat "no field" as a version. Costs one line now. |
| Legacy pickle reader | Must produce this tree. The Workbench and 26_shade_happens used series strings of modules, strings of unequal length on one bus, D001 with two half-cell strings: all expressible. The cross-tied variants are not; Justin dropped cross ties and the TCT model was not a circuit operation (shade-happens review, finding 3). |
| Device table (`cactus_devices.csv`, module-level values) | Converted to cell values on reading, with `cell_parameters_from_module`. The JSON stores cell values: what the solve uses, no conversion at load. |
| Cell maps per module type | Phase 3 adds an optional field to `ModuleType`. Optional fields with defaults do not break 2a files. |
| New node types (2b) | The type table takes a new tag; existing tags unchanged. |
| Size | One object per module and per series or parallel node: a few hundred KB for a 2000-module facade. |

Verdict: JSON from day one holds. The schema is not frozen until phase 3 sets version 1.

Rejected: pickle (Don't list); a versioned contract now (phase 3's job, Justin's answer 3); lenient decoding that ignores unknown keys (hides typos in hand-written files).

### 3.7 R2: decision and expected values

Decision: R2 is synthetic, built on the `bipv_heat` hardware (the TeraSlate module, 12 modules), in three wirings. The measured string is not a 2a test; it becomes validation case V1 in phase 4. Reasons: the topology content of the measured case is one series string, which R2a covers exactly; the measured Pmp differs from the model by 16 % for reasons that are about the light field, not the circuit (section 2, risk 3); and a test that needs data from another repository, or a copy of it, should wait until it can test something. The numbers in 1.2 are recorded so phase 4 starts from them.

Module: TeraSlate 110 Wp, 24 cells in series, two bypass diodes over 12 cells each (question 7). De Soto values fitted to the datasheet with `pvlib.ivtools.sdm.fit_desoto(v_mp=13.6, i_mp=8.1, v_oc=16.6, i_sc=8.5, alpha_sc=0.00039*8.5, beta_voc=-0.00244*16.6, cells_in_series=24, EgRef=1.121, dEgdT=-0.0002677, root_kwargs={"method": "lm"})` (the default method does not converge):

```
I_L_ref = 8.502455800737732   I_o_ref = 2.2744778283252505e-12   R_s = 0.14943351594432602
R_sh_ref = 517.2182236166957  a_ref = 0.5734847511914359        alpha_sc = 0.003315
n_series = 24, n_parallel = 1
```

At 1000 W/m2 and 25 degC pvlib gives exactly the datasheet: Pmp 110.160 W, Voc 16.600 V, Isc 8.500 A, Imp 8.100 A.

Cases (all at 25 degC; "shaded block" = cells 0 to 11, the first diode group of the first module, at 200 W/m2, all other cells at 1000 W/m2):

| Case | Wiring | Hand check | Reference | Prototype |
|---|---|---|---|---|
| M | one module | pvlib on module values | 110.160 W, Voc 16.600 V | 110.154 W |
| R2a-u | 12 in series (the measured wiring), uniform | 12 x M | 1321.92 W, Voc 199.20 V | 1321.848 W, 199.1998 V |
| R2a-s | 12 in series, shaded block | max over I of (11 Vm(I) + Vg(I) + max(Vg200(I), -0.5)) I, with Vm the module and Vg the 12-cell group at 1000 or 200 W/m2 | 1262.79 W at 8.099 A, 155.92 V; second peak 325.7 W at 1.694 A, 192.3 V | 1262.723 W at 8.097 A |
| R2b | string A (7 modules, shaded block in A01) parallel to string B (5), blocking diode on each | P = V (I_A(V) + I_B(V)) with I_B(V) = Im((V + 0.5)/5) and I_A from 6 Vm + Vg + max(Vg200, -0.5) - 0.5, maximised over V | 1130.37 W at 69.97 V; I_A 8.475 A, I_B 7.680 A | 1130.196 W |
| R2c | as R2b without blocking diodes | as R2b without the 0.5 V terms; R2c - R2b is about 0.5 V x 16.16 A = 8.08 W | 1138.45 W at 70.44 V | 1138.272 W; curve ends at 87.3 V with 3.90 A (truncated, no error) |
| RC | 8 strings of 5 modules at 1000 W/m2 parallel to 1 string of 2 modules at 0 W/m2 | | without blocking: range-bound (MPP on the edge at 33.68 V) | `ParallelRangeError` |
| RC-b | as RC, blocking diode on the dark string only | 8 x 550.770 W | 4406.16 W | 4406.02 W |

R2a-u and R2a-s exercise the measured wiring and the bypass diodes; R2b and R2c exercise unequal strings, blocking diodes and the unequal-count warning; RC and RC-b exercise the range check. All cases are solved on the one-grid rule; prototype errors are at most 0.016 %. R2 solves in about 0.03 s.

### 3.8 Component count and invariant 7

`count_components(topology) -> ComponentCount` with `modules` (by type name), `cells`, `bypass_diodes`, `blocking_diodes`. It walks the same expanded tree as the solve (`iter_nodes`, module circuits inlined under each module). A bypass diode inside a module template counts once per module. R2b: 12 TeraSlate, 288 cells, 24 bypass, 2 blocking.

Invariant 7 test: patch the `bypass`, `blocking` and `cell_voltage_at_current` names inside `cactus.topology.solve` with counting wrappers, solve R2b and the D001 module, and check the counted calls and cells equal `count_components`. This tests that the solve used exactly what the count reports, without adding a trace to the public interface.

### 3.9 Left open for 2b

Converter types 2b must support and where each sits in the tree:

| Converter | Wraps | Output upward |
|---|---|---|
| Module optimiser (DC-DC) | one `Module` | power at the module's maximum power point, times efficiency; in a series of optimisers the string current is set by the inverter |
| String MPPT (one inverter input per string) | one `Series` string | power at the string's maximum power point, within the input's voltage window |
| Microinverter | one `Module` (or a pair) | AC power; outputs add on the AC side |
| Central inverter window | the root | maximum power of the root curve restricted to the inverter's voltage window and current limit |

The one property the 2a tree must have: a node can mark a boundary where the solve takes the maximum power point of its subtree and passes power, not a curve, upward. 2a provides it as follows, so 2b adds one node type and changes no existing one:

- `Series` and `Parallel` children are any node (an open set), so a boundary node can wrap any subtree without the subtree changing.
- JSON decoding goes through one tag table; 2b adds `"converter"`.
- The solve and the count each dispatch on node type in one function; 2b adds a branch that returns power, and a rule in `Series`/`Parallel` for children that all return power (add them, subject to window limits). Mixing curves and power under one node raises.

Sketch, a string of optimised modules on one inverter input:

```python
Converter(
    kind="string-inverter",
    window=(60.0, 500.0),
    child=Series(
        children=tuple(
            Converter(
                kind="optimiser",
                efficiency=0.985,
                child=Module(
                    name=f"A{k:02d}", module_type="teraslate-110", first_cell=24 * k
                ),
            )
            for k in range(12)
        )
    ),
)
```

What 2a deliberately does not decide: the `Converter` fields and kinds; efficiency models; how a series of optimisers shares voltage and current, and what happens at their output limits; AC versus DC addition; whether a string MPPT is a node or a property of a parallel bus input; the "string outside a converter's voltage window" warning; converter counts for carbon. ADR-003 (section 6) marks these as 2b's.

Rejected: a `converter` field on every node now (puts 2b's undesigned data in 2a's schema and on every node).

## 4. Phased plan

| Step | Work | Files | Tests |
|---|---|---|---|
| 2a.1 | `blocking` | `electrical/curve.py`, `electrical/__init__.py` | `test_blocking_*` |
| 2a.2 | node types and validation | `topology/nodes.py` | `test_nodes.py` |
| 2a.3 | solve, one grid, range check, module rated current | `topology/solve.py` | `test_solve.py` (R2, D001, RC) |
| 2a.4 | warning checks | `topology/checks.py` | `test_checks.py` |
| 2a.5 | component count | `topology/count.py` | `test_count.py` (invariant 7) |
| 2a.6 | JSON | `topology/serialise.py` | `test_serialise.py` |
| 2a.7 | docs | `AGENTS.md` | |
| 2b | converters, voltage-window warning | later plan | R2 with converters |

## 5. Brief for the building session

Self-contained. Do not change `cell.py` or any existing test. Units: A, V, W, W/m2, degC.

### 5.1 Files to create or change

- `src/cactus/electrical/curve.py`: add `blocking`. Export it from `src/cactus/electrical/__init__.py`.
- `src/cactus/topology/__init__.py`: export `Diode`, `Cells`, `Module`, `Series`, `Parallel`, `ModuleType`, `Topology`, `TopologyWarning`, `ParallelRangeError`, `solve`, `module_type_mpp`, `check_topology`, `count_components`, `ComponentCount`, `to_dict`, `from_dict`, `to_json`, `from_json`.
- `src/cactus/topology/nodes.py`, `solve.py`, `checks.py`, `count.py`, `serialise.py`.
- `tests/electrical/test_curve.py`: add the `blocking` tests.
- `tests/topology/__init__.py` (empty, if the test layout needs it), `conftest.py`, `test_nodes.py`, `test_solve.py`, `test_checks.py`, `test_count.py`, `test_serialise.py`.
- `AGENTS.md`: Layout (the topology modules and `blocking`); pipeline line; invariant 7 test name; invariant 2 gains `test_parallel_range_error`; Contracts gains "Topology JSON (`cactus.topology.serialise`, version 0) is not a contract yet; phase 3 makes it one."

### 5.2 Functions

`blocking(curve, forward_voltage=0.5, reverse_voltage=1000.0) -> IVCurve` (curve.py). `ValueError` if `forward_voltage < 0`, if `reverse_voltage <= 0`, if `curve.current[-1] <= 0`, or if 0.0 is not an element of `curve.current`. With k the index of 0.0 and `d = 1e-6 * curve.current[-1]`: current `concatenate([[-d], curve.current[k:]])`, voltage `concatenate([[curve.voltage[k] + reverse_voltage], curve.voltage[k:] - forward_voltage])`.

nodes.py:

- `Diode(forward_voltage: float = 0.5, reverse_voltage: float = 1000.0)`: `ValueError` unless both finite, forward >= 0, reverse > 0.
- `Cells(count: int)`: `ValueError` unless an int (not bool) >= 1.
- `Module(name: str, module_type: str, first_cell: int)`: name and type non-empty; `first_cell` an int (not bool) >= 0.
- `Series(children, bypass: Diode | None = None, blocking: Diode | None = None)`: at least 1 child; children converted to a tuple.
- `Parallel(children)`: at least 2 children; converted to a tuple.
- `ModuleType(name: str, cell: CellParameters, circuit)`: circuit is `Cells`, `Series` or `Parallel` with no `Module` anywhere and at least one `Cells`. Property `n_cells`.
- `Topology(module_types, root)`: module types converted to a tuple. `ValueError` as listed in 3.1. Properties `n_cells`, `modules` (tuple in depth-first order). Method `module_type(name) -> ModuleType`. After validation, a local import of `check_topology` and `warnings.warn(message, TopologyWarning, stacklevel=2)` for each message.
- `class TopologyWarning(UserWarning)`.
- `iter_nodes(topology)`: yields `(path, node, module)` for every node, depth first, with each module's circuit inlined directly after the `Module` (module is the enclosing `Module` or `None`). Paths: `root`, `root/0`, `root/0/A01`, `root/0/A01:circuit`, `root/0/A01:circuit/1`.

solve.py (import `bypass`, `blocking`, `series`, `parallel`, `IVCurve`, `cell_current_grid`, `cell_voltage_at_current` as module-level names; the invariant 7 test patches them):

- `class ParallelRangeError(ValueError)`.
- `solve(topology, irradiance, temperature, n_points=600) -> IVCurve`. `ValueError` if `irradiance` is not 1-D of length `topology.n_cells`, or `temperature` is neither a scalar nor that shape. Steps as in 3.2 and 3.3: grid = for each module type in use, `cell_current_grid(type.cell, irr[cells], temp[cells], n_points)`, keep the one with the largest last value; then one `cell_voltage_at_current` per type into an array of shape `(n_cells, n_points)`. `Cells` -> `series([IVCurve(grid, v[i]) ...], n_points)`; `Series` -> `series` of children, then `bypass(c, d.forward_voltage)`, then `blocking(c, d.forward_voltage, d.reverse_voltage)`; `Parallel` -> `parallel(children, n_points)`, then the range check when all ancestors are `Parallel`. A `ValueError` from `series` or `parallel` is re-raised as `ValueError(f"{path}: {err}")` from it.
- Range check as in 3.4. Message names the path, `c.voltage[0]`, `c.current[0]`.
- `module_type_mpp(module_type, irradiance=1000.0, temperature=25.0, n_points=600) -> (i, v, p)`: the module type's circuit alone on `cell_current_grid` of its cells, then `max_power_point`. Cached (`functools.lru_cache`; `ModuleType` is hashable).

checks.py: `CURRENT_CLASS_TOLERANCE = 0.02`; `check_topology(topology) -> list[str]` with the two rules of 3.5. Rule 1 message contains the path and the module counts in child order (for R2b: `"root: parallel branches have unequal module counts [7, 5]"`). Rule 2 message contains the path, the module names and their currents to 3 decimals.

count.py: `ComponentCount(modules: dict[str, int], cells: int, bypass_diodes: int, blocking_diodes: int)` (frozen dataclass); `count_components(topology)` from `iter_nodes`.

serialise.py: `FORMAT = "cactus-topology"`, `VERSION = 0`; `to_dict`, `from_dict`, `to_json(topology, indent=1)`, `from_json(text)` with the schema and rules of 3.6. `from_dict` raises `ValueError` for a wrong or missing `format` or `version`.

### 5.3 Tests to write first

Fixtures in `tests/topology/conftest.py`: `TERASLATE` (the module values in 3.7, with the `fit_desoto` call as the provenance comment and the source file `bipv-heat-analysis/01_experimental_phase/1_raw_data/single_module_experiments/single_module_tests_IV/teraslate_110Wp_data.txt`); `teraslate` (`ModuleType("teraslate-110", ...)` with the two-group circuit); builders `string_of(n, names, first)`; `r2a()` (modules `M01`..`M12`, `first_cell = 24 * k`); `r2bc(blocked: bool)` (`root = Parallel(A, B)`, A = `A01`..`A07` at cells 0 to 167, B = `B01`..`B05` at 168 to 287, `blocking=Diode()` on both strings when blocked); `rc(blocked: bool)` (eight 5-module strings, then a 2-module string, 1008 cells; blocking diode on the 2-module string only). Irradiance arrays: `uniform` = 1000 everywhere; `shaded` = uniform with cells 0 to 11 at 200. Temperature 25. D001 values as in `tests/electrical/conftest.py`, physical circuit as in 3.1.

| Test | Set-up | Expected |
|---|---|---|
| `test_blocking_shape` (curve) | 5 unshaded TeraSlate modules in series via `bypass`/`series` on `cell_current_grid` | `current[0] == -1e-6 * current[-1]`; `voltage[0] == V(0) + 1000`; at every non-negative current voltage is the input's minus 0.5 exactly |
| `test_blocking_power` (curve) | same | `max_power_point` 546.72 W within 0.05 % (unblocked 550.77 W) |
| `test_blocking_errors` (curve) | forward -0.1; reverse 0; a curve without 0.0 in its current | each `ValueError` |
| `test_diode_cells_module_validation` | bad values listed in 5.2 | each `ValueError` |
| `test_topology_validation` | overlapping blocks; a gap; unknown type; duplicate module name; `Cells` in root; `Module` in a circuit; `Parallel` with one child; `Series` with none | each `ValueError` |
| `test_module_alone` | `Topology` with one TeraSlate, uniform | Pmp 110.160 W within 0.05 %; voltage at 0 A 16.600 V within 0.01 V |
| `test_r2a_uniform` | `r2a`, uniform | Pmp 1321.92 W within 0.05 %; voltage at 0 A 199.20 V within 0.01 V; no warning (`warnings.simplefilter("error")`) |
| `test_r2a_shaded_block` | `r2a`, shaded | Pmp 1262.79 W within 0.05 %; current at MPP 8.099 A within 0.01 A |
| `test_r2b_blocked` | `r2bc(True)`, shaded | Pmp 1130.37 W within 0.1 %; voltage at MPP 69.97 V within 0.3 V |
| `test_r2c_unblocked` | `r2bc(False)`, shaded | Pmp 1138.45 W within 0.1 %; no error; `curve.current[0] > 0` |
| `test_r2_blocking_difference` | R2c minus R2b | 8.08 W within 1 W |
| `test_parallel_range_error` (invariant 2) | `rc(False)`, 1000 on the 40 bright modules, 0 on the dark string | `ParallelRangeError`, message contains `root` |
| `test_parallel_range_blocked` | `rc(True)`, same irradiance | Pmp 4406.16 W within 0.05 % |
| `test_d001_physical_module` | D001 cells (`n_parallel=2`), physical circuit, uniform | Pmp 451.03 W within 0.05 % (pvlib `bishop88_mpp` on module values) |
| `test_input_shape_errors` | irradiance of length 287 for `r2a`; temperature of length 2 | each `ValueError` |
| `test_error_names_node` | a `Parallel` whose curve does not reach 0 A, in series with one more module: `Series((Parallel((string of 7, string of 5)), Module("X", ...)))`, 13 modules, uniform | `ValueError` (not `ParallelRangeError`) whose message starts with `root` |
| `test_module_rated_current` | `module_type_mpp(teraslate)` | current 8.098 A within 0.01 A; power 110.16 W within 0.05 % |
| `test_warn_unequal_parallel` | build `r2bc(True)` | exactly one `TopologyWarning` matching `[7, 5]` |
| `test_warn_current_class` | 12 in series: 6 TeraSlate and 6 of a type with `I_L_ref` x 1.05 (`dataclasses.replace` on the cell values) | one `TopologyWarning`; with x 1.01 no warning |
| `test_check_topology_returns_messages` | `check_topology(r2bc(True))` | list of one string; `check_topology(r2a())` is empty |
| `test_counts` | `r2a`, `r2bc(True)`, D001 physical | R2a: `{"teraslate-110": 12}`, 288, 24, 0. R2b: same modules and cells, 24, 2. D001: 144 cells, 3 bypass, 0 blocking |
| `test_counts_match_solve` (invariant 7) | build the topologies first (construction calls `module_type_mpp`), then patch `solve.bypass`, `solve.blocking`, `solve.cell_voltage_at_current` with counting wrappers; solve `r2bc(True)` and D001 | bypass calls == `bypass_diodes`; blocking calls == `blocking_diodes`; cells passed to `cell_voltage_at_current` == `cells`, each index once |
| `test_json_round_trip` | `r2bc(True)` and D001 physical | `from_json(to_json(t)) == t`; `to_json` of the result equals the first string; MPP of the decoded topology equal to the original's exactly |
| `test_json_document` | `to_dict(r2a())` | `format == "cactus-topology"`, `version == 0`, root `type == "series"` with 12 children of `type == "module"` |
| `test_json_rejects` | unknown node `type`; unknown key in a node; missing `first_cell`; `count: true`; `version: 1`; missing `format`; a module type with `R_sh_ref = nan` to `to_json` | each `ValueError` |

The 37 existing tests stay unchanged and pass.

### 5.4 Out of scope

Phase 2b (converters, inverter windows, voltage-window warning); cross ties; carbon and cost values (counts only); the time axis (one time step per `solve`); cell maps and geometry; the legacy-pickle reader and the versioning policy (phase 3); validation against the `bipv_heat` measurements (phase 4, V1); any change to `cell.py`, to `series`, `parallel`, `bypass` or `max_power_point`, or to the grid rules of ADR-004; per-branch grids; file read/write helpers.

### 5.5 Finished means

All tests in 5.3 pass with the stated tolerances and the 37 existing tests pass unchanged; `uv run ruff check` and `uv run ruff format --check` are clean; `AGENTS.md` is updated as in 5.1; the build report below is filled in; status set to "Built (awaiting review)" here and in `docs/plans/README.md`; one dated line in the Project brief's state log.

## 6. Cross-repo asks

- bipv-heat-analysis: none for 2a (read-only). For the p01 paper, nice-to-have: the paper says each array module had an RTD, the sensor list says only the centre column did, and the sweep files name a PVPM 1010C while the sensor list names a 2510C. Justin to check.

## 7. ADR outline

ADR-003: Topology as one description for the electrical solve and the component count. Covers phase 2; written when 2a closes (Accepted for the 2a part), amended when 2b closes.

- Context: 26_shade_happens built topology in ad-hoc scripts, and its power model and carbon model assumed different hardware (one MPPT per size class against a converter per string). The Workbench's topology solver was unused. Invariant 7.
- Settled by 2a: a frozen dataclass tree (`Series`, `Parallel`, `Module`, `Cells`, `ModuleType` templates); diodes as attributes of the node they act on; cells by contiguous block per module; one current grid per tree and time step; the blocking-diode construction; `ParallelRangeError` for a range-bound maximum power point; the two warnings, with current class derived from the module type; counts from the same walk as the solve; JSON with type tags, `version: 0`. Cross ties out.
- Left to 2b: the converter boundary node and its fields; how power combines above a boundary; voltage windows and the third warning; efficiencies; converter counts.
- Rejected alternatives: those in 3.1, 3.3, 3.4, 3.6 and 3.9.

## 8. Questions for Justin

1. R2: synthetic on the `bipv_heat` module in three wirings (3.7), measured string deferred to phase 4 as V1 with the numbers in 1.2. Agree, or do you want a loose measured check in 2a (one sweep copied into `tests/data`, Voc within 1 %, Pmp below the uniform model)?
2. Current-class warning: class = maximum power current at STC computed from the module type; warn above a 2 % spread. Is 2 % right?
3. JSON carries `"format": "cactus-topology"` and `"version": 0` now (no compatibility promise; phase 3 defines version 1). Agree, or no version field until phase 3?
4. Range check raises `ParallelRangeError` (not a warning), and only when the maximum power point is on the edge; a truncated curve with an interior maximum (R2c, 26_shade_happens) passes, and its voltage at 0 A is documented as not the array's open-circuit voltage. Agree?
5. One current grid per tree and time step (3.3), replacing "per assembly" in the carried-forward note. Agree?
6. Blocking diode: ideal, 0.5 V forward, 1000 V reverse rating, leakage 1e-6 of the curve's top current. Agree?
7. TeraSlate: 24 cells all in series and two bypass diodes over 12 cells each. The data file gives "24 cells, 2 bypass diodes" but not the split. Can you confirm from the module?
8. ADR-003 written when 2a closes and amended when 2b closes, rather than once at the end of 2b?

Answers (2026-12-01). Justin said "finish the entire build" without answering these; the build took the recommended option for each. Review them with `build-v0.1.md` section 9.

1. Default taken: R2 synthetic; measured string deferred to V1.
2. Default taken: 2 % spread.
3. Default taken: version field. Since phase 2b the written version is 1 (adds converters); version 0 is still read.
4. Default taken: raise `ParallelRangeError` only when the maximum power point is on the edge.
5. Default taken: one grid per tree and time step.
6. Default taken: ideal blocking diode, 0.5 V, 1000 V, leakage 1e-6.
7. Still an assumption: TeraSlate bypass groups 12 and 12.
8. Changed: ADR-003 written once, covering 2a and 2b, because both were built together.

## 9. Build report

- Date, model, branch: 2026-12-01, Claude Opus 5.5 in Cowork; branch `phase-2a-topology`.
- What was built: everything in 5.1 and 5.2; all tests in 5.3 (in `tests/topology/test_topology.py`, with the R2 builders in `tests/topology/topology_cases.py`).
- Measured against 3.7: every R2 case within the stated tolerances (module 110.15 W, R2a-u 1321.85 W, R2a-s 1262.72 W, R2b 1130.2 W, R2c 1138.3 W, RC raises, RC-b 4406.0 W, D001 451.0 W).
- Deviations from the brief:
  1. Test helpers are in `topology_cases.py`, not `conftest.py`: two `conftest.py` files in sibling test folders without packages collide on import.
  2. `Topology` warnings use `stacklevel=3` so they point at the caller, not the dataclass `__init__`.
  3. `pyproject.toml` gained a ruff section: ruff 0.17's default rules flag `ValueError` for wrong types (`TRY004`); the project raises `ValueError` for every invalid input, so the rule is ignored.
  4. Phase 2b, built in the same session, added the `Converter` node, `solve_power` and `module_powers`, and changed the topology JSON version to 1 (version 0 is still read). `cell.py` and `curve.py` were changed for speed (`build-v0.1.md` 5.1); results are unchanged to 2e-15 V.
- Checks: `uv run pytest -q` 88 passed (whole repo at the end of the build); ruff clean. Not run on the Mac.
- Questions back to planning: section 8, items 1 to 7 are defaults to confirm.
