# Grasshopper components

Rhino 8 runs Python 3.9 inside Grasshopper; CACTUS needs Python 3.13. The components therefore do not import CACTUS. They write a layout file, run CACTUS as a separate program through uv, and read its results file. The file formats are the contract (`AGENTS.md`, Contracts).

| File | Component | Does |
|---|---|---|
| `cactus_gh.py` | (shared) | builds the layout and topology documents, the command line, reads results; standard library only, tested in `tests/test_grasshopper.py` |
| `component_layout.py` | CACTUS Layout | module names, cell points (one branch per module, in circuit order), normals, module type, wiring, string ids -> `layout.json` |
| `component_run.py` | CACTUS Run | `uv run --project <cactus repo> cactus run ...` -> `results.json` |
| `component_results.py` | CACTUS Results | per-module and total energy for colouring and charts |

Set up: install uv, clone cactus, run `uv sync` in it once. In Grasshopper, place a Python 3 script component per file, paste the file's contents, add the inputs and outputs listed in its docstring, and set `folder` to this folder's path.

Cell order: cells of a module are listed in the order of its module type's circuit. For the built-in types made with `bypass_circuit`, consecutive cells form the bypass groups; with cells numbered column by column (left to right, bottom to top in each column, as `cactus.panelizer` does) each bypass group is a set of whole columns.

Tested in Rhino 8 for macOS (Python 3.9.10) on 2026-12-01: the three components on a Grasshopper canvas, fed by a sample facade of 8 modules, wrote the layout, ran CACTUS through uv (`~/.local/bin/uv` must be on Rhino's PATH; it was) and returned 774 kWh/year and 96.7 kWh per module, the same as the command line. Not tested on Windows.

Notes from that test:

- Points reach a script input without a type hint as Guids of document objects. The Layout component converts Guids, Point3d and Vector3d itself, so no type hints are needed.
- Text from a Panel arrives as a string; the components convert `area` and `every_day` themselves.
- Leave "Avoid marshalling" off (the default for a component placed by hand), so that list outputs such as `module_kwh` come out as lists.
