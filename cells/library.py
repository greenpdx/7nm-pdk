"""Stage 4: the whole standard-cell library, the same cells as ptm22_sc.

ptm22's cells (22 nm reference) are rebuilt here from the 7 nm devices: each
transistor is the intrinsic BSIM-CMG device with its series resistance and
fringe capacitance (cells/netlist.py's Cell). INV_X1, NAND4_X1 and DFF_X1 are
the spec's three cells and keep their own netlists in cells/netlist.py.

A static gate is written as its pull-down network: inputs in series ("s") and
in parallel ("p"); the pull-up is its dual. Sizing: a device in a stack of n
in series is 1 + (n - 1) / 3 times the unit width, which gives NAND4's NMOS
the 2.0 cells/size_nand4.py found for a balanced stack (the unit is one sheet
width of a 3-sheet stack, NMOS and PMOS alike, as INV_X1). A drive of x is x
times as wide. A device wider than MAX_WIDTH is split into equal fingers.
Latches, flip-flops and the clock gate use transmission gates with local
clock inverters, as DFF_X1 does.

Names: <FUNCTION>_X<drive>, ptm22's name in `ptm22`.
"""
import math

SHUNT = 1e13           # ohm, from each stack-internal node to VSS (see Gen.network)
SLOW_DEPTH = 4        # devices in series in a delay cell's slow inverter
MAX_WIDTH = 4.0       # x the unit sheet width: 48 nm at 7 nm, under half the cell less an M1 pitch


def stack_width(depth):
    return 1 + (depth - 1) / 3


class Spec:
    """A cell's name, pins, function and how to build its devices."""

    def __init__(self, name, ptm22, inputs, outputs, function, kind="comb", build=None, cpp=None):
        self.name, self.ptm22 = name, ptm22
        self.inputs, self.outputs, self.function, self.kind = inputs, outputs, function, kind
        self.build = build or (lambda c: None)
        self.cpp = cpp                       # width in CPP for cells drawn by size (physical cells)


def generic(base):
    """A cell class with gate-level helpers, on top of netlist.Cell."""

    class Gen(base):
        def __init__(self, name, pins, nd, par):
            super().__init__(name, pins, nd, par)
            self.gates = {}                  # (kind, gate net) -> device fingers
            self.stages = self.tgates = self.nodes = 0
            self.nets, self.inner, self.widest = set(), set(), {"nmos": 0.0, "pmos": 0.0}

        def fet(self, kind, d, g, s, bulk, width=1.0, contact_d=True, contact_s=True):
            key = (kind, g)
            self.gates[key] = self.gates.get(key, 0) + 1
            self.nets.update((d, g, s))
            self.widest[kind] = max(self.widest[kind], width)
            super().fet(kind, d, g, s, bulk, width, contact_d, contact_s)

        def wired(self):
            """Signal nets inside the cell that run in M1 (not pins, rails or stack nodes)."""
            return sorted(n for n in self.nets - set(self.pins) - self.inner - {"VDD", "VSS"})

        def device(self, kind, d, g, s, width, contact_d=True, contact_s=True):
            bulk = "VDD" if kind == "pmos" else "VSS"
            fingers = max(1, math.ceil(width / MAX_WIDTH - 1e-9))
            for _ in range(fingers):
                self.fet(kind, d, g, s, bulk, width / fingers, contact_d, contact_s)

        def node(self):
            self.nodes += 1
            return f"i{self.nodes}"

        def network(self, kind, tree, top, bottom, scale, depth=1, inner=()):
            if isinstance(tree, str):
                self.device(kind, top, tree, bottom, scale * stack_width(depth),
                            contact_d=top not in inner, contact_s=bottom not in inner)
                return
            op, *parts = tree
            if op == "p":
                for part in parts:
                    self.network(kind, part, top, bottom, scale, depth, inner)
                return
            stack = depth + len(parts) - 1
            mids = [self.node() for _ in parts[1:]]
            self.inner.update(mids)
            # A node inside a stack touches only devices that may all be off: with nothing
            # else on it ngspice's operating point can put it anywhere (-1000 V was seen) and
            # the transient aborts. 10 TOhm to VSS fixes it; under 0.1 pA, beside cell
            # leakage of tens of pA.
            self.lines += [f"Rsh_{m} {m} VSS {SHUNT:g}" for m in mids]
            nodes = [top, *mids, bottom]
            inner = (*inner, *mids)
            for at, part in enumerate(parts):
                self.network(kind, part, nodes[at], nodes[at + 1], scale, stack, inner)

        def gate(self, pulldown, out, scale=1):
            def dual(tree):
                if isinstance(tree, str):
                    return tree
                op, *parts = tree
                return ("p" if op == "s" else "s", *map(dual, parts))
            self.stages += 1
            self.network("pmos", dual(pulldown), out, "VDD", scale)
            self.network("nmos", pulldown, out, "VSS", scale)

        def inv(self, a, y, width=1.0):
            self.gate(a, y, width)

        def tgate(self, a, b, n_gate, p_gate):
            self.stages += 1
            self.tgates += 1
            super().tgate(a, b, n_gate, p_gate)

        def slow(self, a, y, depth=SLOW_DEPTH):
            """A slow inverter: `depth` unit devices in series each way, all on the one input,
            so a quarter of the current into as many gates again at the next one."""
            self.stages += 1
            for kind, rail in (("pmos", "VDD"), ("nmos", "VSS")):
                mids = [self.node() for _ in range(depth - 1)]
                self.inner.update(mids)
                self.lines += [f"Rsh_{m} {m} VSS {SHUNT:g}" for m in mids]
                nodes = [y, *mids, rail]
                for i in range(depth):
                    self.device(kind, nodes[i], a, nodes[i + 1], 1.0, contact_d=i == 0, contact_s=i == depth - 1)

    return Gen


