"""Stage 4: cell netlists with their RC parasitics, from the models and Stage 2.

Each transistor is the intrinsic BSIM-CMG device (nfet_<n>/pfet_<n> wrappers from
the model file) between internal source/drain nodes, a series resistor on each
side, and the gate-to-contact fringe capacitors on the outer nodes. A side with a
contact gets contact + epi resistance; a side shared inside a series stack has no
contact and gets the epi resistance only. A device `width` times wider (sheet width,
same 3-sheet stack) has width x the sheets' current and fringe, 1/width the resistance.
Wires get M1 capacitance by their length from the layout (cells/layout.py).

Usage: python3 -m cells.netlist [node]   -> cells/<node>/cells.spice
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

from cells import layout, library  # noqa: E402

HERE = Path(__file__).resolve().parent


class Cell:
    def __init__(self, name, pins, nd, par):
        self.name, self.pins, self.nd, self.par = name, pins, nd, par
        self.lines, self.count = [], 0
        self.tag = nd["name"].replace("nm", "")

    def fet(self, kind, d, g, s, bulk, width=1.0, contact_d=True, contact_s=True):
        self.count += 1
        k = f"{kind[0]}{self.count}"
        r = self.par["series_resistance_ohm"][kind]
        gc = self.par["gate_contact"]
        nfin = self.nd["sheets"] * width
        r_d = (r["total"] if contact_d else r["epi"]) / width
        r_s = (r["total"] if contact_s else r["epi"]) / width
        self.lines += [
            f"X{k} {k}_d {g} {k}_s {bulk} {kind[0]}fet_{self.tag} nfin={nfin:.4g}",
            f"R{k}d {d} {k}_d {r_d:.4g}",
            f"R{k}s {s} {k}_s {r_s:.4g}",
            f"C{k}gd {g} {d} {gc['c_gate_drain'] * width:.4g}",
            f"C{k}gs {g} {s} {gc['c_gate_source'] * width:.4g}",
        ]

    def inv(self, a, y, width=1.0):
        self.fet("pmos", y, a, "VDD", "VDD", width)
        self.fet("nmos", y, a, "VSS", "VSS", width)

    def tgate(self, a, b, n_gate, p_gate):
        """Transmission gate between a and b: NMOS gate n_gate, PMOS gate p_gate."""
        self.fet("nmos", b, n_gate, a, "VSS")
        self.fet("pmos", b, p_gate, a, "VDD")

    def wire(self, net, length_nm):
        c = self.par["m1"]["c_per_um"] * length_nm * 1e-3
        self.lines.append(f"Cw_{net} {net} VSS {c:.4g}")

    def text(self):
        return "\n".join([f".subckt {self.name} {' '.join(self.pins)}", *self.lines, ".ends", ""])


def inv_x1(nd, par, wires, sizing):
    c = Cell("INV_X1", ["A", "Y", "VDD", "VSS"], nd, par)
    c.inv("A", "Y")
    for net, length in wires.items():
        c.wire(net, length)
    return c


def nand4_x1(nd, par, wires, sizing):
    """4 parallel PMOS; 4 series NMOS, A next to the output and D next to VSS.
    The NMOS are `nand4_nmos_width` times wider to balance the stack (cells/size_nand4.py)."""
    w = sizing.get("nand4_nmos_width", 1.0)
    c = Cell("NAND4_X1", ["A", "B", "C", "D", "Y", "VDD", "VSS"], nd, par)
    for g in "ABCD":
        c.fet("pmos", "Y", g, "VDD", "VDD")
    c.fet("nmos", "Y", "A", "n1", "VSS", w, contact_s=False)
    c.fet("nmos", "n1", "B", "n2", "VSS", w, contact_d=False, contact_s=False)
    c.fet("nmos", "n2", "C", "n3", "VSS", w, contact_d=False, contact_s=False)
    c.fet("nmos", "n3", "D", "VSS", "VSS", w, contact_d=False)
    for net, length in wires.items():
        c.wire(net, length)
    return c


def dff_x1(nd, par, wires, sizing):
    """Positive-edge master-slave flip-flop, transmission gates, local clock inverters.

    CLK -> ckb -> cki (two local inverters).
    Master, transparent while CLK is low:  D -TG(n=ckb, p=cki)-> m1 -INV-> m2;
        keeper m2 -INV-> m3 -TG(n=cki, p=ckb)-> m1.
    Slave, transparent while CLK is high:  m2 -TG(n=cki, p=ckb)-> s1 -INV-> s2;
        keeper s2 -INV-> s3 -TG(n=ckb, p=cki)-> s1.
    Output: Q = INV(s1), so the storage node never sees the load. 24 transistors.
    """
    c = Cell("DFF_X1", ["CLK", "D", "Q", "VDD", "VSS"], nd, par)
    c.inv("CLK", "ckb")
    c.inv("ckb", "cki")
    c.tgate("D", "m1", "ckb", "cki")
    c.inv("m1", "m2")
    c.inv("m2", "m3")
    c.tgate("m3", "m1", "cki", "ckb")
    c.tgate("m2", "s1", "cki", "ckb")
    c.inv("s1", "s2")
    c.inv("s2", "s3")
    c.tgate("s3", "s1", "ckb", "cki")
    c.inv("s1", "Q")
    for net, length in wires.items():
        c.wire(net, length)
    return c


CELLS = {"INV_X1": inv_x1, "NAND4_X1": nand4_x1, "DFF_X1": dff_x1}
Gen = library.generic(Cell)


def sizing_of(node_name):
    path = HERE / node_name / "sizing.json"
    return json.loads(path.read_text()) if path.exists() else {}


def devices(spec, nd, par):
    """A library cell's devices, without wires (what its layout is sized from)."""
    c = Gen(spec.name, spec.inputs + spec.outputs + ["VDD", "VSS"], nd, par)
    spec.build(c)
    return c


