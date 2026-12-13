"""The drawn memory checked: design rules, layout against schematic, and its wires measured.

    python3 -m sram.check [rows bits]      (8 8 by default: sram/cell.py's array)

All of it is KLayout. Magic cannot hold this kit's 0.25 nm grid, so there is no Magic
extraction and no Netgen comparison of a layout drawn here.

Rules. The kit's deck (pdk/drc.py) as it is, and after it the rules of the four layers the
memory adds (assumptions.yaml, sram), each from a number the kit already has:
  LI.W, LI.S       LI's least size and space: M1's
  LI.GATE.S        LI to a gate: the spacer; LI.GATE: never over one
  CA.W, CA.S       a contact's size and space: M1's; CA.LI, CA.M1: on LI, under M1
  CB.W, CB.GATE    a gate contact is as wide as the gate and inside it; CB.M1: under M1; CB.S
  GATE.EXT         a gate reaches past the active area it crosses
  PSEL.CUT         an active area half inside PSEL

Layout against schematic. Transistors are found where a gate crosses an active area: PMOS
inside PSEL, NMOS outside; the width is the active area's along the gate (the sheet width),
the length the gate's. Source and drain connect to LI, LI through CA to M1, a gate through CB
to M1, the metals through their vias. What this does not check: wells and taps. The kit draws
none, so a PMOS's body is taken as VDD and an NMOS's as VSS. The layout is flattened first.

Wires. For every net, from its shapes on M1 to M5, with the kit's own numbers for each layer:
  length      each merged shape's longer side
  capacitance the layer's per um, from the kit's field solver (pdk/rcx_reference.py on the stack
              pdk/package.py gives OpenRCX): a wire among others of its layer a pitch apart, the
              layer under it and the one over it as plates. That is the most a wire can have, and
              all of it is put to ground: the part to the two neighbours is told apart
              (c_couple_ff) but not drawn as a coupling, so no neighbour's edge moves a wire here.
              A wider wire keeps the neighbours' part and has the rest in proportion to its width
              (more than it has: the fringe at its edges does not grow).
  resistance  between the two ends of the net's longest run, of the network its wires and vias
              make: each wire a row of resistors between its vias (the layer's sheet resistance),
              each via the kit's figure (assumptions.yaml, pdk). A line and its strap share the
              current as their vias let them. Nets under a um keep their longest run's own figure.
Not counted: LI and the gates beyond what the transistor's own netlist has (cells/netlist.py's
contact resistance and gate to contact capacitance come with each device when the extracted
netlist is simulated), a contact's own resistance, and a wire's bends (a wire is taken as
straight along its longer side).
"""
import functools
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pdk import drc as kit_drc  # noqa: E402
from sram import cell as C  # noqa: E402

NODE = C.NODE
METALS = ["M1", "M2", "M3", "M4", "M5", "M6", "M7"]       # M6 and M7: the buses between a banked macro's banks
N_CLASS, P_CLASS = f"NFET_{NODE[:-2]}", f"PFET_{NODE[:-2]}"


def metal(name):
    """A metal's width (nm) and sheet resistance (ohm per square), from the pdk's stack."""
    pdk = C.A["pdk"]
    _, _, pitch, width = next(l for l in pdk["layers"] if l[0] == name)
    k = 1 if pitch == "cpp" else pitch
    w = (C.CPP if pitch == "cpp" else pitch * C.MP) * width
    return w, pdk["resistivity_uohm_cm"][k] * 1e-8 / (2 * w * 1e-9)


