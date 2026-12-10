"""ngspice with the BSIM-CMG OSDI model loaded, and the FO4 testbench.

FO4: inverters in parallel stages 1, 4, 16, 64 (equivalent by symmetry to a tree
in which every inverter drives four). Stage 2 is measured: its input slew comes
from a real inverter and its load is four real inverters, themselves loaded.
Stage 2 has its own supply, so its energy per cycle includes the load it charges
and its short-circuit current. Cin is the charge into the stage-2 inputs while
they rise, over VDD.
"""
import os
import re
import subprocess
import tempfile
from pathlib import Path

import common

OSDI = common.ROOT / "models" / "osdi" / "bsimcmg.osdi"
# 100 TOhm from every node to ground. Cold, an off device passes a few pA, less than
# ngspice needs to find where the nodes between off devices sit, and a run then starts
# from nonsense or not at all (seen at -40 C in any cell with a series stack). The shunt
# passes 7 fA a node, under a thousandth of a cell's leakage.
SHUNT = ".option rshunt=1e14"
# One thread a run: ngspice starts eight for the model's code, which spin while they wait and
# gain nothing on circuits this small; the stages run many ngspice at once instead.
ENV = {**os.environ, "OMP_NUM_THREADS": "1", "OMP_WAIT_POLICY": "passive", "OMP_THREAD_LIMIT": "1"}


def models(node_name, corner="tt"):
    return common.ROOT / "models" / (f"bsimcmg_{node_name}.lib" if corner == "tt" else f"bsimcmg_{node_name}_{corner}.lib")


def cells(node_name):
    return common.ROOT / "cells" / node_name / "cells.spice"


def run(body, control):
    """Run a deck; returns {name: value} from 'name = value' lines."""
    with tempfile.TemporaryDirectory() as tmp:
        cir = Path(tmp) / "deck.cir"
        cir.write_text(f"* deck\n{SHUNT}\n{body}\n.control\nset num_threads=1\npre_osdi {OSDI}\n{control}\nquit\n.endc\n.end\n")
        done = subprocess.run(["ngspice", "-b", str(cir)], capture_output=True, text=True, timeout=7200, env=ENV)
    out = {}
    for m in re.finditer(r"^\s*(\w+)\s*=\s*([-+0-9.eE]+)", done.stdout, re.M):
        out[m.group(1).lower()] = float(m.group(2))
    return out, done.stdout + done.stderr


PORTS = {"INV_X1": ["A", "Y", "VDD", "VSS"], "NAND4_X1": ["A", "B", "C", "D", "Y", "VDD", "VSS"],
         "DFF_X1": ["CLK", "D", "Q", "VDD", "VSS"]}


def ports(node_name, cells_path=None):
    """Every cell's port order, from its .subckt line."""
    text = Path(cells_path or cells(node_name)).read_text()
    return {m.group(1): m.group(2).split() for m in re.finditer(r"^\.subckt (\S+) ([^\n]*)$", text, re.M)}


def instance(name, cell, pin, a, y, supply):
    """An inverting gate switched through `pin`; its other inputs tied high."""
    nets = {"Y": y, "VDD": supply, "VSS": "0", pin: a}
    return f"{name} {' '.join(nets.get(p, 'vdd') for p in PORTS[cell])} {cell}"


def fo4(node_name, cell="INV_X1", temp=25, pin="A", cells_path=None, corner=None):
    """FO4 of an inverting gate: every gate drives four copies of itself through `pin`.
    With a corner: its models, supply and temperature."""
    nd = common.node(node_name)
    vdd = nd["vdd"]
    if corner:
        c = common.corner(node_name, corner)
        vdd, temp = c["vdd"], c["temp"]
    half, lo, hi = vdd / 2, 0.2 * vdd, 0.8 * vdd
    lines = [f".option temp={temp}", f".include {models(node_name, corner or 'tt')}",
             f".include {cells_path or cells(node_name)}",
             f"VDD vdd 0 {vdd}", f"VDD2 vdd2 0 {vdd}",
             f"VIN in 0 PWL(0 0 20p 0 25p {vdd} 220p {vdd} 225p 0)",
             instance("X1", cell, pin, "in", "n1", "vdd"), "VM1 n1 n1b 0"]
    lines += [instance(f"X2_{i}", cell, pin, "n1b", "n2", "vdd2") for i in range(4)]
    lines += [instance(f"X3_{i}", cell, pin, "n2", "n3", "vdd") for i in range(16)]
    lines += [instance(f"X4_{i}", cell, pin, "n3", "n4", "vdd") for i in range(64)]
    control = "\n".join([
        "tran 0.02p 420p",
        f"meas tran tphl trig v(n1) val={half} rise=1 targ v(n2) val={half} fall=1",
        f"meas tran tplh trig v(n1) val={half} fall=1 targ v(n2) val={half} rise=1",
        f"meas tran tf trig v(n2) val={hi} fall=1 targ v(n2) val={lo} fall=1",
        f"meas tran tr trig v(n2) val={lo} rise=1 targ v(n2) val={hi} rise=1",
        "meas tran qin integ i(vm1) from=15p to=210p",
        "meas tran qdd integ i(vdd2) from=10p to=410p",
        "print tphl tplh tf tr qin qdd",
    ])
    m, log = run("\n".join(lines), control)
    if "tphl" not in m:
        raise RuntimeError("FO4 deck failed:\n" + log[-2000:])
    delay = (m["tphl"] + m["tplh"]) / 2
    energy_cycle = -m["qdd"] * vdd / 4                      # J per inverter per full cycle
    return {
        "delay_s": delay, "tphl_s": m["tphl"], "tplh_s": m["tplh"],
        "slew_s": (m["tf"] + m["tr"]) / 2, "cin_f": abs(m["qin"]) / vdd / 4,
        "energy_per_transition_j": energy_cycle / 2,
        "edp_js": energy_cycle / 2 * delay,
    }
