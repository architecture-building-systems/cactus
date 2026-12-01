"""CACTUS Run (Grasshopper Python 3 script component, Rhino 8).

Inputs:
    folder, cactus_project (path to the cactus repo), layout_path, weather (EPW),
    out_dir, mode ("unshaded" or "sensors"), every_day (int), sensors, direct,
    diffuse (for mode "sensors"), run (bool button)
Outputs:
    results_path, log
Runs `uv run --project <cactus_project> cactus run ...`; needs uv on PATH.
"""

import os
import sys

if folder not in sys.path:
    sys.path.append(folder)
import cactus_gh

results_path, log = None, "set run to True"
if run and not layout_path:
    log = "no layout_path yet: check the CACTUS Layout component"
elif run:
    cmd = cactus_gh.run_command(
        str(cactus_project),
        str(layout_path),
        str(weather),
        str(out_dir),
        str(mode or "unshaded"),
        int(every_day or 1),
        sensors,
        direct,
        diffuse,
    )
    code, log = cactus_gh.run(cmd)
    if code == 0:
        results_path = os.path.join(str(out_dir), "results.json")
