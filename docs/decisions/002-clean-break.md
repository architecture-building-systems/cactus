# ADR-002: Clean break from IPV_Workbench
**Date:** 2026-12-01 (decision taken by Justin 2026-11-10)
**Status:** Accepted

## Context
The 2026-11-10 review found errors in the Workbench that change results: cells could not reach reverse bias, bypass clipping was applied to summed voltages, cell temperature was capped at 40 degC, solar position was computed in UTC. Published results used it.

## Decision
CACTUS does not reproduce Workbench numbers and does not copy its code. The Workbench is frozen and archived. Its data (device values, maps, stored Radiance results) may be read, through `cactus.legacy` and scripts, to re-run old cases.

## Consequences
Corrected results differ from published ones; that is expected and documented (R3 in `docs/plans/build-v0.1.md`, section 6). No compatibility layer to maintain.

Rejected alternatives: fixing the Workbench in place (no tests, half the code unreachable); a compatibility mode (would preserve known errors).
