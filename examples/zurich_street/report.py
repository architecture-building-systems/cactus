"""The standard PDF report for the Zurich street example.

    uv run --extra report python examples/zurich_street/report.py OUT [--main central]

Reads OUT/<wiring>_<shaded|unshaded>/results.json written by ``run.py`` and
OUT/layout_<main>.json, and writes OUT/report.pdf. The main run is the shaded
run of ``--main``; every other run is compared with it. The PDF is build
output and is not committed (Justin, docs/plans/report.md question 5).
"""

import argparse
from pathlib import Path

from cactus.report import make_report

WIRINGS = ("central", "string", "optimisers")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--main", default="central", choices=WIRINGS)
    args = ap.parse_args()
    out = Path(args.out)
    runs = [f"{w}_{s}" for s in ("shaded", "unshaded") for w in WIRINGS]
    main_run = f"{args.main}_shaded"
    compare = {r: out / r / "results.json" for r in runs if r != main_run}
    pdf = make_report(
        out / main_run / "results.json",
        out / f"layout_{args.main}.json",
        out / "report.pdf",
        compare=compare,
        title="Zurich street canyon",
    )
    print(f"wrote {pdf}")


if __name__ == "__main__":
    main()
