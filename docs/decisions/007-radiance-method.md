# ADR-007: Radiance method: two-phase DDS with a traced sun
**Date:** 2026-12-01
**Status:** Accepted

## Context
The v0.1 runner (`build-v0.1.md` section 7) split the work into a sky-only diffuse pass and a direct pass with `rfluxmtx -ab 0` against an MF:6 glow sky. The first real run (Zurich street example, 2026-12-01) returned exactly zero direct irradiance: with point sensors (`-I+`) a `glow` sky reaches a sensor only through ambient samples, so `-ab 0` counts nothing. `-ab 0` is right only for a surface sender (the daylight matrix in the 3- and 5-phase methods). The sky-only diffuse pass also dropped sunlight reflected from context.

IPV_Workbench used the two-phase DDS (Bourgeois, Reinhart and Ward 2008; Subramaniam, appendix B.2): total = C_dc S - C_dcd S_d + C_sun S_sun, with the C_dcd pass forced to `-ab 1`.

Measured on the Zurich street example (3456 cells, 8760 h, Mac, `.local/zurich_street/probe/`):

| Direct sun | Time | Roof kWh/m2a | Facade F1 | Notes |
|---|---|---|---|---|
| MF:6 patch sky, `-ab 1 -ad 4096` | 48 s | 826 | 193 | hourly noise per cell (0 instead of 62 W/m2, 490 instead of 469) |
| DDS sun coefficients, 5185 suns | 64 s | 825.9 | 194.7 | sun moved to the nearest patch centre |
| Traced visibility, one ray per cell and hour | 3.5 s | 832.9 | 196.7 | roof cell equals DNI x cos hour by hour when open |

Between DDS sun and traced sun: per-cell annual difference 4 to 7 kWh/m2 on average (17 at most); 1.6 % of lit cell-hours change between lit and shaded (shadow edges); on the open roof DDS is 1.5 % below DNI x cos and the trace 0.7 % (the 0.7 % is real winter shading from the neighbour). Energy of three wirings differs by 0.4 to 0.7 %; the gains of string MPPT (+3.2 / +3.1 %) and optimisers (+7.6 / +7.9 %) over a central inverter agree within 0.3 points.

## Decision
- Keep the two-phase DDS structure. `diffuse` = C_dc S - C_dcd S_d (all sky light and all reflections, sun included); `direct` = the sun term. They are returned separately because angular loss is applied to each.
- C_dc: `rfluxmtx -ab 5` on the scene, MF:1, full sky (`gendaymtx -m 1`). C_dcd: `-ab 1` on the black scene, sun-only sky. Settings reject `-ab 0` for C_dcd.
- Sun term, `sun_method`:
  - `trace` (default for opaque scenes): DNI x cos(angle of incidence) x visibility, with visibility from `rtrace -ab 0` on the black scene under a uniform glow sky, towards the pvlib sun position (the one used for angular loss).
  - `dds`: 5185 `light` suns with `rcontrib`, times `gendaymtx -5 0.533 -d -m 6`.
  - `auto` (default): `dds` if a scene file has a transmitting material (glass, dielectric, trans, BSDF ...) or a `!` command that cannot be inspected; otherwise `trace`. Asking for `trace` with such a scene raises.
- Negative diffuse values (noise in the subtraction) are set to 0; their number and energy are written to `radiance.json` with the method and timings.
- Intermediate matrices are binary float.

## Consequences
The direct step is about 18 times faster and needs no matrix with 5185 columns per cell, so it scales to large grids (estimated 45 s against 15 min and 3 GB at 50,000 cells). The diffuse passes then dominate; computing diffuse on a coarser grid than direct is a later plan. Both sun methods use one sun position per hour, which is a larger error than the DDS patch binning, so neither is preferred on accuracy for opaque scenes. A future check on a larger case (R3 full year) should repeat the comparison.

Rejected alternatives: patch-sky direct with `-ab 1` (per-cell hourly noise reads as electrical mismatch); DDS sun as the only method (slow and binned for no gain on opaque scenes); traced sun for every scene (cannot weight glass, `trans` or BSDF materials).
