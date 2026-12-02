# Example: Zurich street canyon

A whole CACTUS scenario: a 5-storey block facing south onto a 15 m street, a 7-storey block across the street, balconies on the facade, PV in the facade spandrels and on the roof. Three wirings are compared, each with and without shading: one central inverter, one MPPT input per string, and an optimiser on every module. See `scenario.py` for the geometry and assumptions.

```
uv run python examples/zurich_street/scenario.py OUT
uv run python examples/zurich_street/run.py OUT --weather zrh.epw --radiance-bin /usr/local/radiance/bin --quick
uv run python examples/zurich_street/run.py OUT --weather zrh.epw --radiance-bin /usr/local/radiance/bin
uv run python examples/zurich_street/run.py OUT --weather zrh.epw --carbon CH2023_grid_emissions.csv
uv run --extra report python examples/zurich_street/report.py OUT
```

`--quick` runs Radiance with one ambient bounce to check the scene; drop it for the full run (five bounces). Add `--processes N` to let Radiance use N cores and `--workers N` for the electrical solve. `--sun-method dds` uses DDS sun coefficients instead of the traced sun (ADR-007). The Radiance results in `OUT/radiance/` are reused by later runs. In Rhino 8, `draw_rhino.draw(doc, "OUT/geometry.json", "OUT/modules.json")` draws the scene and colours each module by its annual energy.

`report.py` writes `OUT/report.pdf`, the standard report (`cactus report`), with the central inverter as the main run and the other five runs compared; `--main string` or `--main optimisers` picks another main run. The PDF is not committed. With `--carbon` (an hourly, monthly or annual grid intensity in gCO2e/kWh, e.g. the Electricity Maps export `CH2023_grid_emissions.csv` from `26_shade_happens`, not committed) the report adds a second page with carbon payback and shading-loss maps.

Results: `results.md`.