ONE = {
    "NAND2": (["A", "B"], ("s", "A", "B"), "not (A and B)"),
    "NAND3": (["A", "B", "C"], ("s", "A", "B", "C"), "not (A and B and C)"),
    "NOR2": (["A", "B"], ("p", "A", "B"), "not (A or B)"),
    "NOR3": (["A", "B", "C"], ("p", "A", "B", "C"), "not (A or B or C)"),
    "AOI21": (["A1", "A2", "B1"], ("p", ("s", "A1", "A2"), "B1"), "not ((A1 and A2) or B1)"),
    "AOI22": (["A1", "A2", "B1", "B2"], ("p", ("s", "A1", "A2"), ("s", "B1", "B2")),
              "not ((A1 and A2) or (B1 and B2))"),
    "OAI21": (["A1", "A2", "B1"], ("s", ("p", "A1", "A2"), "B1"), "not ((A1 or A2) and B1)"),
    "OAI22": (["A1", "A2", "B1", "B2"], ("s", ("p", "A1", "A2"), ("p", "B1", "B2")),
              "not ((A1 or A2) and (B1 or B2))"),
    "NOR4": (["A", "B", "C", "D"], ("p", "A", "B", "C", "D"), "not (A or B or C or D)"),
    "AOI211": (["A1", "A2", "B1", "C1"], ("p", ("s", "A1", "A2"), "B1", "C1"), "not ((A1 and A2) or B1 or C1)"),
    "AOI221": (["A1", "A2", "B1", "B2", "C1"], ("p", ("s", "A1", "A2"), ("s", "B1", "B2"), "C1"),
               "not ((A1 and A2) or (B1 and B2) or C1)"),
    "AOI222": (["A1", "A2", "B1", "B2", "C1", "C2"], ("p", ("s", "A1", "A2"), ("s", "B1", "B2"), ("s", "C1", "C2")),
               "not ((A1 and A2) or (B1 and B2) or (C1 and C2))"),
    "OAI211": (["A1", "A2", "B1", "C1"], ("s", ("p", "A1", "A2"), "B1", "C1"), "not ((A1 or A2) and B1 and C1)"),
}
TWO = {
    "AND2": (["A", "B"], ("s", "A", "B"), "A and B"),
    "AND3": (["A", "B", "C"], ("s", "A", "B", "C"), "A and B and C"),
    "OR2": (["A", "B"], ("p", "A", "B"), "A or B"),
    "OR3": (["A", "B", "C"], ("p", "A", "B", "C"), "A or B or C"),
    "AND4": (["A", "B", "C", "D"], ("s", "A", "B", "C", "D"), "A and B and C and D"),
    "OR4": (["A", "B", "C", "D"], ("p", "A", "B", "C", "D"), "A or B or C or D"),
}


