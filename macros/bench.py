"""Shared by the macros: a netlist of library cells, ngspice at a condition, and the
conditions every macro is simulated at.

A condition is a process corner with its supply and temperature (assumptions.yaml), or
the typical process at its supply, cold and hot. The models' temperature dependence was
fitted from -40 to 100 C; 125 C is beyond that, an extrapolation.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import common  # noqa: E402

from char import spice  # noqa: E402

NODE = "7nm"
OUT = Path(__file__).resolve().parent / NODE
JOBS = int(__import__("os").environ.get("MACRO_JOBS", 8))
CONDITIONS = {"tt": ("tt", None), "ss": ("ss", None), "ff": ("ff", None), "tt_n40c": ("tt", -40), "tt_125c": ("tt", 125)}
CORNERS = ("tt", "ss", "ff")


def condition(name, temp=None, vdd=None):
    corner, t = CONDITIONS.get(name, (name, None))
    c = common.corner(NODE, corner)
    t = temp if temp is not None else t if t is not None else c["temp"]
    return {"name": name, "corner": corner, "vdd": vdd or c["vdd"], "temp": t}


def head(cond, supply=True):
    lines = [f".option temp={cond['temp']}", f".include {spice.models(NODE, cond['corner'])}",
             f".include {spice.cells(NODE)}"]
    return lines + ([f"VDD vdd 0 {cond['vdd']}"] if supply else [])


class Net:
    """Library cells wired by net name: add("NAND2_X1", A="en", B="fb", Y="n0").
    VDD is the net `supply`, VSS is 0."""

    def __init__(self, supply="vdd"):
        self.lines, self.cells, self.supply = [], {}, supply
        self.ports = spice.ports(NODE)

    def add(self, cell, **pins):
        n = sum(self.cells.values()) + 1
        self.cells[cell] = self.cells.get(cell, 0) + 1
        nets = [self.supply if p == "VDD" else "0" if p == "VSS" else pins[p] for p in self.ports[cell]]
        self.lines.append(f"X{n} {' '.join(nets)} {cell}")

    def chain(self, cell, a, y, count, tag):
        """`count` buffers or delay cells in a row from a to y."""
        at = a
        for i in range(count):
            nxt = y if i == count - 1 else f"{tag}{i + 1}"
            self.add(cell, A=at, X=nxt)
            at = nxt

    def area(self):
        layout = json.loads((common.ROOT / "cells" / NODE / "layout.json").read_text())
        return sum(layout[c]["area_um2"] * k for c, k in self.cells.items())

    def devices(self):
        table = json.loads((common.ROOT / "cells" / NODE / "cells.json").read_text())
        return sum(table[c]["devices"] * k for c, k in self.cells.items())


def run(lines, control):
    m, log = spice.run("\n".join(lines), "\n".join(control))
    return m, log


def wave(lines, control, signals):
    """Run a deck and return its waveforms: an array with the time in column 0 and each
    of `signals` after it."""
    import tempfile

    import numpy as np
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "wave.txt"
        # only these are kept while it runs: with every node of a long run ngspice takes gigabytes
        m, log = run(lines, [f"save {' '.join(signals)}", *control, "set wr_singlescale", f"wrdata {out} {' '.join(signals)}"])
        if not out.exists():
            raise RuntimeError(log[-2000:])
        return np.loadtxt(out), m


def crossings(t, v, level, rising=True):
    """Times at which v crosses `level` (one way), between samples by a straight line."""
    import numpy as np
    above = v > level
    at = np.nonzero(~above[:-1] & above[1:] if rising else above[:-1] & ~above[1:])[0]
    return t[at] + (level - v[at]) * (t[at + 1] - t[at]) / (v[at + 1] - v[at])


def each(fn, jobs, workers=JOBS):
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(fn, jobs))


def save(name, data):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.json"
    path.write_text(json.dumps(data, indent=1) + "\n")
    return path


def load(name):
    return json.loads((OUT / f"{name}.json").read_text())
