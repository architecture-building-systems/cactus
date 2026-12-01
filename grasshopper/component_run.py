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
if run:
    cmd = cactus_gh.run_command(
        cactus_project,
        layout_path,
        weather,
        out_dir,
        mode or "unshaded",
        every_day or 1,
        sensors,
        direct,
        diffuse,
    )
    code, log = cactus_gh.run(cmd)
    if code == 0:
        results_path = os.path.join(out_dir, "results.json")