def specs():
    out = []

    def add(*args, **kw):
        out.append(Spec(*args, **kw))

    # The spec's three cells: netlists in cells/netlist.py.
    add("INV_X1", "inv_1", ["A"], ["Y"], {"Y": "not A"})
    add("NAND4_X1", "nand4_1", ["A", "B", "C", "D"], ["Y"], {"Y": "not (A and B and C and D)"})
    add("DFF_X1", "dfxtp_1", ["CLK", "D"], ["Q"], {"Q": "flop"}, "flop")

    for x in (2, 4, 8):
        add(f"INV_X{x}", f"inv_{x}", ["A"], ["Y"], {"Y": "not A"}, build=lambda c, x=x: c.inv("A", "Y", x))
    for x in (1, 2, 4, 8):
        first = max(1, x // 4) if x > 2 else 1
        add(f"BUF_X{x}", f"buf_{x}", ["A"], ["X"], {"X": "A"},
            build=lambda c, x=x, first=first: (c.inv("A", "an", first), c.inv("an", "X", x)))
    for x in (1, 4):
        add(f"CLKBUF_X{x}", f"clkbuf_{x}", ["A"], ["X"], {"X": "A"},
            build=lambda c, x=x: (c.inv("A", "an", 1), c.inv("an", "X", x)))

    for base, (inputs, tree, function) in ONE.items():
        for x in (1, 2) if base in ("NAND2", "NOR2") else (1,):
            add(f"{base}_X{x}", f"{base.lower()}_{x}", inputs, ["Y"], {"Y": function},
                build=lambda c, tree=tree, x=x: c.gate(tree, "Y", x))
    for base, (inputs, tree, function) in TWO.items():
        for x in (1, 2) if base in ("AND2", "OR2") else (1,):
            add(f"{base}_X{x}", f"{base.lower()}_{x}", inputs, ["X"], {"X": function},
                build=lambda c, tree=tree, x=x: (c.gate(tree, "xn", 1), c.inv("xn", "X", x)))

    def xor(c, same):
        c.inv("A", "an")
        c.inv("B", "bn")
        tree = ("p", ("s", "A", "bn"), ("s", "an", "B")) if same else ("p", ("s", "A", "B"), ("s", "an", "bn"))
        c.gate(tree, "Y")
    add("XOR2_X1", "xor2_1", ["A", "B"], ["Y"], {"Y": "A != B"}, build=lambda c: xor(c, False))
    add("XNOR2_X1", "xnor2_1", ["A", "B"], ["Y"], {"Y": "A == B"}, build=lambda c: xor(c, True))

    def mux2(c):
        c.inv("S", "sn")
        c.gate(("p", ("s", "A0", "sn"), ("s", "A1", "S")), "xn")
        c.inv("xn", "X")
    add("MUX2_X1", "mux2_1", ["A0", "A1", "S"], ["X"], {"X": "A1 if S else A0"}, build=mux2)

    def mux4(c):
        c.inv("S0", "s0n")
        c.inv("S1", "s1n")
        c.gate(("p", ("s", "A0", "s0n"), ("s", "A1", "S0")), "y0n")
        c.gate(("p", ("s", "A2", "s0n"), ("s", "A3", "S0")), "y1n")
        c.gate(("s", ("p", "y0n", "S1"), ("p", "y1n", "s1n")), "X")
    add("MUX4_X1", "mux4_1", ["A0", "A1", "A2", "A3", "S0", "S1"], ["X"],
        {"X": "(A0, A1, A2, A3)[S0 + 2 * S1]"}, build=mux4)

    def ha(c):
        c.inv("A", "an")
        c.inv("B", "bn")
        c.gate(("p", ("s", "A", "B"), ("s", "an", "bn")), "SUM")
        c.gate(("s", "A", "B"), "cn")
        c.inv("cn", "COUT")
    add("HA_X1", "ha_1", ["A", "B"], ["COUT", "SUM"], {"SUM": "A != B", "COUT": "A and B"}, build=ha)

    def fa(c):
        c.gate(("p", ("s", "A", "B"), ("s", "CIN", ("p", "A", "B"))), "con")
        c.gate(("p", ("s", "A", "B", "CIN"), ("s", ("p", "A", "B", "CIN"), "con")), "sn")
        c.inv("con", "COUT")
        c.inv("sn", "SUM")
    add("FA_X1", "fa_1", ["A", "B", "CIN"], ["COUT", "SUM"],
        {"SUM": "(A + B + CIN) % 2 == 1", "COUT": "(A + B + CIN) >= 2"}, build=fa)

    def delay(c, pairs):
        """A delay cell: `pairs` pairs of slow inverters, then two plain ones that square
        the edge and drive the output. The number after X is the delay, in units of
        DLY_X1's slow part, not a drive: every DLY drives as INV_X1 does."""
        at = "A"
        for i in range(2 * pairs):
            c.slow(at, f"d{i + 1}")
            at = f"d{i + 1}"
        c.inv(at, "xn")
        c.inv("xn", "X")
    for x in (1, 2, 4):
        add(f"DLY_X{x}", f"dlygate4sd{min(x, 3)}_1", ["A"], ["X"], {"X": "A"}, build=lambda c, x=x: delay(c, x))

    def tie(c, hi):
        if hi:
            c.device("nmos", "lo", "lo", "VSS", 1.0)
            c.device("pmos", "HI", "lo", "VDD", 1.0)
        else:
            c.device("pmos", "hi", "hi", "VDD", 1.0)
            c.device("nmos", "LO", "hi", "VSS", 1.0)
        c.stages += 1
    add("TIEHI_X1", "tiehi_1", [], ["HI"], {"HI": "True"}, build=lambda c: tie(c, True))
    add("TIELO_X1", "tielo_1", [], ["LO"], {"LO": "False"}, build=lambda c: tie(c, False))

    def latch(c):
        """Transparent while GATE is high: Q = D. As DFF_X1's master, clocks the other way."""
        c.inv("GATE", "gb")
        c.inv("gb", "gi")
        c.tgate("D", "l1", "gi", "gb")
        c.inv("l1", "l2")
        c.inv("l2", "l3")
        c.tgate("l3", "l1", "gb", "gi")
        c.inv("l2", "Q")
    add("LATCH_X1", "dlxtp_1", ["D", "GATE"], ["Q"], {"Q": "latch"}, "latch", build=latch)

    def dffr(c):
        """DFF_X1 with an asynchronous active-low reset: the inverters after each latch's
        storage node become NANDs with RESET_B, so reset holds m2 and s3 at 1 and Q at 0."""
        c.inv("CLK", "ckb")
        c.inv("ckb", "cki")
        c.tgate("D", "m1", "ckb", "cki")
        c.gate(("s", "m1", "RESET_B"), "m2")
        c.inv("m2", "m3")
        c.tgate("m3", "m1", "cki", "ckb")
        c.tgate("m2", "s1", "cki", "ckb")
        c.inv("s1", "s2")
        c.gate(("s", "s2", "RESET_B"), "s3")
        c.tgate("s3", "s1", "ckb", "cki")
        c.inv("s1", "Q")
    add("DFFR_X1", "dfrtp_1", ["CLK", "D", "RESET_B"], ["Q"], {"Q": "flop"}, "flop", build=dffr)

    def icg(c):
        """Clock gate: GATE latched while CLK is low, ANDed with CLK."""
        c.inv("CLK", "cb")
        c.tgate("GATE", "l1", "cb", "CLK")
        c.inv("l1", "l2")
        c.inv("l2", "l3")
        c.tgate("l3", "l1", "CLK", "cb")
        c.gate(("s", "l3", "CLK"), "gn")
        c.inv("gn", "GCLK", 2)
    add("ICG_X1", "dlclkp_1", ["CLK", "GATE"], ["GCLK"], {"GCLK": "clock gate"}, "clockgate", build=icg)

    # Physical cells: no logic.
    add("TAP_X1", "tapvpwrvgnd_1", [], [], {}, "physical", cpp=1)
    for n in (1, 2, 4, 8):
        add(f"FILL_X{n}", f"fill_{n}", [], [], {}, "physical", cpp=n)
    for x in (4, 8):
        def decap(c, x=x):
            c.device("nmos", "VSS", "VDD", "VSS", float(x))
            c.device("pmos", "VDD", "VSS", "VDD", float(x))
        add(f"DECAP_X{x}", f"decap_{x}", [], [], {}, "physical", build=decap, cpp=x)
    add("ANTENNA_X1", "diode_2", ["A"], [], {}, "physical",
        build=lambda c: c.lines.append(f"D1 VSS A ndiode_{c.tag}"), cpp=2)
    return out