@functools.lru_cache(None)
def wire_rc():
    """{metal: {"w" nm, "rsq" ohm per square, "c" F per um, "c_couple" F per um of it to the two
    neighbours, "via" ohm of one cut up to the next metal}}: the kit's stack through its solver."""
    from pdk import package, rcx_reference as R
    stack = json.loads(package.rcx_stack(NODE))
    layers, names = stack["layers"], list(stack["layers"])
    factor = {name: f for name, _, _, _, f in package.stack(NODE)}
    out = {}
    for i, name in enumerate(names):
        m = layers[name]
        w, z, t = m["w"], m["z"], m["t"]
        low = layers[names[i - 1]]["z"] + layers[names[i - 1]]["t"] if i else 0.0
        high = layers[names[i + 1]]["z"] if i + 1 < len(names) else None
        boxes = [(2 * w * k - w / 2, 2 * w * k + w / 2, z, z + t) for k in range(-2, 3)]
        small = min([w, t, z - low] + ([high - z - t] if high is not None else []))
        c = R.matrix(boxes, low, high, small / 6) * stack["eps"] * 1e-6
        out[name] = {"w": w, "rsq": m["rsq"], "c": float(c[2, 2]), "c_couple": float(-c[1, 2] - c[3, 2]),
                     "via": C.A["pdk"]["via_resistance_ohm"][factor[name]]}
    return out


def deck():
    """The kit's rule deck with the memory's rules after it."""
    um = lambda v: f"{v / 1000:.5f}"  # noqa: E731
    g = C.SR["gds"]
    sp = C.ND["underlap"]
    rules = [
        ("LI.W", f"LI under {C.MW:g} nm", f"li.width({um(C.MW)})"),
        ("LI.S", f"LI space under {C.MW:g} nm", f"li.space({um(C.MW)})"),
        ("LI.GATE.S", f"LI under {sp} nm from a gate", f"li.separation(gate, {um(sp)})"),
        ("LI.GATE", "LI over a gate", "li.and(gate)"),
        ("CA.W", f"CA under {C.MW:g} nm", f"ca.width({um(C.MW)})"),
        ("CA.S", f"CA space under {C.MW:g} nm", f"ca.space({um(C.MW)})"),
        ("CA.LI", "CA not on LI", "ca.not(li)"),
        ("CA.M1", "CA not under M1", "ca.not(m1)"),
        ("CB.W", f"CB under {C.LG} nm", f"cb.width({um(C.LG)})"),
        ("CB.GATE", "CB not inside a gate", "cb.not(gate)"),
        ("CB.M1", "CB not under M1", "cb.not(m1)"),
        ("CB.S", f"CB space under {C.MW:g} nm", f"cb.space({um(C.MW)})"),
        ("GATE.EXT", f"a gate under {C.EXT:g} nm past the active area it crosses", f"gate.and(active).sized(0.0, {um(C.EXT)}).not(gate)"),
        ("PSEL.CUT", "active area half inside PSEL", "active.interacting(psel).not(psel)"),
    ]
    out = [kit_drc.deck(NODE).rstrip(), "", "# The memory's layers and their rules (sram/check.py)."]
    out += [f"{n.lower()} = input({num}, 0)" for n, num in g.items()]
    out += [f'{ruby}.output("{rule}", "{text}")' for rule, text, ruby in rules]
    return "\n".join(out) + "\n", [r for r, _, _ in rules]


def drc(gds):
    """({rule: count} by the kit's own deck, the same by the deck with the memory's rules)."""
    C.OUT.mkdir(parents=True, exist_ok=True)
    kit = ROOT / f"pdk_{NODE}" / "libs.tech" / "klayout" / f"sub10_{NODE}.drc"
    own = C.OUT / f"sub10_{NODE}_sram.drc"
    own.write_text(deck()[0])
    strip = lambda d: {k: v for k, v in d.items() if k != "cells"}  # noqa: E731
    return strip(kit_drc.run(kit, gds)), strip(kit_drc.run(own, gds))


