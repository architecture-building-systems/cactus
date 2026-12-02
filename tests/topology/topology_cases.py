"""Fixtures for the topology tests (plan docs/plans/topology.md, 5.3)."""

import numpy as np
import pytest

from cactus.electrical import cell_parameters_from_module
from cactus.topology import Cells, Diode, Module, ModuleType, Parallel, Series, Topology

# 3S TeraSlate 110 Wp (the bipv_heat module). De Soto values fitted to the datasheet in
# bipv-heat-analysis/01_experimental_phase/1_raw_data/single_module_experiments/
# single_module_tests_IV/teraslate_110Wp_data.txt with
# pvlib.ivtools.sdm.fit_desoto(v_mp=13.6, i_mp=8.1, v_oc=16.6, i_sc=8.5,
#     alpha_sc=0.00039*8.5, beta_voc=-0.00244*16.6, cells_in_series=24,
#     EgRef=1.121, dEgdT=-0.0002677, root_kwargs={"method": "lm"}).
TERASLATE = {
    "I_L_ref": 8.502455800737732,
    "I_o_ref": 2.2744778283252505e-12,
    "R_s": 0.14943351594432602,
    "R_sh_ref": 517.2182236166957,
    "a_ref": 0.5734847511914359,
    "alpha_sc": 0.003315,
    "n_series": 24,
    "n_parallel": 1,
}

# IPV_Workbench device D001, module-level values (as tests/electrical/conftest.py).
D001 = {
    "I_L_ref": 11.34299391,
    "I_o_ref": 1.77e-11,
    "R_s": 0.202623823,
    "R_sh_ref": 767.4762928,
    "a_ref": 1.828557411,
    "alpha_sc": 0.00034,
    "n_series": 72,
    "n_parallel": 2,
}

GROUP = Series((Cells(12),), bypass=Diode())
TERASLATE_CIRCUIT = Series((GROUP, GROUP))


def make_teraslate(name="teraslate-110", scale=1.0):
    values = dict(TERASLATE)
    values["I_L_ref"] *= scale
    return ModuleType(name, cell_parameters_from_module(**values), TERASLATE_CIRCUIT)


TS = make_teraslate()


def string_of(names, first, module_type="teraslate-110", n_cells=24, **kw):
    mods = tuple(
        Module(n, module_type, first + n_cells * k) for k, n in enumerate(names)
    )
    return Series(mods, **kw)


def r2a():
    return Topology((TS,), string_of([f"M{k:02d}" for k in range(1, 13)], 0))


def r2bc(blocked):
    kw = {"blocking": Diode()} if blocked else {}
    a = string_of([f"A{k:02d}" for k in range(1, 8)], 0, **kw)
    b = string_of([f"B{k:02d}" for k in range(1, 6)], 168, **kw)
    return Topology((TS,), Parallel((a, b)))


def rc(blocked):
    strings = [string_of([f"S{s}M{k}" for k in range(5)], 120 * s) for s in range(8)]
    kw = {"blocking": Diode()} if blocked else {}
    strings.append(string_of(["D0", "D1"], 960, **kw))
    return Topology((TS,), Parallel(tuple(strings)))


def d001_physical():
    half = Series((Parallel((Cells(24), Cells(24))),), bypass=Diode())
    mt = ModuleType(
        "d001", cell_parameters_from_module(**D001), Series((half, half, half))
    )
    return Topology((mt,), Module("D", "d001", 0))


def uniform(n):
    return np.full(n, 1000.0)


def shaded(n):
    g = uniform(n)
    g[:12] = 200.0
    return g


@pytest.fixture
def teraslate():
    return TS
