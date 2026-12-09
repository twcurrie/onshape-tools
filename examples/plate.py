"""A plate with a hole, driven by Onshape variables. Run from this folder:

    ONSHAPE_ENV_FILE=../.env python plate.py --plan
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from onshape_tools import Q, Sketch, plane_query, run  # noqa: E402

W, D, T, HOLE = 40, 30, 4, 6


def build(b):
    for name, v in (("W", W), ("D", D), ("T", T), ("HOLE", HOLE)):
        b.variable(name, v)
    sk = Sketch("Plate sketch", plane_query("Top"))
    sk.rect(0, 0, W, D, "0 mm", "0 mm", "#W", "#D")
    sk.circle(0, 0, HOLE, "0 mm", "0 mm", "#HOLE")
    b.add(sk.feature())
    b.extrude("Plate", "Plate sketch", "#T")


if __name__ == "__main__":
    run(build, Path(__file__).parent, "Plate example")
