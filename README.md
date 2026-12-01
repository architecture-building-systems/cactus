# CACTUS

Comprehensive Assessment and Computational Toolset for Urban Solar.

CACTUS simulates building-integrated photovoltaic (BIPV) arrays cell by cell: irradiance and temperature on every cell, cell IV curves from a single-diode model with reverse bias, bypass and blocking diodes, strings, parallel connections and converters, and from that the yield of a wiring layout over a year. It is meant for comparing electrical designs on partly shaded facades and roofs, where module-level tools miss most of the mismatch.

It replaces the PhD-era [IPV_Workbench](https://github.com/justinfmccarty/IPV_Workbench), which is frozen. Results differ from the Workbench's on purpose (see `docs/decisions/002-clean-break.md`).

Status: v0.1 in development (Architecture and Building Systems, ETH Zurich). Not yet released.

## Install

Needs [uv](https://docs.astral.sh/uv/) and Python 3.13.

```
git clone https://github.com/architecture-building-systems/cactus.git
cd cactus
uv sync
uv run cactus library
```

Radiance is needed only to compute shading (`cactus run --scene`).

## Use

A layout file describes the modules (cell positions and normals), their module type and the wiring. Grasshopper writes it (`grasshopper/`), or Python:

```python
from cactus.devices import library_module_type
from cactus.layout import write_layout
from cactus.panelizer import ModuleGeometry, Surface, make_layout, modules_for, panelize
from cactus.topology import Topology
from cactus.topology.build import string_inverters, strings

module = library_module_type("teraslate-110")
facade = Surface.vertical("south", origin=(0, 0, 0), azimuth=180, width=6.3, height=3.3)
placed = panelize(facade, ModuleGeometry(width=0.6, height=0.8, rows=6, cols=4))
mods = modules_for(placed, module.name, module.n_cells)
topology = Topology((module,), string_inverters(strings(mods, 10)))
write_layout(
    make_layout(placed, topology, specs={module.name: {"area": 0.48}}), "layout.json"
)
```

Then:

```
uv run cactus check layout.json
uv run cactus run layout.json --weather zurich.epw --out results --unshaded --every-day 7
```

`results/results.json` holds the annual energy, specific yield, the loss against module-level conversion, energy per converter and per module, component counts and any warnings; `results/hourly.csv` the hourly power.

Shading: pass stored Radiance results at sensor points (`--sensors PTS --direct F --diffuse F`) or a Radiance scene (`--scene scene.rad`).

## Develop

See `AGENTS.md` (commands, layout, invariants, contracts) and `docs/plans/README.md` (how work is planned and handed off).

## License

BSD 3-Clause, see `LICENSE`.
