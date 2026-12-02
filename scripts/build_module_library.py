"""Build src/cactus/data/module_library.json (run from the repo root).

Provenance of each entry is printed into the file's "sources" map.
"""

import json
from pathlib import Path

from cactus.devices import (
    library_document,
    module_type_from_datasheet,
    module_type_from_module_values,
)

SOURCES = {
    "teraslate-110": (
        "3S Swiss Solar Solutions TeraSlate size S, 110 Wp, 24 cells, two bypass diodes "
        "(split 12/12 assumed). Fitted with pvlib fit_desoto to the datasheet values in "
        "bipv-heat-analysis/.../single_module_tests_IV/teraslate_110Wp_data.txt: "
        "Vmp 13.6 V, Imp 8.1 A, Voc 16.6 V, Isc 8.5 A, alpha 0.039 %/K, beta -0.244 %/K."
    ),
    "d001-halfcut-144": (
        "IPV_Workbench device D001 (cactus_devices.csv): typical 144 half-cell mono-Si "
        "module, 72 cells in series x 2 in parallel, three bypass diodes."
    ),
    "d022-54": (
        "IPV_Workbench device D022 (cactus_devices.csv): Solarinnova 54-cell mono-Si "
        "module with LG275N9K-G4 cell characteristics, 54 cells in series, three bypass "
        "diodes (diode count assumed)."
    ),
}


def main():
    types = [
        module_type_from_datasheet(
            "teraslate-110",
            13.6,
            8.1,
            16.6,
            8.5,
            0.00039 * 8.5,
            -0.00244 * 16.6,
            n_series=24,
            n_bypass=2,
        ),
        module_type_from_module_values(
            "d001-halfcut-144",
            {
                "I_L_ref": 11.34299391,
                "I_o_ref": 1.77e-11,
                "R_s": 0.202623823,
                "R_sh_ref": 767.4762928,
                "a_ref": 1.828557411,
                "alpha_sc": 0.00034,
            },
            n_series=72,
            n_parallel=2,
            n_bypass=3,
        ),
        module_type_from_module_values(
            "d022-54",
            {
                "I_L_ref": 9.711588,
                "I_o_ref": 1.77e-11,
                "R_s": 0.139058,
                "R_sh_ref": 116.405067,
                "a_ref": 1.396773,
                "alpha_sc": 0.00291,
            },
            n_series=54,
            n_bypass=3,
        ),
    ]
    doc = library_document(types)
    doc["sources"] = SOURCES
    out = Path("src/cactus/data/module_library.json")
    out.write_text(json.dumps(doc, indent=1, allow_nan=False) + "\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
