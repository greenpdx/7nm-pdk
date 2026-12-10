"""Every cell of the library simulated in ngspice and checked against what it should
do: each logic cell at every combination of its inputs; the latch, the flip-flops
and the clock gate through sequences that open, hold, clock and reset them.
(ptm22's tools/check_cells.py, with the BSIM-CMG models.)

Usage: python3 -m char.check_cells [node] [cell ...]
"""
import itertools
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

from char import spice  # noqa: E402

SLOT = 250   # ps per step: the slowest cell, DLY_X4, takes 90
EDGE = 5     # ps


def pwl(values, vdd):
    points, level = [], None
    for at, value in enumerate(values):
        v = vdd if value else 0.0
        t = at * SLOT
        if level is None:
            points.append(f"0p {v}")
        elif v != level:
            points += [f"{t}p {level}", f"{t + EDGE}p {v}"]
        level = v
    return "pwl(" + " ".join(points) + ")"


def simulate(node_name, name, cell, wave, probes):
    nd = common.node(node_name)
    vdd = nd["vdd"]
    slots = len(next(iter(wave.values()))) if wave else 1
    ports = spice.ports(node_name)[name]
    lines = [f".include {spice.models(node_name)}", f".include {spice.cells(node_name)}",
             f"vdd VDD 0 {vdd}", "vss VSS 0 0"]
    lines += [f"v{p} {p} 0 {pwl(wave[p], vdd)}" for p in cell["inputs"]]
    # a load of four inverter inputs
    lines += [f"c{p} {p} 0 0.25f" for p in cell["outputs"]]
    lines.append(f"x0 {' '.join(ports)} {name}")
    control = [f"tran 0.1p {slots * SLOT}p"]
    control += [f"meas tran p{at} find v({pin}) at={t}p" for at, (pin, t) in enumerate(probes)]
    control.append("print " + " ".join(f"p{at}" for at in range(len(probes))))
    got, log = spice.run("\n".join(lines), "\n".join(control))
    return {probes[int(k[1:])]: v for k, v in got.items() if k[0] == "p" and k[1:].isdigit()}, vdd


def level(volts, vdd):
    return 1 if volts > 0.8 * vdd else 0 if volts < 0.2 * vdd else None


def sequence(node_name, name, cell, steps, checks):
    wave = {p: [s[p] for s in steps] for p in cell["inputs"]}
    probes = [(pin, (slot + 1) * SLOT - 10) for slot, pin, _ in checks]
    got, vdd = simulate(node_name, name, cell, wave, probes)
    wrong = []
    for slot, pin, want in checks:
        v = got.get((pin, (slot + 1) * SLOT - 10))
        if v is None or level(v, vdd) != want:
            wrong.append(f"slot {slot} {pin}: want {want}, got {v}")
    return len(checks), wrong


def comb(node_name, name, cell):
    inputs, outputs = cell["inputs"], cell["outputs"]
    cases = list(itertools.product([0, 1], repeat=len(inputs))) or [()]
    steps = [dict(zip(inputs, case)) for case in cases]
    checks = [(n, pin, int(bool(eval(cell["function"][pin], {}, dict(steps[n])))))
              for n in range(len(cases)) for pin in outputs]
    if not inputs:                                   # ties: nothing to drive
        got, vdd = simulate(node_name, name, cell, {}, [(p, SLOT - 10) for p in outputs])
        wrong = [f"{p}: got {got.get((p, SLOT - 10))}" for _, p, want in checks
                 if level(got.get((p, SLOT - 10), -1), vdd) != want]
        return len(checks), wrong
    return sequence(node_name, name, cell, steps, checks)


def latch(node_name, name, cell):
    s = [{"D": 1, "GATE": 1}, {"D": 1, "GATE": 0}, {"D": 0, "GATE": 0},
         {"D": 0, "GATE": 1}, {"D": 0, "GATE": 0}, {"D": 1, "GATE": 0}]
    return sequence(node_name, name, cell, s, [(0, "Q", 1), (2, "Q", 1), (3, "Q", 0), (5, "Q", 0)])


def flop(node_name, name, cell):
    reset = "RESET_B" in cell["inputs"]
    steps, checks = [], []

    def step(d, clk, rb=1, want=None):
        steps.append({"D": d, "CLK": clk, **({"RESET_B": rb} if reset else {})})
        if want is not None:
            checks.append((len(steps) - 1, "Q", want))

    step(1, 0)
    step(1, 1, want=1)
    step(0, 1, want=1)
    step(0, 0, want=1)
    step(0, 1, want=0)
    step(1, 0, want=0)
    step(1, 1, want=1)
    if reset:
        step(1, 1, rb=0, want=0)
        step(1, 0, rb=0, want=0)
        step(1, 1, rb=0, want=0)
        step(1, 0, rb=1, want=0)
        step(1, 1, rb=1, want=1)
    return sequence(node_name, name, cell, steps, checks)


def clockgate(node_name, name, cell):
    s, checks = [], []

    def step(clk, gate, want):
        s.append({"CLK": clk, "GATE": gate})
        checks.append((len(s) - 1, "GCLK", want))

    step(0, 1, 0)
    step(1, 1, 1)
    step(0, 1, 0)
    step(0, 0, 0)
    step(1, 0, 0)
    step(1, 1, 0)
    step(0, 1, 0)
    step(1, 1, 1)
    return sequence(node_name, name, cell, s, checks)


def main():
    node_name = sys.argv[1] if len(sys.argv) > 1 else "7nm"
    only = sys.argv[2:]
    cells = json.loads((common.ROOT / "cells" / node_name / "cells.json").read_text())
    todo = [(n, c) for n, c in cells.items() if c["kind"] != "physical" and (not only or n in only)]
    tests = {"comb": comb, "latch": latch, "flop": flop, "clockgate": clockgate}
    with ThreadPoolExecutor(12) as pool:
        results = list(pool.map(lambda nc: (nc, tests[nc[1]["kind"]](node_name, *nc)), todo))
    total, failed = 0, []
    for (name, cell), (count, wrong) in results:
        total += count
        print(f"{name:12} {cell['kind']:9} {count:3} checks  {'ok' if not wrong else f'FAILED ({len(wrong)})'}")
        for line in wrong[:4]:
            print(f"    {line}")
        if wrong:
            failed.append(name)
    print(f"\n{node_name}: {total} checks over {len(todo)} cells; {len(failed)} failed"
          f"{': ' + ', '.join(failed) if failed else ''}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