def wrong_rules():
    """{rule: [(layer, x0, y0, x1, y1)]}: for each of the memory's rules a layout that breaks it."""
    g, w, lg = ("GATE", 0, 0, C.LG, 100), C.MW, C.LG
    li = ("LI", 11, 20, 34, 80)                 # the spacer from the gate
    m1 = ("M1", -20, 40, 60, 40 + w)
    return {
        "LI.W": [("LI", 0, 0, 10, 40)],
        "LI.S": [("LI", 0, 0, 23, 30), ("LI", 0, 40, 23, 70)],
        "LI.GATE.S": [g, ("LI", 9, 20, 32, 80)],
        "LI.GATE": [g, ("LI", -8, 20, 15, 80)],
        "CA.W": [li, m1, ("CA", 15, 40, 25, 40 + w)],
        "CA.S": [li, ("M1", 15, 20, 15 + w, 80), ("CA", 15, 25, 15 + w, 25 + w), ("CA", 15, 48.5, 15 + w, 48.5 + w)],
        "CA.LI": [m1, ("CA", 40, 40, 40 + w, 40 + w)],
        "CA.M1": [li, ("CA", 15, 40, 15 + w, 40 + w)],
        "CB.W": [g, m1, ("CB", 1, 40, 6, 40 + w)],
        "CB.GATE": [g, m1, ("CB", -3.25, 40, lg + 3.25, 40 + w)],
        "CB.M1": [g, ("CB", 0, 40, lg, 40 + w)],
        "CB.S": [g, ("M1", -3.25, 20, lg + 3.25, 80), ("CB", 0, 25, lg, 25 + w), ("CB", 0, 48.5, lg, 48.5 + w)],
        "GATE.EXT": [("ACTIVE", -20, 30, 30, 42), ("GATE", 0, 28, lg, 60)],
        "PSEL.CUT": [("ACTIVE", 0, 0, 60, 12), ("PSEL", 30, -20, 90, 40)],
    }


def check_rules():
    """Each of the memory's rules finds the layout that breaks it: {rule: what the deck found}."""
    import klayout.db as db
    own = C.OUT / f"sub10_{NODE}_sram.drc"
    own.write_text(deck()[0])
    out = {}
    for rule, rects in wrong_rules().items():
        ly = db.Layout()
        ly.dbu = C.DBU
        s = C.Shapes()
        s.rects = rects
        C.to_cell(ly, "WRONG", s)
        path = C.OUT / "wrong_rule.gds"
        ly.write(str(path))
        out[rule] = {k: v for k, v in kit_drc.run(own, path).items() if k != "cells"}
    return out


