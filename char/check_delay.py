"""The delay cells in every corner: each one's delay into one inverter, and how it
follows the logic it stands in for. A timing canary is a chain of delay cells set a
little longer than the chip's slowest path, so what counts is the ratio of a delay
cell to ordinary gates (here the FO4 inverter delay) staying the same from corner to
corner; BAND is how far it may move from its typical value.

Usage: python3 -m char.check_delay [node]   -> results/delay_cells_<node>.json
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

from char import spice  # noqa: E402

CELLS = ("DLY_X1", "DLY_X2", "DLY_X4")
BAND = 0.15


def delay(node_name, cell, corner):
    """Rising and falling delay (s) of a delay cell driven by an inverter, into an inverter.
    The run starts with every node at 0 V (cold, ngspice finds no operating point for
    this many series stacks) and the second edge each way is measured."""
    c = common.corner(node_name, corner)
    vdd, half = c["vdd"], c["vdd"] / 2
    lines = [f".option temp={c['temp']}", f".include {spice.models(node_name, corner)}",
             f".include {spice.cells(node_name)}", f"VDD vdd 0 {vdd}",
             f"VIN in 0 PULSE({vdd} 0 50p 5p 5p 1495p 3000p)",
             "X0 in a vdd 0 INV_X1", f"X1 a x vdd 0 {cell}", "X2 x y vdd 0 INV_X1"]
    control = "\n".join(["tran 0.1p 6200p uic",
                         f"meas tran tr trig v(a) val={half} rise=2 targ v(x) val={half} rise=2",
                         f"meas tran tf trig v(a) val={half} fall=2 targ v(x) val={half} fall=2",
                         "print tr tf"])
    m, log = spice.run("\n".join(lines), control)
    if "tr" not in m:
        raise RuntimeError(f"{cell} {corner}:\n{log[-1500:]}")
    return m["tr"], m["tf"]


def check(node_name="7nm"):
    corners = common.corners()
    jobs = [(cell, c) for cell in CELLS for c in corners]
    with ThreadPoolExecutor(6) as pool:
        got = dict(zip(jobs, pool.map(lambda j: delay(node_name, *j), jobs)))
        fo4 = dict(zip(corners, pool.map(lambda c: spice.fo4(node_name, corner=c)["delay_s"], corners)))
    out, ok = {"fo4_ps": {c: fo4[c] * 1e12 for c in corners}, "cells": {}, "band": BAND}, True
    for cell in CELLS:
        row = {}
        for c in corners:
            tr, tf = got[cell, c]
            row[c] = {"rise_ps": tr * 1e12, "fall_ps": tf * 1e12, "delay_ps": (tr + tf) * 5e11,
                      "fo4": (tr + tf) / 2 / fo4[c]}
        for c in corners:
            row[c]["ratio_to_tt"] = row[c]["fo4"] / row["tt"]["fo4"]
            ok &= abs(row[c]["ratio_to_tt"] - 1) <= BAND
        out["cells"][cell] = row
        print(cell, "  ".join(f"{c} {row[c]['delay_ps']:.1f} ps = {row[c]['fo4']:.1f} FO4 ({row[c]['ratio_to_tt']:.3f} of tt's)"
                              for c in corners))
    for c in corners:
        d = [out["cells"][cell][c]["delay_ps"] for cell in CELLS]
        ok &= d[0] < d[1] < d[2]
    out["ok"] = bool(ok)
    (common.RESULTS / f"delay_cells_{node_name}.json").write_text(json.dumps(out, indent=1) + "\n")
    print("DELAY CELLS OK" if ok else "DELAY CELLS FAILED")
    return ok


if __name__ == "__main__":
    sys.exit(0 if check(*sys.argv[1:2]) else 1)
