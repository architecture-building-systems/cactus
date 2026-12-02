# ADR-005: The layout and results files are the contract with front ends
**Date:** 2026-12-01
**Status:** Accepted

## Context
Front ends (Grasshopper, the panelizer, later others) must hand CACTUS geometry and wiring, and get results back, without importing it (ADR-001). The Workbench used a pickle.

## Decision
- Layout: JSON, `{"format": "cactus-layout", "version": 1, "site", "topology", "modules", "module_specs"}`. Cell centres per module in the order of the module type's `Cells` leaves; one normal per module or per cell. Module types inline or as `{"name", "library"}` references to built-in types. Strict decoding: unknown keys, wrong versions and mismatched geometry raise.
- Results: JSON, `{"format": "cactus-results", "version": 1, "cactus_version", "summary", "components", "converters", "modules", "warnings"}`, plus `hourly.csv`.
- A change to either format changes both sides in one piece of work and bumps the version.

## Consequences
Grasshopper writes plain JSON with the standard library. A 2000-module facade is a few MB of text. Every result records the CACTUS version.

Rejected alternatives: pickle (unsafe, Python-only); HDF5 or Parquet (not writable from Rhino's Python without packages); separate files for geometry and topology (two homes for module names).
