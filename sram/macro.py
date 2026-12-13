"""The memory macro drawn on this node: the array, its periphery and the wires between them, all
placed and routed here, and checked.

    python3 -m sram.macro [rows bits]     -> build/sram/native/sub10_7nm_sram_1rw1r_<words>x<width>n.gds
                                             and its netlist (.sp), checked (128 128 by default: 512 x 32)

rows: word lines, a multiple of 16; bits: bitlines, a multiple of 16 (four to a data bit). The words
are rows x 4, the data bits bits / 4.

The array (sram/cell.py) has its word lines up the page and its bitlines across. Port 0 (read and
write) has its periphery under the array and to its left; port 1 (read only) the same over it and to
its right, drawn by the same code turned half a turn about the array's centre. For one port, in its
own frame, from the array outwards:

    under it   the replica bitline (sram/periphery.py, repstrip); the row drivers in two rows, the
               predecoded lines between them on M3; a channel; the control's second row; a channel;
               its first row; a channel (the clock); the address and control pins, on M2
    left       the column circuits, one a bit on the cell's own tracks; the lines up the side on M2
               (sense enable, the data clocks and write strobes, the precharge drivers' input, the
               supplies); for every four bits a data bit, its sense amplifier and, every fourth time,
               one of the precharge's drivers; the data pins on M3 at the macro's side
    beyond the array's sides, a pair of replica rows each (sram/cell.py): the port's replica word line
               is a word line of the pair on the far side, driven by a row driver like the others; from
               its far end an M4 line comes back to the replica bitline's far cells

Power: an M4 spine for VDD and one for VSS up each side; M3 from them to the column circuits' and the
data blocks' supply lines every four bits; M5 stripes across the whole macro, over the array and over
every row of periphery, joined to its rails by stacks of vias. The stripes are the supply pins.

Wiring is by rule. A block's pin is reached by M2 along its own gate column to an M3 track; a
channel's tracks are given out as a channel router does (sram/logic.py, pack), a pin from above
taking a higher track than one from below in the same column; M4 climbs from a channel to the
predecoded lines. Every shape is entered in a register before it is drawn, and the register refuses
one that comes closer to another net's than the layer's space; sram/check.py then checks the whole
by the rules and against the netlist, which is written by the same calls that place the blocks.
"""
import sys
import time
from types import SimpleNamespace

from . import cell as C
from . import periphery as PF
from .block import gx, ty, PAD
from .logic import pack

MW, M2W, MP, CPP, END, W, H = C.MW, C.M2W, C.MP, C.CPP, C.END, C.W, C.H
GROUP = 4                                   # bits to a data bit: the column mux
SPACE = {"M1": 13.5, "M2": 19.0, "M3": 13.5, "M4": 27.0, "M5": 27.0, "M6": 54.0, "M7": 54.0,
         "V1": 13.5, "V2": 19.0, "V3": 13.5, "V4": 27.0, "V5": 27.0, "V6": 54.0}
VIA = {"V1": MW, "V2": M2W, "V3": MW, "V4": 27.0, "V5": 27.0, "V6": 54.0}
METAL_PAD = {"M2": (M2W, M2W), "M3": (M2W, MW), "M4": (27.0, 27.0), "M5": (27.0, 27.0)}     # M3 as high as a track: under V2, which is wider
LAYERS = ["M1", "M2", "M3", "M4", "M5", "M6", "M7"]     # M6 and M7: only a banked memory's (sram/banked.py)
M4W = 27.0
SPINE_W = 108.0                             # an M4 supply spine's width
STRIPE_W = 54.0                             # an M5 supply stripe's width
PIN_LEN = 108.0                             # a pin's length in from the macro's side
SITE_H = 162.0                              # the placement row's height: the macro's is a whole number of them

# The left side, in a port's frame (nm): column circuits, the lines beside them, the data blocks.
SIDE_LINES = ["SAE", "CK", "CKB", "WENB0", "WENB1", "WENB2", "WENB3", "PREI", "VDD", "VSS"]
DATA_GAP = 2                                # gate columns between the last line and the data blocks
EDGE_GAP = 1                                # gate columns between the data blocks and the macro's side
SLOT = {"databit": 1, "group": 22, "predrv": 34}    # a block's lowest track in its four bits' 52
GAP_TRACKS = range(16, 22)                  # the tracks between the data bit and the sense amplifier
POWER_TRACKS = {"VDD": 47, "VSS": 49}       # the M3 from the spines, in each four bits' tracks
PREDRV_EVERY = 4                            # a precharge driver in every fourth four bits
STRIPES = {"VDD": 47.5, "VSS": 50.5}        # the M5 stripes over the array, in each four bits' tracks
# The long lines' M4 straps, from the array outwards: (line, its strap's width in M4 tracks of 54 nm).
STRAPS = [("WSEL3", 2), ("WSEL2", 2), ("WSEL1", 2), ("WSEL0", 2), ("PREB", 3), ("RSB3", 2), ("RSB2", 2), ("RSB1", 2), ("RSB0", 2),
          ("SAE", 3), ("CK", 2), ("CKB", 2), ("WENB0", 1), ("WENB1", 1), ("WENB2", 1), ("WENB3", 1)]
STRAP_TRACKS = [t for k in range(26) for t in (26 + k, 25 - k)]     # the tracks a strap's M3 may take, the middle first
STRIP_Y = -MP - PF.STRIP_TRACKS * MP        # the replica strip's lower side
TURN = {"L0": "R1", "L1": "R0", "R0": "L1", "R1": "L0"}


class Clash(Exception):
    pass


