# ADR-006: Cell conditions and time steps
**Date:** 2026-12-01
**Status:** Accepted (defaults in `docs/plans/build-v0.1.md` section 9 confirmed by Justin 2026-12-01)

## Context
Phase 4 turns weather and irradiance into per-cell, per-hour irradiance and temperature, and solves every hour. The Workbench computed solar position in UTC, capped temperatures at 40 degC through a lookup table, and mapped cells to the nearest sensor without checking the distance.

## Decision
- Weather from EPW with the file's fixed UTC offset on every timestamp, at mid-hour (invariant 5).
- Irradiance from stored sensor results (nearest sensor, with a maximum distance that raises), from `cactus.radiance` at the cell points, or unshaded from the weather file alone.
- Martin-Ruiz angular loss: direct at the sun's angle on each cell's normal; diffuse with the isotropic sky factor for the cell's tilt.
- Ross cell temperature from NOCT; no lookup tables, so no temperature range to clamp (invariant 6).
- Every lit hour is one `solve_power`; runs may sample whole days and scale to a year. Processes are spawned, not forked.

## Consequences
Fast enough for design feedback on facades of tens of modules (about a minute a year); a 6000-cell facade takes about 15 minutes a year per core. Wind and thermal mass are ignored.

Rejected alternatives: a precomputed curve library (interpolation error, range limits); sampling every Nth hour (aliases with the day); Faiman or Sandia temperature models (need parameters the device table does not have).
