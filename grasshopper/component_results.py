"""CACTUS Results (Grasshopper Python 3 script component, Rhino 8).

Inputs: folder, results_path, names (module names, for the output order)
Outputs: energy_kwh (total), specific_yield, module_kwh (list, ideal per module), summary
"""

import json
import sys

if folder not in sys.path:
    sys.path.append(folder)
import cactus_gh

energy_kwh = specific_yield = module_kwh = summary = None
if results_path:  # empty until CACTUS Run has finished
    s, module_kwh = cactus_gh.read_results(
        str(results_path), [str(n) for n in names] if names else None
    )
    energy_kwh = s["energy_kwh"]
    specific_yield = s["specific_yield_kwh_per_kwp"]
    summary = json.dumps(s, indent=1)