def make(spec, nd, par, sizing):
    """A cell's netlist with its wires; its layout."""
    if spec.name in CELLS:
        geo = layout.cell(spec.name, nd, par, sizing)
        return CELLS[spec.name](nd, par, geo["wires"], sizing), geo
    c = devices(spec, nd, par)
    geo = layout.cell(spec.name, nd, par, sizing, spec=spec, devices=c)
    for net, length in geo["wires"].items():
        c.wire(net, length)
    return c, geo


def build(node_name, names=None, sizing=None, out_path=None):
    nd = common.node(node_name)
    par = json.loads((common.ROOT / "parasitics" / f"{node_name}.json").read_text())
    sizing = sizing_of(node_name) if sizing is None else sizing
    specs = {s.name: s for s in library.specs()}
    cells = {}
    for name in names or specs:
        cells[name], _ = make(specs[name], nd, par, sizing)
    tag = node_name.replace("nm", "")
    head = [f"* {node_name} cells with extracted RC. Exploration only, not a real process.",
            f"* Models: models/bsimcmg_{node_name}.lib (load bsimcmg.osdi first).",
            f".model ndiode_{tag} d (is=1e-18 n=1.0)"]
    out_path = out_path or HERE / node_name / "cells.spice"
    out_path.parent.mkdir(exist_ok=True)
    fresh = out_path.with_suffix(".new")              # replaced in one step: a run may be reading it
    fresh.write_text("\n".join(head) + "\n\n" + "\n".join(c.text() for c in cells.values()))
    fresh.replace(out_path)
    if names is None and out_path == HERE / node_name / "cells.spice":
        table = {s.name: {"ptm22": s.ptm22, "kind": s.kind, "inputs": s.inputs, "outputs": s.outputs,
                          "function": s.function, "devices": sum(1 for line in cells[s.name].lines
                                                                 if line.startswith("X"))}
                 for s in specs.values()}
        (HERE / node_name / "cells.json").write_text(json.dumps(table, indent=1) + "\n")
    return out_path


if __name__ == "__main__":
    print(build(sys.argv[1] if len(sys.argv) > 1 else "7nm"))
