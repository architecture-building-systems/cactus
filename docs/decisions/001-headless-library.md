# ADR-001: A headless library with file contracts; Grasshopper as the first front end
**Date:** 2026-12-01
**Status:** Accepted

## Context
IPV_Workbench mixed Grasshopper definitions and Python, exchanged state as a pickle and could not be tested or run without Rhino. Justin's priorities for CACTUS (2026-12-01): a design tool for students first, a research instrument second, a design-space explorer third. Students use Rhino 8, whose Grasshopper runs CPython 3.9; CACTUS needs Python 3.13.

## Decision
CACTUS is a Python library with a command line (`cactus`). Front ends exchange files with it: the layout file (`cactus-layout`) in, the results file (`cactus-results`) out. Nothing in the library imports Rhino. Grasshopper components (`grasshopper/`) use only the standard library: they write the layout, run `uv run --project <cactus> cactus run`, and read the results. A Rhino-free panelizer covers flat rectangular surfaces.

## Consequences
The core is testable and runs in batch; students keep Rhino; dropping Rhino later needs only a new front end. A run from Grasshopper starts a separate process, so feedback takes seconds, not milliseconds.

Rejected alternatives: a custom design GUI first (rebuilds 3D authoring, most work for least research value); importing CACTUS inside Grasshopper (Python 3.9 in Rhino 8); Grasshopper-only (untestable, tied to Rhino).