class Register:
    """Every rectangle drawn, by layer, with its net: refuses one closer to another net's than the layer's space."""

    def __init__(self, cell=1000.0):
        self.grid, self.cell = {}, cell

    def _keys(self, layer, r, grow):
        c = self.cell
        for i in range(int((r[0] - grow) // c), int((r[2] + grow) // c) + 1):
            for k in range(int((r[1] - grow) // c), int((r[3] + grow) // c) + 1):
                yield (layer, i, k)

    def clash(self, layer, r, net):
        s = SPACE.get(layer, 0.0)
        for key in self._keys(layer, r, s):
            for q, other in self.grid.get(key, ()):
                dx = max(q[0] - r[2], r[0] - q[2])
                dy = max(q[1] - r[3], r[1] - q[3])
                if other == net and (layer[0] != "V" or (dx <= 0 and dy <= 0)):
                    continue        # one net's metal may meet; its cuts, apart, need their space
                if dx < s - 1e-6 and dy < s - 1e-6 and not (dx > 0 and dy > 0 and dx * dx + dy * dy >= s * s):
                    return q, other
        return None

    def add(self, layer, r, net, check=True):
        if check:
            hit = self.clash(layer, r, net)
            if hit:
                raise Clash(f"{layer} {net} {tuple(round(v, 2) for v in r)} against {hit[1]} {tuple(round(v, 2) for v in hit[0])}")
        for key in self._keys(layer, r, 0.0):
            self.grid.setdefault(key, []).append((r, net))


class Macro:
    def __init__(self, rows=128, bits=128, name=None):
        import klayout.db as db
        assert rows % 16 == 0 and bits % 16 == 0
        self.db, self.rows, self.bits = db, rows, bits
        self.words, self.width = rows * GROUP, bits // GROUP
        self.name = name or f"{C.LIB}_1rw1r_{self.words}x{self.width}n"
        self.ly = db.Layout()
        self.ly.dbu = C.DBU
        self.top = self.ly.create_cell(self.name)
        self.reg = Register()
        self.rects, self.labels, self.lines, self.sub, self.cells = [], [], [], {}, {}
        self.named, self.pins = set(), {}       # pins: {net: [(layer, rect)]}, the macro's pins (global)
        self.frame = 0
        self.XR, self.YR = rows * W, bits * H
        self.arr_l, self.arr_r = C.extent(rows, True)
        self.mux_x = self.arr_l - PF.MUX_COLS * CPP
        self.side_x = {n: self.mux_x - CPP / 2 - k * CPP for k, n in enumerate(SIDE_LINES)}
        self.data_r = self.side_x["VSS"] - CPP / 2 - DATA_GAP * CPP
        self.data_l = self.data_r - PF.databit().w
        self.x_l = self.data_l - EDGE_GAP * CPP
        self.x_r = self.XR - self.x_l
        self.spine = {"CLK": self.x_l + 54.0, "VDD": self.x_l + 158.0, "VSS": self.x_l + 320.0}
        self.line_low, self.line_net = {}, {}     # (frame, x): the lowest y a line must reach, its net
        self.st = {0: SimpleNamespace(), 1: SimpleNamespace()}
        self.timing = {}
        self.marks = {}                           # a few shapes' places (global), for the checks that break them

    # -- frames and drawing ------------------------------------------------------------------------

    def g(self, x, y):
        return (x, y) if self.frame == 0 else (self.XR - x, self.YR - y)

    def grect(self, x0, y0, x1, y1):
        a, b = self.g(x0, y0), self.g(x1, y1)
        return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))

    def box(self, layer, x0, y0, x1, y1, net, check=True):
        r = self.grect(x0, y0, x1, y1)
        self.reg.add(layer, r, net, check)
        self.rects.append((layer,) + r)

    def free(self, items):
        """True if none of [(layer, x0, y0, x1, y1, net)] (this frame) comes too near another net's shape."""
        return all(self.reg.clash(i[0], self.grect(*i[1:5]), i[5]) is None for i in items)

    def draw(self, items):
        for layer, x0, y0, x1, y1, net in items:
            self.box(layer, x0, y0, x1, y1, net)

    def label(self, layer, net, x, y, pin=None):
        self.labels.append((layer, net) + self.g(x, y))
        self.named.add(net)
        if pin:
            self.pins.setdefault(net, []).append((layer, self.grect(*pin)))

    @staticmethod
    def via(v, x, y, net):
        s = VIA[v] / 2
        return (v, x - s, y - s, x + s, y + s, net)

    @staticmethod
    def pad(layer, x, y, net):
        w, h = METAL_PAD[layer]
        return (layer, x - w / 2, y - h / 2, x + w / 2, y + h / 2, net)

    @staticmethod
    def m2(x, y0, y1, net):
        lo, hi = min(y0, y1), max(y0, y1)
        return ("M2", x - M2W / 2, lo - MW / 2 - END, x + M2W / 2, hi + MW / 2 + END, net)

    @staticmethod
    def m3(y, x0, x1, net):
        lo, hi = min(x0, x1), max(x0, x1)
        return ("M3", lo - PAD, y - MW / 2, hi + PAD, y + MW / 2, net)

    @staticmethod
    def m4(x, y0, y1, net, w=M4W):
        lo, hi = min(y0, y1), max(y0, y1)
        return ("M4", x - w / 2, lo - M4W / 2, x + w / 2, hi + M4W / 2, net)

    @staticmethod
    def m5(y, x0, x1, net, w=STRIPE_W):
        return ("M5", min(x0, x1), y - w / 2, max(x0, x1), y + w / 2, net)

    def stack(self, x, y, lo, hi, net):
        """Vias from metal lo up to metal hi at (x, y), with pads on the metals between."""
        a, b = LAYERS.index(lo), LAYERS.index(hi)
        return [self.via(f"V{k + 1}", x, y, net) for k in range(a, b)] + [self.pad(LAYERS[k], x, y, net) for k in range(a + 1, b)]

    def line(self, x, net, low=MP):
        """A line up the side (M2, the array's height), reaching down to `low` at least."""
        k = (self.frame, round(x, 2))
        if k not in self.line_net:
            self.line_net[k] = net
            self.draw([self.m2(x, MP, self.YR - MP, net)])
        assert self.line_net[k] == net, (k, net, self.line_net[k])
        self.line_low[k] = min(self.line_low.get(k, MP), low)

    # -- blocks --------------------------------------------------------------------------------------

    def place(self, block, x, y, mx=False, my=False, inst=None, nets=None):
        """A block at (x, y) of this frame, mirrored; nets {its pin: the macro's net}. Returns
        at(px, track): where a point of the block is, in this frame."""
        db = self.db
        if block.name not in self.cells:
            self.cells[block.name] = C.to_cell(self.ly, block.name, block.shapes(labels=False))
            self.sub[block.name] = block.netlist()
        elif not hasattr(block, "runs"):
            block.shapes(labels=False)
        nets = nets or {}
        w, h = block.w, block.h
        T = db.Trans
        gmx, gmy = (mx, my) if self.frame == 0 else (not mx, not my)
        dx, dy = x + (w if mx else 0), y + (h if my else 0)
        if self.frame:
            dx, dy = self.XR - dx, self.YR - dy
        rot = T.R180 if gmx and gmy else T.M90 if gmx else T.M0 if gmy else T.R0
        self.top.insert(db.CellInstArray(self.cells[block.name].cell_index(), T(rot, C.nm(dx), C.nm(dy))))

        def at(px, track):
            return x + (w - px if mx else px), y + (h - ty(track) if my else ty(track))

        def loc(x0, y0, x1, y1):
            xa, xb = (x + w - x1, x + w - x0) if mx else (x + x0, x + x1)
            ya, yb = (y + h - y1, y + h - y0) if my else (y + y0, y + y1)
            return xa, ya, xb, yb

        name = lambda n: nets.get(n, f"{inst}.{n}")      # noqa: E731
        for net, runs in block.runs.items():
            for t, a, b in runs:
                self.reg.add("M1", self.grect(*loc(a, ty(t) - MW / 2, b, ty(t) + MW / 2)), name(net), check=False)
        for net, col, tracks in block.jumps:
            r = loc(gx(col) - M2W / 2, ty(tracks[0]) - MW / 2 - END, gx(col) + M2W / 2, ty(tracks[-1]) + MW / 2 + END)
            self.reg.add("M2", self.grect(*r), name(net), check=False)
        if inst:
            self.lines.append(f"X{inst} {' '.join(nets[p] for p in block.pins)} {block.name}")
        return at

    @staticmethod
    def pin_point(block, at, pin):
        """Where a block's pin is reached: (x, y of its M1), in this frame."""
        col, tracks = block.access[pin]
        return at(gx(col), tracks[0])

    # -- the array -----------------------------------------------------------------------------------

    def array(self):
        db = self.db
        self.ties = C.pair_names("VSS")
        cell = C.array_cell(self.ly, self.rows, self.bits, pairs=True, names=self.ties)
        self.top.insert(db.CellInstArray(cell.cell_index(), db.Trans(0, 0)))
        self.sub["cell"] = C.cell_netlist()
        rowcells, _ = C.layout(self.rows, True)
        for j in range(self.bits):
            for r, _, _ in rowcells:
                self.lines.append(f"X{r}_{j} {' '.join(C.cell_nets(r, j, self.ties))} VDD VSS {C.LIB}_cell10t")
        self.named |= {f"{n}{i}" for i in range(self.rows) for n in ("WWL", "RWL")}
        self.named |= {f"{n}{j}" for j in range(self.bits) for n in ("BL", "BLB", "RBL", "RBLB")}
        self.named |= {"REPWL0", "REPWL1", "VDD", "VSS"}
        for r, x0, mx in rowcells:
            for line in ("WWL", "RWL"):
                net = self.ties[(r, line)] if r[0] in "LR" else f"{line}{r}"
                x = C.line_x(x0, mx, line)
                self.reg.add("M2", (x - M2W / 2, 0, x + M2W / 2, self.YR), net, check=False)
        self.reg.add("M1", (self.arr_l, 0, self.arr_r, self.YR), "(array)", check=False)

    # -- a port's side -------------------------------------------------------------------------------

    def names(self, p):
        """Functions from this frame's row, bit and data bit to the macro's."""
        if p == 0:
            return (lambda i: i), (lambda j: j), (lambda g: g)
        return (lambda i: self.rows - 1 - i), (lambda j: self.bits - 1 - j), (lambda g: self.width - 1 - g)

    def local_rows(self):
        """The rows in this frame: [(name, x of the left side, mirrored)]; port 1's frame is turned."""
        rowcells, _ = C.layout(self.rows, True)
        if self.frame == 0:
            return rowcells
        out = [(TURN[r] if r[0] in "LR" else str(self.rows - 1 - int(r)), self.XR - x0 - W, not mx) for r, x0, mx in rowcells]
        return sorted(out, key=lambda t: t[1])

    def wl_x(self, p, x0, mirrored):
        """A row's word line of this port, in this frame (port 1's is the cells' RWL, seen turned)."""
        off = C.X1 if p == 0 else C.X2
        return x0 + (W - off if mirrored else off)

    def strip(self, p):
        s = self.st[p]
        x = s.x
        b = PF.repstrip(p, self.rows, round((self.arr_r + CPP) / CPP))
        at = self.place(b, -PF.STRIP_LEFT * CPP, STRIP_Y, inst=f"ST{p}",
                        nets={"RBL": f"{x}RBL", "PREB": f"{x}PREB", "RWLF": f"REPWL{p}", "VDD": "VDD", "VSS": "VSS"})
        s.strip_at, s.strip = at, b
        y_vss = at(0, 0)[1]
        for r, x0, mx in self.local_rows():
            if r in ("L0", "L1", "R1"):          # the port's lines of the pairs, but its replica line (R0): tied off
                xl = self.wl_x(p, x0, mx)
                self.draw([self.m2(xl, y_vss, 0, "VSS"), self.via("V1", xl, y_vss, "VSS")])

    def drivers(self, p):
        """Row drivers in two rows, the predecoded lines between them (sram/periphery.py, rowdrv)."""
        s = self.st[p]
        x, rows = s.x, self.rows
        G, _, _ = self.names(p)
        wl = "WWL" if p == 0 else "RWL"
        cols_near, cols_far = ((0, 1, 2), (0, 2, 1)) if p == 0 else ((1, 0, 3), (1, 3, 0))
        near = PF.rowdrv(f"{C.LIB}_rowdrv{p}a", *cols_near)
        far = PF.rowdrv(f"{C.LIB}_rowdrv{p}b", *cols_far)
        h = near.h
        a_near = sorted({G(2 * k) % 8 for k in range(rows // 2)})
        a_far = sorted({G(2 * k + 1) % 8 for k in range(rows // 2)})
        order = [f"{x}PA{a}" for a in a_near] + [f"{x}PA{a}" for a in a_far] + [f"{x}PB{b}" for b in range(rows // 8)] + [f"{x}RA"]
        y_near = STRIP_Y - h
        y_far = y_near - len(order) * MP - h
        s.y_far = y_far
        s.zone_y = {net: y_near - MP / 2 - k * MP for k, net in enumerate(order)}
        rep_x0 = next(x0 for r, x0, _ in self.local_rows() if r == "R0")
        span = {net: (-CPP, self.XR + CPP) for net in order}
        span[f"{x}RA"] = (0, rep_x0 + 4 * CPP)
        jobs = []
        for k in range(rows // 2):
            for i, block, y, mx, my in ((2 * k, near, y_near, False, True), (2 * k + 1, far, y_far, True, False)):
                gi = G(i)
                nets = {"A": f"{x}PA{gi % 8}", "B": f"{x}PB{gi // 8}", "WL": f"{wl}{gi}", "VDD": "VDD", "VSS": "VSS"}
                jobs.append((block, k * 2 * W, y, mx, my, f"D{p}_{gi}", nets, cols_near if block is near else cols_far))
        jobs.append((near, rep_x0, y_near, False, True, f"D{p}_R", {"A": f"{x}RA", "B": f"{x}RA", "WL": f"REPWL{p}", "VDD": "VDD", "VSS": "VSS"}, cols_near))
        for block, x0, y, mx, my, inst, nets, cols in jobs:
            at = self.place(block, x0, y, mx, my, inst, nets)
            xo, yo = at(gx(cols[0]), 7)
            self.draw([self.m2(xo, 0, yo, nets["WL"]), self.via("V1", xo, yo, nets["WL"])])
            for col, track, pin in ((cols[1], 18, "A"), (cols[2], 20, "B")):
                xa, ya = at(gx(col), track)
                net = nets[pin]
                self.draw([self.m2(xa, ya, s.zone_y[net], net), self.via("V1", xa, ya, net), self.via("V2", xa, s.zone_y[net], net)])
                if net in (f"{s.x}PA0", f"{s.x}RA"):
                    self.marks.setdefault(f"V2 from {net}, a predecoded line, down to a row driver", ("V2",) + self.g(xa, s.zone_y[net]))
        for net, yl in s.zone_y.items():
            self.draw([self.m3(yl, *span[net], net)])
        # the replica row's driver stands apart: its rails bridged to the row's
        for t in (0, 15, 24):
            yy = y_near + h - ty(t)
            self.draw([("M1", self.XR + PAD - 1, yy - MW / 2, rep_x0 - PAD + 1, yy + MW / 2, "VDD" if t == 15 else "VSS")])
        # the strip's VSS rail and the near drivers' beside it: one rail
        for x0, x1 in ((-PAD, self.XR + PAD), (rep_x0 - PAD, rep_x0 + 4 * CPP + PAD)):
            self.draw([("M1", x0, STRIP_Y - MP / 2, x1, STRIP_Y + MP / 2, "VSS")])
        s.rails = [(STRIP_Y, "VSS", 0, self.XR)]
        s.rails += [(y_near + h - ty(t), "VDD" if t == 15 else "VSS", 0, self.XR) for t in (15, 24)]
        s.rails += [(y_far + ty(t), "VDD" if t == 15 else "VSS", 0, self.XR) for t in (0, 15, 24)]
        s.near_vdd = y_near + h - ty(15)

    def columns(self, p):
        """The column circuits, one a bit, left of the array, and the lines up their gate columns."""
        s = self.st[p]
        x = s.x
        _, B, Gr = self.names(p)
        blocks = [PF.colmux(p, k) for k in range(GROUP)]
        lx = lambda col: self.mux_x + gx(col)      # noqa: E731
        ys = {}
        for j in range(self.bits):
            g, k = j // GROUP, j % GROUP
            gj, gg = B(j), Gr(g)
            ksel = gj % GROUP
            bl = ("BL", "BLB") if p == 0 else ("RBL", "RBLB")
            nets = {"BL": f"{bl[0]}{gj}", "BLB": f"{bl[1]}{gj}", "MO": f"{x}MO{gg}", "MOB": f"{x}MOB{gg}", "PREB": f"{x}PREB",
                    "RSB": f"{x}RSB{ksel}", "WSEL": f"WSEL{ksel}", "WD": f"WD{gg}", "WDB": f"WDB{gg}", "VDD": "VDD", "VSS": "VSS",
                    "WG": f"WG{gg}", "WGB": f"WGB{gg}"}
            at = self.place(blocks[k], self.mux_x, j * H, False, j % 2 == 1, f"M{p}_{gj}", nets)
            for net in ("MO", "MOB", "WD", "WDB") + (("WG", "WGB") if p == 0 else ()):
                ys[(j, net)] = at(0, PF.MUX_TRACK[net])[1]
        sel = (lambda k: k) if p == 0 else (lambda k: GROUP - 1 - k)
        s.mux = {f"{x}PREB": lx(PF.MUX_M2["PREB"]), "VDD": lx(PF.MUX_M2["VDD"]), "VSS": lx(PF.MUX_M2["VSS"])}
        for k in range(GROUP):
            s.mux[f"{x}RSB{sel(k)}"] = lx(PF.MUX_M2["RSB"][k])
            if p == 0:
                s.mux[f"WSEL{sel(k)}"] = lx(PF.MUX_M2["WSEL"][k])
        for net, xx in s.mux.items():
            self.line(xx, net)
        s.group_lines = {}
        for g in range(self.width):
            gg = Gr(g)
            # port 0's WG and WGB too: the write-through precharge's NAND gates (sram/periphery.py, through)
            for pin in ("MO", "MOB") + (("WD", "WDB", "WG", "WGB") if p == 0 else ()):
                yy = [ys[(j, pin)] for j in range(g * GROUP, (g + 1) * GROUP)]
                net = f"{x}{pin}{gg}" if pin.startswith("MO") else f"{pin}{gg}"
                self.draw([self.m2(lx(PF.MUX_M2[pin]), min(yy), max(yy), net)])
                s.group_lines[net] = lx(PF.MUX_M2[pin])

    def side_lines(self, p):
        """{net: x} of the lines up the side between the column circuits and the data blocks."""
        x = self.st[p].x
        return {(n if n in ("VDD", "VSS") else f"{x}{n}"): self.side_x[n] for n in SIDE_LINES
                if not (p == 1 and n.startswith(("CK", "WENB")))}

    def data(self, p):
        """Every four bits: a data bit, its sense amplifier, in every fourth a precharge driver; wired."""
        s = self.st[p]
        x = s.x
        _, _, Gr = self.names(p)
        db, grp, pre = PF.databit(), PF.group(), PF.predrv()
        side = self.side_lines(p)
        for net, xx in side.items():
            self.line(xx, net)
        s.lines = {**side, **s.mux}
        for g in range(self.width):
            gg = Gr(g)
            base = g * GROUP * H / MP                   # the four bits' first track
            if p == 0:
                dn = {"DIN": f"DIN0_{gg}", "DOUT": f"DOUT0_{gg}", "CK": "CK", "CKB": "CKB", "WENB": f"WENB{gg * PF.MASKS // self.width}"}
            else:
                dn = {"DIN": "VSS", "DOUT": f"DOUT1_{gg}", "CK": "VSS", "CKB": "VDD", "WENB": "VDD"}
            dn.update({n: f"{x}{n}{gg}" for n in ("WG", "WGB", "DOUTN", "DOUTP")}, VDD="VDD", VSS="VSS")
            gn = {"MO": f"{x}MO{gg}", "MOB": f"{x}MOB{gg}", "WD": f"{x}WD{gg}", "WDB": f"{x}WDB{gg}", "SAE": f"{x}SAE", "PREB": f"{x}PREB", "VDD": "VDD", "VSS": "VSS"}
            gn.update({n: dn[n] for n in ("WG", "WGB", "DOUTN", "DOUTP")})
            placed = [(db, SLOT["databit"], f"DB{p}_{gg}", dn), (grp, SLOT["group"], f"G{p}_{gg}", gn)]
            if g % PREDRV_EVERY == 1:
                placed.append((pre, SLOT["predrv"], f"PD{p}_{gg}", {"PREI": f"{x}PREI", "PREB": f"{x}PREB", "VDD": "VDD", "VSS": "VSS"}))
            terms = {}          # (net, key): [(x, y of the pin, the block's lowest and highest track)]
            for block, t0, inst, nets in placed:
                bx, by = self.data_r - block.w, (base + t0) * MP
                at = self.place(block, bx, by, inst=inst, nets=nets)
                for pin in block.access:
                    net = nets[pin]
                    px, py = self.pin_point(block, at, pin)
                    key = (net, pin) if net in ("VDD", "VSS") else (net, None)
                    terms.setdefault(key, []).append((px, py, (base + t0, base + t0 + block.tracks - 1)))
                for net, runs in block.runs.items():            # its rails, on to the supply lines beside
                    if net in ("VDD", "VSS"):
                        for t, a, b in runs:
                            yy = by + ty(t)
                            self.draw([("M1", bx + b - 1, yy - MW / 2, side[net] + PAD, yy + MW / 2, net), self.via("V1", side[net], yy, net)])
            for (net, _), ts in sorted(terms.items(), key=lambda kv: len(kv[1]) > 1):   # a block's own pins first, then the shared
                ends = []
                if net in s.lines:
                    ends.append(("line", s.lines[net]))
                if net in s.group_lines:
                    ends.append(("line", s.group_lines[net]))
                if net.startswith(("DIN0_", "DOUT0_", "DOUT1_")):
                    ends.append(("edge", self.x_l + PAD))
                if not ends and len(ts) < 2:
                    continue        # nothing to meet (port 1's write lines)
                own = [base + t for t in GAP_TRACKS] if len(ts) > 1 else list(range(round(ts[0][2][0]), round(ts[0][2][1]) + 1))
                pin_t = (ts[0][1] - MP / 2) / MP
                rest = sorted((base + t for t in range(52) if base + t not in own), key=lambda k: abs(k - pin_t))
                cands = own + rest          # its own tracks first, then the nearest of the four bits' others
                self.hookup(net, ts, ends, cands)
            for net, t in POWER_TRACKS.items():         # the supplies: from the spines to the lines
                yy = ty(base + t)
                xs = [self.spine[net], side[net], s.mux[net]]
                self.draw([self.m3(yy, min(xs), max(xs), net), self.via("V3", self.spine[net], yy, net),
                           self.via("V2", side[net], yy, net), self.via("V2", s.mux[net], yy, net)])

    def straps(self, p):
        """The long lines up the side (M2, the bits' whole height) strapped by M4 lines over the column
        circuits and the data blocks, where M4 is free, joined to them in every four bits by M3."""
        s = self.st[p]
        right = self.arr_l - 3 * M4W                     # the straps' right side: clear of the other port's replica line (M4)
        left = self.spine["VSS"] + SPINE_W / 2 + M4W     # and their left
        s.straps = {}
        for name, n in STRAPS:
            net = s.x + name
            if net not in s.lines:
                continue
            w = 2 * M4W * n - M4W
            xc = right - w / 2
            assert xc - w / 2 >= left, "the straps do not fit"
            right = xc - w / 2 - M4W
            self.draw([self.m4(xc, MP / 2, self.YR - MP / 2, net, w)])
            joined = 0
            for g in range(self.width):
                base = round(g * GROUP * H / MP)
                for t in STRAP_TRACKS:
                    y = ty(base + t)
                    items = [self.m3(y, s.lines[net], xc, net), self.via("V2", s.lines[net], y, net), self.via("V3", xc, y, net)]
                    if self.free(items):
                        self.draw(items)
                        joined += 1
                        break
            assert joined >= self.width // 2, f"{net}'s strap joined to its line only {joined} times"
            s.straps[net] = (xc, w, joined)

    def hookup(self, net, terms, ends, tracks):
        """M3 on the first of `tracks` where it fits, M2 from each pin to it; ends: lines it meets (V2) or the macro's side."""
        for t in tracks:
            y = ty(t)
            xs = [px for px, _, _ in terms] + [ex for _, ex in ends]
            items = [self.m3(y, min(xs), max(xs), net)]
            for px, py, _ in terms:
                items += [self.via("V1", px, py, net), self.m2(px, py, y, net), self.via("V2", px, y, net)]
            items += [self.via("V2", ex, y, net) for kind, ex in ends if kind == "line"]
            if self.free(items):
                self.draw(items)
                if net == "DOUT1_5":
                    self.marks.setdefault(f"M3 of {net}, a data output, from its block to its pin", ("M3",) + self.g((min(xs) + max(xs)) / 2, y))
                for kind, ex in ends:
                    if kind == "edge":
                        self.label("M3", net, self.x_l + MW / 2, y, pin=(self.x_l, y - MW / 2, self.x_l + PIN_LEN, y + MW / 2))
                return y
        raise Clash(f"no track for {net} in {tracks[0]}..{tracks[-1]}")

    # -- the controls and their channels -------------------------------------------------------------

    def controls(self, p):
        s = self.st[p]
        x = s.x
        ca, cb = PF.control(p, 0, rows=self.rows), PF.control(p, 1, rows=self.rows)
        xb = (self.XR - cb.w) // CPP * CPP
        xa = self.x_l + 5 * CPP
        assert xa + ca.w <= self.x_r - CPP, "the control's first row is wider than the macro"
        rename = {"EN": f"EN{p}", "WE": "WE0", "CLK": "CLK", "VDD": "VDD", "VSS": "VSS"}

        def net_of(n):
            if n in rename:
                return rename[n]
            if n.startswith("WM"):
                return f"WM0_{n[2:]}"
            if n.startswith("A") and n[1:].isdigit():
                return f"A{p}_{n[1:]}"
            return f"{x}{n}"

        na, nb = {n: net_of(n) for n in ca.pins}, {n: net_of(n) for n in cb.pins}
        s.inputs = [n for n in ca.pins if n in ("CLK", "EN", "WE") or n.startswith("WM") or (n.startswith("A") and n[1:].isdigit())]
        sp = {n: s.strip_at(gx(c), ts[0]) for n, (c, ts) in s.strip.access.items()}
        # channel 1, between the far drivers and the second row: the risers to the predecoded lines, SAE, RBL, PREB
        c1 = {}
        for n in cb.pins:
            if n.startswith(("PA", "PB")) or n == "RA":
                c1[nb[n]] = [("below", cb, xb, n, "riser")]
            elif n in ("SAE", "RBL", "PREB"):
                c1[nb[n]] = [("below", cb, xb, n, None)]
        c1[f"{x}SAE"].append(("line", s.lines[f"{x}SAE"]))
        c1[f"{x}RBL"].append(("point", sp["RBL"]))
        c1[f"{x}PREB"] += [("point", sp["PREB"]), ("line", s.lines[f"{x}PREB"])]
        # channel 2, between the two rows: what they share, the first row's outputs to the lines, PREB
        c2 = {}
        for n in ca.pins:
            if n in s.inputs or n in ("VDD", "VSS"):
                continue
            c2[na[n]] = [("below", ca, xa, n, None)] + ([("line", s.lines[na[n]])] if na[n] in s.lines else [])
        for n in cb.pins:
            if nb[n] in c2 and n not in ("VDD", "VSS", "PREB"):
                c2[nb[n]].append(("above", cb, xb, n, None))
        p1, p2 = self.plan(c1), self.plan(c2)
        top1 = s.y_far
        yb = top1 - (p1[1] + 2) * MP - cb.h
        ya = yb - (p2[1] + 2) * MP - ca.h
        at_b = self.place(cb, xb, yb, inst=f"C{p}B", nets=nb)
        at_a = self.place(ca, xa, ya, inst=f"C{p}A", nets=na)
        ats = {id(ca): at_a, id(cb): at_b}
        self.route(p1, top1, ats, s)
        self.route(p2, yb, ats, s)
        s.ctl = ((ca, xa, ya, at_a, na), (cb, xb, yb, at_b, nb))
        s.y_low = ya - 2.5 * MP          # the lowest this side needs to reach

    def plan(self, chan):
        """A channel's nets' tracks: ({net: level, 0 the top}, how many, {net: [(kind, x, y of the pin or None, riser)]})."""
        terms, spans, above = {}, {}, {}
        for net, ts in chan.items():
            out = []
            for t in ts:
                if t[0] == "line":
                    out.append(("line", t[1], None, False))
                elif t[0] == "point":
                    out.append(("above", t[1][0], t[1][1], False))
                else:
                    side, block, bx, pin, kind = t
                    col, tracks = block.access[pin]
                    out.append((side, bx + gx(col), (block, pin), kind == "riser"))
            terms[net] = out
            xs = [o[1] for o in out]
            spans[net] = (min(xs) - PAD, max(xs) + PAD)
        for n1, t1 in terms.items():        # in one gate column, a pin from above (or a line) higher than one from below
            for n2, t2 in terms.items():
                if n1 != n2 and any(a[0] in ("above", "line") and b[0] == "below" and abs(a[1] - b[1]) < CPP - 1 for a in t1 for b in t2):
                    above.setdefault(n2, set()).add((n1, 2))       # two tracks: the two M2 ends clear each other
        level, count = pack(spans, above)
        return level, count, terms

    def route(self, plan, top, ats, s):
        level, count, terms = plan
        for net, ts in terms.items():
            y = top - MP - MP / 2 - level[net] * MP
            xs = [t[1] for t in ts]
            items = [self.m3(y, min(xs), max(xs), net)]
            for side, xx, where, riser in ts:
                if side == "line":
                    items.append(self.via("V2", xx, y, net))
                    self.line(xx, net, y)
                    continue
                py = where if not isinstance(where, tuple) else self.pin_point(where[0], ats[id(where[0])], where[1])[1]
                items += [self.via("V1", xx, py, net), self.m2(xx, py, y, net), self.via("V2", xx, y, net)]
                if riser:
                    yz = s.zone_y[net]
                    items += [self.via("V3", xx, y, net), self.m4(xx, y, yz, net), self.via("V3", xx, yz, net)]
            self.draw(items)

    def inputs(self, p):
        """The first row's inputs down to the macro's lower side (port 1's: its upper side), and the clock
        along a channel to its riser."""
        s = self.st[p]
        ca, xa, ya, at_a, na = s.ctl[0]
        yc = ya - 1.5 * MP
        cx, cy = self.pin_point(ca, at_a, "CLK")
        xr = self.spine["CLK"] if p == 0 else self.XR - self.spine["CLK"]
        self.draw([self.m3(yc, cx, xr, "CLK"), self.via("V2", cx, yc, "CLK"), self.via("V3", xr, yc, "CLK")])
        s.clk_end = self.g(xr, yc)
        for n in s.inputs:
            px, py = self.pin_point(ca, at_a, n)
            net = na[n]
            if n == "CLK" and p == 1:
                self.draw([self.via("V1", px, py, net), self.m2(px, py, yc, net)])
                continue
            edge = self.y_bottom - self.edge_pad[p]
            self.draw([self.via("V1", px, py, net), ("M2", px - M2W / 2, edge, px + M2W / 2, py + MW / 2 + END, net)])
            self.label("M2", net, px, edge + MW / 2, pin=(px - M2W / 2, edge, px + M2W / 2, edge + PIN_LEN))

    # -- the replica word line's return --------------------------------------------------------------

    def replica_return(self, p):
        """From the replica word line's far end, over the array, back on M4 to the strip's far cells."""
        s = self.st[p]
        x0r, mr = next((x0, m) for r, x0, m in self.local_rows() if r == "R0")
        xl = self.wl_x(p, x0r, mr)
        net = f"REPWL{p}"
        yj = self.YR + MP / 2
        xs, ys = s.strip_at(gx(s.strip.access["RWLF"][0]), 5)
        self.marks.setdefault(f"V3 of {net}, the replica word line's return", ("V3",) + self.g(xs, yj))
        self.draw([self.m2(xl, self.YR - MP, yj, net), self.via("V2", xl, yj, net), self.m3(yj, xl, xs, net),
                   self.via("V3", xs, yj, net), self.m4(xs, ys, yj, net)] + self.stack(xs, ys, "M1", "M4", net))

    # -- power ---------------------------------------------------------------------------------------

    def power(self, p):
        """The spines up this side; stripes over the periphery's rails and stacks of vias down to them."""
        s = self.st[p]
        for net in ("VDD", "VSS"):
            self.draw([self.m4(self.spine[net], self.y_bottom + M4W, self.YR - self.y_bottom - M4W, net, SPINE_W)])
        rails = list(s.rails)
        for block, bx, by, _, _ in s.ctl:
            rails += [(by + ty(0), "VSS", bx, bx + block.w), (by + ty(block.tracks - 1), "VDD", bx, bx + block.w)]
        for y, net, x0, x1 in rails:
            self.draw([self.m5(y, self.x_l, self.x_r, net)] + [self.via("V4", xx, y, net) for xx in (self.spine[net], self.XR - self.spine[net])])
            self.label("M5", net, self.x_l + STRIPE_W, y, pin=(self.x_l, y - STRIPE_W / 2, self.x_r, y + STRIPE_W / 2))
            done, last = 0, -1e9
            for c in range(int(x0 // CPP), int(x1 // CPP)):
                xx = c * CPP + CPP / 2
                near_spine = any(abs(xx - sx) < SPINE_W for k in ("VDD", "VSS") for sx in (self.spine[k], self.XR - self.spine[k]))
                if xx - last < 600 or near_spine:      # (the spine's own via is there: vias of one net need their space too)
                    continue
                items = self.stack(xx, y, "M1", "M5", net)
                if self.free(items):
                    self.draw(items)
                    done, last = done + 1, xx
            assert done, f"no way down to the {net} rail at y = {y}"
        # the strip's VDD: stacks up to M4, and M4 on down to the near drivers' VDD stripe
        y_vdd = STRIP_Y + ty(1)
        done, last = 0, -1e9
        for c in range(0, int(self.XR // CPP)):
            xx = c * CPP + CPP / 2
            if xx - last < 1500:
                continue
            items = self.stack(xx, y_vdd, "M1", "M4", "VDD") + [self.m4(xx, s.near_vdd, y_vdd, "VDD"), self.via("V4", xx, s.near_vdd, "VDD")]
            if self.free(items):
                self.draw(items)
                done, last = done + 1, xx
        assert done, "no way down to the replica strip's VDD"

    def stripes(self):
        """The M5 stripes over the array, joining the two sides' spines (drawn in port 0's frame)."""
        self.frame = 0
        for g in range(self.width):
            for net, t in STRIPES.items():
                y = g * GROUP * H + MP / 2 + MP * t
                self.draw([self.m5(y, self.x_l, self.x_r, net)] + [self.via("V4", xx, y, net) for xx in (self.spine[net], self.XR - self.spine[net])])
                self.label("M5", net, self.x_l + STRIPE_W, y, pin=(self.x_l, y - STRIPE_W / 2, self.x_r, y + STRIPE_W / 2))

    # -- the whole -----------------------------------------------------------------------------------

    def build(self):
        t = time.time()
        self.array()
        for p in (0, 1):
            self.frame = p
            self.st[p].x = "" if p == 0 else "X"
            self.strip(p)
            self.drivers(p)
            self.columns(p)
            self.data(p)
            self.straps(p)
            self.controls(p)
            self.replica_return(p)
        self.y_bottom = min(self.st[p].y_low for p in (0, 1))
        # The height a whole number of placement rows (SITE_H), the edges added in whole M3 tracks so that the
        # data pins stay on them: port 0's side takes the lesser half, port 1's the rest.
        tracks = round((self.YR - 2 * self.y_bottom) / MP)
        extra = -tracks % round(SITE_H / MP)
        self.edge_pad = {0: extra // 2 * MP, 1: (extra - extra // 2) * MP}
        for p in (0, 1):
            self.frame = p
            self.inputs(p)
            self.power(p)
        self.frame = 0
        (x0, y0), (x1, y1) = self.st[0].clk_end, self.st[1].clk_end
        assert abs(x0 - x1) < 1e-6
        self.draw([self.m4(x0, y0, y1, "CLK")])
        self.stripes()
        for (frame, x), low in sorted(self.line_low.items()):       # the lines on down to the channels
            if low < MP:
                self.frame = frame
                self.draw([self.m2(x, low, MP, self.line_net[(frame, x)])])
        self.frame = 0
        self.timing["build"] = time.time() - t
        return self

    def netlist(self):
        pins = sorted(self.named - {"VDD", "VSS"}) + ["VDD", "VSS"]
        return "\n".join(list(self.sub.values()) + [f".subckt {self.name} {' '.join(pins)}"] + self.lines + [f".ends {self.name}"])

    def outline(self):
        return self.x_l, self.y_bottom - self.edge_pad[0], self.x_r, self.YR - self.y_bottom + self.edge_pad[1]

    def gds(self, path=None):
        db = self.db
        for layer, x0, y0, x1, y1 in self.rects:
            self.top.shapes(self.ly.layer(C.GDS[layer], 0)).insert(db.Box(C.nm(x0), C.nm(y0), C.nm(x1), C.nm(y1)))
        for layer, text, x, y in self.labels:
            self.top.shapes(self.ly.layer(C.GDS[layer], 1)).insert(db.Text(text, db.Trans(C.nm(x), C.nm(y))))
        x0, y0, x1, y1 = self.outline()
        self.top.shapes(self.ly.layer(C.GDS["BOUNDARY"], 0)).insert(db.Box(C.nm(x0), C.nm(y0), C.nm(x1), C.nm(y1)))
        self.rects, self.labels = [], []
        path = path or C.OUT / f"{self.name}.gds"
        path.parent.mkdir(parents=True, exist_ok=True)
        opt = db.SaveLayoutOptions()
        opt.write_timestamps = False
        self.ly.write(str(path), opt)
        return path


def lost_pins(ex, sch, name):
    """The netlist's pins that are not a net of the layout reaching a transistor: a pin whose wire to
    its block is cut keeps its label on a floating piece, which the comparison drops and then
    matches the rest without it."""
    pins = sch.split(f".subckt {name} ")[1].splitlines()[0].split()
    named = {n.name: n for n in ex.top.each_net()}
    return [p for p in pins if p not in named or named[p].terminal_count() == 0]


def check(m):
    """The macro's rules and its layout against its netlist. Returns (bad, lines, the extraction)."""
    from . import check as K
    t = time.time()
    gds = m.gds()
    sch = m.netlist()
    (C.OUT / f"{m.name}.sp").write_text(sch + "\n")
    kit, own = K.drc(gds)
    t1 = time.time()
    ex = K.Extracted(gds, top=m.name, join=())
    t2 = time.time()
    ok = ex.compare(sch, C.OUT / f"{m.name}.lvsdb", seeds=C.array_seeds(m.rows, m.bits, pairs=True))
    lost = lost_pins(ex, sch, m.name)
    t3 = time.time()
    x0, y0, x1, y1 = m.outline()
    lines = [f"{m.name}: {(x1 - x0) / 1000:.3f} x {(y1 - y0) / 1000:.3f} um, {len(ex.devices())} transistors "
             f"({sum(1 for l in m.lines if l.startswith('X'))} instances placed); the kit's rules: {kit or 'clean'}; "
             f"with the memory's: {own or 'clean'} ({t1 - t:.0f} s); layout against netlist: {'match' if ok else 'MISMATCH'} "
             f"(extraction {t2 - t1:.0f} s, comparison {t3 - t2:.0f} s, {ex.seen} cells' nets told by place); "
             f"pins on their nets: {'all ' + str(len(m.pins)) if not lost else 'NOT ' + ', '.join(lost[:8])}"]
    m.timing.update(drc=t1 - t, extract=t2 - t1, compare=t3 - t2)
    return (0 if ok and not lost and not kit and not own else 1), lines, ex


def wrong(m):
    """Layouts broken on purpose, each must fail: a shape taken out of a net (the comparison must find
    it), and a wire drawn too near another (the kit's rules must). Returns (bad, lines)."""
    import klayout.db as db
    from . import check as K
    gds = C.OUT / f"{m.name}.gds"
    sch = (C.OUT / f"{m.name}.sp").read_text()
    path = C.OUT / "wrong_macro.gds"
    bad, lines = 0, []
    grid = lambda v: round(v * 2) / 2      # noqa: E731
    for what, (layer, x, y) in sorted(m.marks.items()):
        x, y = grid(x), grid(y)
        K.wrong_layout(gds, layer, (x, y), path)
        ex = K.Extracted(path, top=m.name, join=())
        ok = ex.compare(sch, seeds=C.array_seeds(m.rows, m.bits, pairs=True))
        lost = lost_pins(ex, sch, m.name)
        ok = ok and not lost
        lines.append(f"without the {what}: " + ("MATCH (wrong)" if ok else "a pin off its net: " + ", ".join(lost) if lost else "mismatch, as it should be"))
        bad += ok
    layer, x, y = next(v for k, v in m.marks.items() if k.startswith("M3"))
    x = grid(x)
    ly = db.Layout()
    ly.read(str(gds))
    top = ly.cell(m.name)
    y0 = y + MW / 2 + SPACE["M3"] - 4          # 4 nm too near the data output's M3
    top.shapes(ly.layer(C.GDS["M3"], 0)).insert(db.Box(C.nm(x - 200), C.nm(y0), C.nm(x + 200), C.nm(y0 + MW)))
    ly.write(str(path))
    kit, _ = K.drc(path)
    found = kit.get("M3.S", 0)
    lines.append(f"an M3 wire 4 nm too near the data output: the kit's rules find {kit or 'nothing'}" + ("" if found else " (WRONG)"))
    bad += not found
    path.unlink()
    return bad, lines


def drop(m, ex, char=None):
    """The supplies' drop: each net's wires as resistors (sram/check.py, network), the stripes' ends at
    the macro's sides held, the macro's current drawn at the contacts of the periphery (where the
    switching is), spread evenly. The current: a write on port 0 and a read on port 1 in each of the
    fastest clock's cycles, from the energy the characterization found (char: its JSON), on average
    over the cycle and with that charge drawn in a quarter of it. Returns lines."""
    import json
    import numpy as np
    import scipy.sparse as sp
    import scipy.sparse.csgraph as csgraph
    t = time.time()
    path = char or next(p for p in (C.OUT / "char_128x128_tt.json", C.ROOT / "build" / "sram" / "7nm" / "char_128x128_tt.json") if p.exists())
    ch = json.loads(path.read_text())
    e = ch["energy_fj"]
    e_cycle = (max(e["write0"], e.get("write1", 0)) + max(e["read0"], e["read1"])) * 1e-15
    i_avg = e_cycle / (ch["min_period_ps"] * 1e-12) / ch["vdd"]
    x0, _, x1, _ = m.outline()
    out = [f"supply drop: the current from {path.relative_to(C.ROOT)}: {e_cycle * 1e15:.0f} fJ a cycle of "
           f"{ch['min_period_ps']:.0f} ps at {ch['vdd']} V, {i_avg * 1e3:.2f} mA on average, {4 * i_avg * 1e3:.2f} mA at its peak"]
    for net in ("VDD", "VSS"):
        nodes, res, _, taps = ex.network(ex.top.net_by_name(net))
        n = len(nodes)
        held = [k for k, (l, x, _) in enumerate(nodes) if l == "M5" and min(abs(x * 1e3 - x0), abs(x * 1e3 - x1)) < 1]
        a, b, g = (np.array(v) for v in zip(*[(a, b, 1 / r) for a, b, r in res]))
        lap = sp.coo_matrix((g, (a.astype(int), b.astype(int))), shape=(n, n))
        _, part = csgraph.connected_components(lap, directed=False)
        fed = set(part[held])
        # (A contact on a piece of M1 that meets the rest only through its transistor's diffusion, as the row
        # driver's second VDD piece does, takes no current here: it is fed through its neighbour's contact.)
        outside = [k for k in taps if part[k] in fed and not (0 <= nodes[k][2] * 1e3 <= m.YR and m.arr_l <= nodes[k][1] * 1e3 <= m.arr_r)]
        cut = sum(part[k] not in fed for k in taps)
        v = ex.solve(n, res, {k: i_avg / len(outside) for k in outside}, held)
        worst = int(np.argmax(v))
        l, x, y = nodes[worst]
        out.append(f"{net}: {n} nodes, {len(res)} resistors, {len(held)} held at the stripes' ends; {len(taps)} contacts, "
                   f"{len(outside)} in the periphery carry the current, {cut} on M1 that meets the rest only through a diffusion; worst {v[worst] * 1e3:.2f} mV "
                   f"on average ({4 * v[worst] * 1e3:.2f} at the peak; {100 * 4 * v[worst] / ch['vdd']:.1f} % of the supply), "
                   f"on {l} at ({x:.2f}, {y:.2f}) um")
    m.timing["drop"] = time.time() - t
    out[-1] += f" ({m.timing['drop']:.0f} s)"
    return out


def main():
    args = [a for a in sys.argv[1:] if "=" not in a]
    rows, bits = (int(a) for a in (args[:2] or ["128", "128"]))
    m = Macro(rows, bits).build()
    print(f"built in {m.timing['build']:.0f} s", flush=True)
    bad, lines, ex = check(m)
    print("\n".join(lines), flush=True)
    if "WRONG=0" not in sys.argv:
        b, lines = wrong(m)
        bad += b
        print("\n".join(lines), flush=True)
    if "DROP=0" not in sys.argv:
        print("\n".join(drop(m, ex)), flush=True)
    print("MACRO " + ("OK" if not bad else "BAD"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