class Extracted:
    """A layout's netlist and its nets' shapes: flat, every net the top cell's."""

    def __init__(self, gds, top=None, join=("VDD", "VSS")):
        import klayout.db as db
        self.db = db
        ly = db.Layout()
        ly.read(str(gds))
        cell = ly.cell(top) if top else max(ly.top_cells(), key=lambda c: c.bbox().area())
        cell.flatten(True)
        self.ly, self.cell = ly, cell
        lvs = db.LayoutVsSchematic(db.RecursiveShapeIterator(ly, cell, []))
        self.lvs = lvs
        L = {n: lvs.make_polygon_layer(ly.layer(num, 0), n) for n, num in C.GDS.items() if n not in ("BOUNDARY", "TKOX")}
        T = {n: lvs.make_text_layer(ly.layer(C.GDS[n], 1), n + "_label") for n in METALS}
        self.layers = L
        self.seen = 0       # nets told to the comparison by place (compare's seeds)

        def reg(region, name):
            lvs.register(region, name)
            return region

        pact, nact = L["ACTIVE"] & L["PSEL"], L["ACTIVE"] - L["PSEL"]
        pgate, ngate = reg(pact & L["GATE"], "pgate"), reg(nact & L["GATE"], "ngate")
        psd, nsd = reg(pact - L["GATE"], "psd"), reg(nact - L["GATE"], "nsd")
        pbody, nbody = reg(db.Region(), "pbody"), reg(db.Region(), "nbody")
        for cls, sd, gate, body in ((P_CLASS, psd, pgate, pbody), (N_CLASS, nsd, ngate, nbody)):
            lvs.extract_devices(db.DeviceExtractorMOS4Transistor(cls), {"SD": sd, "G": gate, "W": body, "tS": sd, "tD": sd, "tG": gate, "tB": body})
        for r in (psd, nsd, pgate, ngate, L["GATE"], L["LI"], L["CA"], L["CB"], pbody, nbody):
            lvs.connect(r)
        pairs = [(psd, L["LI"]), (nsd, L["LI"]), (L["LI"], L["CA"]), (L["CA"], L["M1"]), (pgate, L["GATE"]), (ngate, L["GATE"]),
                 (L["GATE"], L["CB"]), (L["CB"], L["M1"])]
        for k, m in enumerate(METALS):
            lvs.connect(L[m])
            lvs.connect(L[m], T[m])
            if k + 1 < len(METALS):
                via = L[f"V{k + 1}"]
                lvs.connect(via)
                pairs += [(L[m], via), (via, L[METALS[k + 1]])]
        for a, b in pairs:
            lvs.connect(a, b)
        self.layers.update(nsd=nsd, psd=psd)
        for n in join:      # rails that meet only outside what is drawn (a small array's supplies)
            lvs.join_net_names(n)
        lvs.extract_netlist()
        self.netlist = lvs.netlist()
        self.top = self.netlist.circuit_by_name(cell.name)
        # The bodies, tied to the rails here and not with connect_global: that makes the extraction's time
        # grow with the square of the number of transistors (a 128 x 128 array: a quarter of an hour, not 10 s).
        for cls, rail in ((P_CLASS, "VDD"), (N_CLASS, "VSS")):
            net = self.top.net_by_name(rail) or self.top.create_net(rail)
            for d in self.top.each_device():
                if d.device_class().name == cls:
                    d.connect_terminal(d.device_class().terminal_id("B"), net)
        self.netlist.make_top_level_pins()
        self.netlist.purge()
        for net in self.top.each_net():
            if not net.name:
                net.name = f"n{net.cluster_id}"

    def compare(self, schematic, report=None, seeds=()):
        """True if the layout's netlist is the schematic's (SPICE text, its top circuit the layout's cell).
        seeds: [(layer, x nm, y nm, the schematic's net)]: the net drawn at that place is said to be that net
        of the schematic (flattened: X<instance>.<net>). As with the names, it is not taken on trust: a
        transistor on a net told wrongly does not match. It spares the comparer the search among cells
        that all look alike, which grows faster than their number."""
        db = self.db
        path = C.OUT / f"{self.cell.name}.lvs.sp"
        path.write_text(schematic + "\n.end\n")
        ref = db.Netlist()
        ref.read(str(path), db.NetlistSpiceReader())
        ref.flatten()
        self.lvs.reference = ref
        cmp = db.NetlistComparer()
        # Nets with a name in the layout are the schematic's of that name: said first, so that the
        # comparison of an array, whose cells all look alike, starts from its lines and not from guesses.
        # (A name on the wrong line is then a mismatch, as it should be.)
        ref_top = next(c for c in ref.each_circuit_top_down())
        by_name = {n.name.upper(): n for n in ref_top.each_net()}
        for net in self.top.each_net():
            other = by_name.get(net.name.upper())
            if other is not None and not re.fullmatch(r"n\d+", net.name):
                cmp.same_nets(self.top, ref_top, net, other)
        self.seen = 0
        for layer, x, y, name in seeds:
            net = self.lvs.probe_net(self.layers[layer], db.Point(C.nm(x), C.nm(y)))
            other = by_name.get(name.upper())
            if net is not None and other is not None:
                cmp.same_nets(self.top, ref_top, net, other)
                self.seen += 1
        ok = self.lvs.compare(cmp)
        if report:
            self.lvs.write(str(report))
        return bool(ok)

    def devices(self):
        """[(class, drain, gate, source, width nm, length nm)]."""
        out = []
        for d in self.top.each_device():
            cls = d.device_class()
            t = {name: d.net_for_terminal(cls.terminal_id(name)).name for name in ("D", "G", "S")}
            out.append((cls.name, t["D"], t["G"], t["S"], round(d.parameter("W") * 1e3, 3), round(d.parameter("L") * 1e3, 3)))
        return out

    def network(self, net, taps=("CA", "CB")):
        """A net's wires as resistors: (nodes [(layer, x um, y um)], resistors [(node, node, ohm)],
        the longest run's two end nodes, taps [node] where a contact comes up to M1)."""
        dbu, rc = self.ly.dbu, wire_rc()
        cellsize = 2000
        nodes, res, grid, longest, tapped = [], [], {}, (0.0, None, None), []

        def node(layer, x, y):
            nodes.append((layer, x * dbu, y * dbu))
            return len(nodes) - 1

        wires = []
        for m in METALS:
            for p in self.lvs.shapes_of_net(net, self.layers[m], True).merged().each():
                bb = p.bbox()
                wires.append((m, p, bb, bb.width() >= bb.height(), []))
                for gx in range(bb.left // cellsize, bb.right // cellsize + 1):
                    for gy in range(bb.bottom // cellsize, bb.top // cellsize + 1):
                        grid.setdefault((m, gx, gy), []).append(len(wires) - 1)

        def on(m, pt):
            """A node at the point on the wire of metal m that holds it."""
            for k in grid.get((m, pt.x // cellsize, pt.y // cellsize), []):
                _, p, bb, _, at = wires[k]
                if bb.contains(pt) and p.inside(pt):
                    at.append(node(m, pt.x, pt.y))
                    return at[-1]
            return None

        for k, m in enumerate(METALS[:-1]):
            for cut in self.lvs.shapes_of_net(net, self.layers[f"V{k + 1}"], True).each():
                pt = cut.bbox().center()
                a, b = on(m, pt), on(METALS[k + 1], pt)
                if a is not None and b is not None:
                    res.append((a, b, rc[m]["via"]))
        for t in taps:
            for cut in self.lvs.shapes_of_net(net, self.layers[t], True).each():
                a = on("M1", cut.bbox().center())
                if a is not None:
                    tapped.append(a)
        for m, p, bb, flat, at in wires:
            c = bb.center()
            ends = [node(m, bb.left, c.y), node(m, bb.right, c.y)] if flat else [node(m, c.x, bb.bottom), node(m, c.x, bb.top)]
            run = max(bb.width(), bb.height()) * dbu
            if run > longest[0]:
                longest = (run, ends[0], ends[1])
            width = p.area() * dbu * dbu / run if run else 0.0
            along = sorted(at + ends, key=lambda n: nodes[n][1 if flat else 2])
            for a, b in zip(along, along[1:]):
                d = abs(nodes[b][1 if flat else 2] - nodes[a][1 if flat else 2])
                res.append((a, b, max(rc[m]["rsq"] * d / width if width else 0.0, 1e-3)))
        return nodes, res, longest[1:], tapped

    @staticmethod
    def solve(n, res, currents, ground):
        """The nodes' voltages (V) with `currents` {node: A} put in and `ground` [node] held at 0;
        a node no resistor path ties to a ground is left at 0."""
        import numpy as np
        import scipy.sparse as sp
        import scipy.sparse.csgraph as csgraph
        import scipy.sparse.linalg as spla
        a, b, g = (np.array(v) for v in zip(*[(a, b, 1 / r) for a, b, r in res]))
        a, b = a.astype(int), b.astype(int)
        lap = sp.coo_matrix((np.r_[g, g, -g, -g], (np.r_[a, b, a, b], np.r_[a, b, b, a])), shape=(n, n)).tocsr()
        _, part = csgraph.connected_components(lap, directed=False)
        free = np.isin(part, part[list(ground)])
        free[list(ground)] = False
        rhs = np.zeros(n)
        for k, i in currents.items():
            rhs[k] = i
        v = np.zeros(n)
        if free.any():
            v[free] = spla.spsolve(lap[free][:, free].tocsc(), rhs[free])
        return v

    def wires(self, least_um=1.0, only=None):
        """{net: {"um", "c_ff", "c_couple_ff", "r_ohm"}} from the nets' metal (only: those nets)."""
        rc = wire_rc()
        dbu = self.ly.dbu
        out = {}
        for net in (only if only is not None else self.top.each_net()):
            um, c, cc, runs = 0.0, 0.0, 0.0, []
            for m in METALS:
                shapes = self.lvs.shapes_of_net(net, self.layers[m], True)
                if shapes.is_empty():
                    continue
                k = rc[m]
                for p in shapes.merged().each():
                    bb = p.bbox()
                    run = max(bb.width(), bb.height()) * dbu
                    if not run:
                        continue
                    # A wire wider than the layer's least: its part to the neighbours stays the edges', the rest
                    # (to the layers under and over it) grows with the width (more than it does: the fringe does not).
                    wide = max(1.0, p.area() * dbu * dbu / run / (k["w"] * 1e-3))
                    um, c, cc = um + run, c + run * (k["c_couple"] + (k["c"] - k["c_couple"]) * wide), cc + run * k["c_couple"]
                    runs.append((run, k["rsq"] * run / (p.area() * dbu * dbu / run)))
            if not um:
                continue
            r = max(runs)[1]
            if um >= least_um:
                nodes, res, (a, b), _ = self.network(net)
                r = float(self.solve(len(nodes), res, {a: 1.0}, [b])[a])
            out[net.name] = {"um": round(um, 4), "c_ff": round(c * 1e15, 5), "c_couple_ff": round(cc * 1e15, 5), "r_ohm": round(r, 1)}
        return out

    def spice(self, name, wires=None):
        """The extracted circuit as the memory's benches take one (ptm22-pdk's device lines, which
        sram/port22.py turns into this node's): a subcircuit `name`, its pins the named nets, sorted,
        with each net's wire capacitance to VSS. Returns (text, pins)."""
        w22 = lambda nm: nm / C.ND["sheet_width"] * 135.0     # port22.W0: 22 nm width a sheet width stands for  # noqa: E731
        fix = lambda n: re.sub(r"[^A-Za-z0-9_]", "_", n)       # noqa: E731
        pins = sorted(fix(n.name) for n in self.top.each_net() if not re.fullmatch(r"n\d+", n.name))
        lines = [f".subckt {name} {' '.join(pins)}"]
        for k, (cls, d, g, s, w, _) in enumerate(self.devices()):
            kind, body = ("p", "VDD") if cls == P_CLASS else ("n", "VSS")
            lines.append(f"M{k} {fix(d)} {fix(g)} {fix(s)} {body} ptm22_{kind}fet w={w22(w):.4f}n l=22n")
        for net, v in (wires or {}).items():
            if net != "VSS":
                lines.append(f"Cw{fix(net)} {fix(net)} VSS {v['c_ff']:.5g}f")
        return "\n".join(lines + [f".ends {name}"]), pins


def wrong_layout(gds, layer, near, path):
    """A copy of the layout without the one `layer` shape nearest (x, y) nm of the flattened top cell."""
    import klayout.db as db
    ly = db.Layout()
    ly.read(str(gds))
    top = ly.top_cell()
    top.flatten(True)
    shapes = top.shapes(ly.layer(C.GDS[layer], 0))
    x, y = (C.nm(v) for v in near)
    victim = min(shapes.each(), key=lambda s: (s.bbox().center().x - x) ** 2 + (s.bbox().center().y - y) ** 2)
    shapes.erase(victim)
    ly.write(str(path))
    return path


def block(b):
    """A periphery block (sram/block.py) checked alone: the rules, its layout against its netlist, and two
    layouts wrong on purpose. Returns (bad, lines to print)."""
    gds = b.gds()
    kit, own = drc(gds)
    sch = b.netlist()
    join = tuple(n for n in b.pins if len(b.runs.get(n, [])) > 1)
    ex = Extracted(gds, join=join)
    ok = ex.compare(sch, C.OUT / f"{b.name}.lvsdb")
    lines = [f"{b.name}: {b.w:g} x {b.h:g} nm, {len(ex.devices())} transistors ({len(b.devices())} in its netlist); "
             f"the kit's rules: {kit or 'clean'}; with the memory's: {own or 'clean'}; layout against netlist: {'match' if ok else 'MISMATCH'}"]
    bad = 0 if (ok and not kit and not own) else 1
    first = sch.splitlines()[1].split()
    swapped = sch.replace(" ".join(first[:4]), " ".join([first[0], first[2], first[1], first[3]]), 1)
    tests = {"a contact left out": lambda: Extracted(wrong_layout(gds, "CA", (0, 0), C.OUT / "wrong.gds"), join=join).compare(sch),
             "netlist: a transistor's gate and drain swapped": lambda: Extracted(gds, join=join).compare(swapped)}
    for what, run in tests.items():
        got = run()
        bad += bool(got)
        lines.append(f"  wrong on purpose, {what}: {'MATCHES (the check is blind to it)' if got else 'caught'}")
    return bad, lines


def main():
    rows, bits = (int(a) for a in (sys.argv[1:3] or ["8", "8"]))
    pairs = "pairs" in sys.argv[3:]          # with the replica rows (sram/cell.py)
    gds = C.array(rows, bits, pairs=pairs)
    name = f"{C.LIB}_array_{rows}x{bits}"
    kit, own = drc(gds)
    print(f"{name}{' with the replica rows' if pairs else ''}: the kit's rules: {kit or 'clean'}; with the memory's rules: {own or 'clean'}", flush=True)
    sch = C.array_netlist(rows, bits, pairs=pairs)
    ex = Extracted(gds)
    ok = ex.compare(sch, C.OUT / f"{name}.lvsdb", seeds=C.array_seeds(rows, bits, pairs=pairs))
    n = len(ex.devices())
    print(f"layout against schematic: {'match' if ok else 'MISMATCH'} ({n} transistors, {10 * len(C.layout(rows, pairs)[0]) * bits} in the schematic)", flush=True)
    wires = ex.wires()
    (C.OUT / f"wires_{name}.json").write_text(json.dumps(wires, indent=1, sort_keys=True) + "\n")
    for net in ("BL0", "RBL0", "WWL0", "RWL0", "VDD", "VSS"):
        if net in wires:
            v = wires[net]
            print(f"  {net:5} {v['um']:8.3f} um {v['c_ff']:8.4f} fF {v['r_ohm']:9.1f} ohm")
    # Wrong on purpose: each must not match.
    i, j = rows // 2, bits // 2
    cx, cy = i * C.W + C.CPP, j * C.H + C.ty(5 if j % 2 == 0 else 7)
    tests = {
        "a cell's Q contact left out": lambda: Extracted(wrong_layout(gds, "CA", (cx, cy), C.OUT / "wrong.gds")).compare(sch),
        "a word line's via left out": lambda: Extracted(wrong_layout(gds, "V1", (cx, cy), C.OUT / "wrong.gds")).compare(sch),
        "schematic: a cell's bitlines swapped": lambda: Extracted(gds).compare(sch.replace(f"X{i}_{j} BL{j} BLB{j} ", f"X{i}_{j} BLB{j} BL{j} ")),
        "schematic: a cell on the next word line": lambda: Extracted(gds).compare(sch.replace(f"X{i}_{j} BL{j} BLB{j} WWL{i} ", f"X{i}_{j} BL{j} BLB{j} WWL{i - 1} ")),
        "schematic: pull-downs a sheet width narrower": lambda: Extracted(gds).compare(
            sch.replace(f"W={C.SIZE['pd'] * 1e-3:g}u", f"W={(C.SIZE['pd'] - C.ND['sheet_width']) * 1e-3:g}u")),
    }
    bad = 0 if (ok and not kit and not own) else 1
    found = check_rules()
    missed = [r for r in deck()[1] if r not in found.get(r, {})]
    bad += len(missed)
    print(f"  the memory's {len(found)} rules, a layout breaking each: " + ("each found" if not missed else f"NOT FOUND: {missed}")
          + "; found besides: " + (", ".join(f"{r}: {sorted(set(f) - {r})}" for r, f in found.items() if set(f) - {r}) or "nothing"), flush=True)
    for what, run in tests.items():
        got = run()
        bad += bool(got)
        print(f"  wrong on purpose, {what}: {'MATCHES (the check is blind to it)' if got else 'caught'}", flush=True)
    print("MEMORY LAYOUT " + ("OK" if not bad else "BAD"))
    return bad


if __name__ == "__main__":
    sys.exit(main())
