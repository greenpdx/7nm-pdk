"""A larger memory: banks of the 128-row macro (sram/macro.py) side by side, so that no bitline is longer
than 128 cells, with the blocks of sram/bank.py between them; drawn and checked here.

    python3 -m sram.banked banks [rows bits]     (banks 2 or 4; 128 128 by default: 1024 x 32 or 2048 x 32)
                                                 -> build/sram/native/sub10_7nm_sram_1rw1r_<words>x<width>n.gds, checked

The banks are one bank macro (sram/macro.py), placed again and again, a channel between two of them;
every bank keeps its own decoders, timing and column circuits. The address's upper bits pick the bank:
the bank's address bits are A0_9 (and A0_10) for port 0, A1_9 (and A1_10) for port 1, above the bank's own.

As in the bank, port 0 is drawn below and to the left, port 1 the same turned half a turn; for one port,
in its own frame:
  below      the address and control lines across under the banks on M3 (the clock on M6 over its M3
             track, a stack down at each of its pins; from 4 banks on, every line all the banks share,
             the clock with them, on M6 tracks of its own, M4 from each pin's M3 track to it), each
             bank's pins joined to them by M2, the macro's pins under the first bank; under them the
             port's bank control
             (sram/bank.py, bankctl), its bank enables to each bank's enable pin and its select lines
             to the column at the left
  left       the column: for every data bit an output mux (sram/bank.py, outmux) between the banks'
             outputs, the select lines up the column on M4, the macro's data pins at its side
  over       M6 over the banks, between the column and the channels: each bank's output to its mux,
             and port 0's data input from its pin to every bank; in a channel, M4 from M6 to the bank's pins
Power: the banks' M5 stripes go on across the channels and the columns to two M4 spines in each column,
which the bank control's own stripes meet too; every stripe is a supply pin.

The netlist is the bank's (the bank a subcircuit) and the blocks', written by the same calls that place
them; sram/check.py checks the whole as it does the bank.
"""
import os
import sys
import time

from . import bank as BK
from . import cell as C
from . import macro as M
from .block import gx, ty, PAD

MW, M2W, MP, CPP, END, H = C.MW, C.M2W, C.MP, C.CPP, C.END, C.H
GROUP, PIN_LEN, SITE_H, M4W, SPINE_W, STRIPE_W = M.GROUP, M.PIN_LEN, M.SITE_H, M.M4W, M.SPINE_W, M.STRIPE_W
TRACKS = round(GROUP * H / MP)  # M3 tracks in a data bit's four bits (52)
CHANNEL = 12 * CPP              # between two banks
M4P = 54.0                      # M4's pitch, for the column's lines
M6W, M6P = 54.0, 108.0          # M6's width and pitch: 13 tracks to a data bit
M6_FIRST = 2                    # a port's first M6 track in a data bit's 13 (port 1's, turned, are the upper ones)
EDGE = 1500.0                   # nm: a bank's shapes this near its sides go into the register
MUX_T0 = 8                      # the output mux's lowest track in its data bit's 52
DIN_T, DOUT_T = 1, 3            # the bank's data pins' tracks in a data bit's 52 (port 1's turned: the same in its frame)
DIN_X, DOUT_X = 162.0, 81.0     # a channel's M4 for a bank's data input and output: this far out from the bank's side
UPPER_BANKS = 4                 # from this many banks on, the lines all the banks share cross them on M6 (strip_plan)


class Banked(M.Macro):
    def __init__(self, banks, rows=128, bits=128, name=None):
        self.banks, self.nb = banks, BK.bits_for(banks)
        t = time.time()
        bk = M.Macro(rows, bits).build()
        super().__init__(rows, bits, name or f"{C.LIB}_1rw1r_{rows * GROUP * banks}x{bits // GROUP}n")
        self.bk = bk
        self.words = bk.words * banks
        self.b_out = bk.outline()
        bx_l, by_b, bx_r, by_t = self.b_out
        assert abs(bx_r - (bk.XR - bx_l)) < 1e-6, "the bank is not turned into itself"
        self.X = [b * (bx_r - bx_l + CHANNEL) for b in range(banks)]
        self.XR, self.YR = self.X[-1] + bk.XR, bk.YR       # port 1's frame: (XR - x, YR - y)
        self.na = sum(1 for n in bk.pins if n.startswith("A0_"))
        self.timing = {"bank": time.time() - t}
        self.mux, self.bc = BK.outmux(banks), BK.bankctl(banks)

    # -- the banks -----------------------------------------------------------------------------------

    def bank_net(self, b, n):
        """Bank b's net n, as the macro names it."""
        if n in ("VDD", "VSS", "CLK", "WE0") or n.startswith(("A0_", "A1_", "DIN0_", "WM0_")):
            return n
        if n in ("EN0", "EN1"):
            return f"E{n[2]}_{b}"
        return f"B{b}_{n}"

    def phys(self, k):
        """The bank that is this frame's k-th from the column."""
        return k if self.frame == 0 else self.banks - 1 - k

    def load_banks(self):
        """The bank's layout read in, its labels taken out of it (every bank would name its nets alike)
        and put back on each bank's place under the macro's names; the banks placed; their shapes near
        their sides entered in the register."""
        db, bk, ly = self.db, self.bk, self.ly
        # this build's own copy (another banked build may be writing its own at the same time), gone once read
        path = bk.gds(C.OUT / f"{bk.name}_bank.{os.getpid()}.gds")
        ly.read(str(path))
        path.unlink()
        cell = ly.cell(bk.name)
        texts = []
        for lname, num in C.GDS.items():
            li = ly.find_layer(num, 1)
            if li is None or li < 0:
                continue
            it = cell.begin_shapes_rec(li)
            while not it.at_end():
                s = it.shape()
                if s.is_text():
                    tx = s.text.transformed(it.trans())
                    texts.append((lname, tx.string, tx.x * C.DBU * 1000, tx.y * C.DBU * 1000))
                it.next()
            for ci in [cell.cell_index()] + list(cell.called_cells()):
                ly.cell(ci).shapes(li).clear()
        self.sub["bank"] = bk.netlist()
        head = next(l for l in self.sub["bank"].splitlines() if l.startswith(f".subckt {bk.name} "))
        bank_pins = head.split()[2:]
        bx_l, by_b, bx_r, by_t = self.b_out
        near = set()
        for (layer, _, _), shapes in bk.reg.grid.items():
            for r, net in shapes:
                if r[0] < bx_l + EDGE or r[2] > bx_r - EDGE or r[1] < by_b + EDGE or r[3] > by_t - EDGE:
                    near.add((layer, r, net))
        for b in range(self.banks):
            xb = self.X[b]
            self.top.insert(db.CellInstArray(cell.cell_index(), db.Trans(C.nm(xb), 0)))
            self.lines.append(f"XB{b} {' '.join(self.bank_net(b, n) for n in bank_pins)} {bk.name}")
            self.labels += [(layer, self.bank_net(b, text), x + xb, y) for layer, text, x, y in texts]
            for layer, r, net in near:
                self.reg.add(layer, (r[0] + xb, r[1], r[2] + xb, r[3]), self.bank_net(b, net), check=False)
        self.n_texts, self.n_near = len(texts), len(near)

    def pins_of(self, b, test):
        """Bank b's pins that test(name, layer) passes: [(name, layer, rect in this frame)]."""
        out = []
        for n, shapes in self.bk.pins.items():
            for layer, (x0, y0, x1, y1) in shapes:
                if test(n, layer):
                    out.append((n, layer, self.grect(x0 + self.X[b], y0, x1 + self.X[b], y1)))
        return out

    def bank_left(self, k):
        """This frame's k-th bank's left side."""
        return self.X[k] + self.b_out[0]

    def bank_low(self):
        """The banks' lower side in this frame."""
        _, by_b, _, by_t = self.b_out
        return by_b if self.frame == 0 else self.YR - by_t

    # -- the column ----------------------------------------------------------------------------------

    def column_x(self):
        """The column's places (the same in either frame): the mux, the M4 lines, the spines, the side."""
        n = self.banks
        self.mux_x = self.bank_left(0) - 4 * CPP - self.mux.w
        slot = lambda i: self.mux_x - 81.0 - M4P * i       # noqa: E731
        self.slot = {"DIN": slot(0), "CLK": slot(2 * n)}
        for k in range(1, n):
            self.slot[f"D{k}"] = slot(k)
        for b in range(n):
            self.slot[f"S{b}"] = slot(n + b)
        vss = self.slot["CLK"] - M4W / 2 - M4W - SPINE_W / 2
        self.spine = {"VSS": vss, "VDD": vss - SPINE_W - M4W}
        left = self.spine["VDD"] - SPINE_W
        k = -(-(self.XR - 2 * left) // CPP)                # the width a whole number of gate pitches
        self.x_left = (self.XR - k * CPP) / 2
        # The banks' M2 pins on the routing tracks, half a gate pitch off the grid counted from the outline's
        # left side: one pitch more makes that side half a pitch further left.
        ref = next((r[0] + r[2]) / 2 for _, layer, r in self.pins_of(0, lambda nm, layer: layer == "M2"))
        if abs(((ref - self.x_left - CPP / 2) / CPP) % 1) > 1e-6:
            k += 1
            self.x_left = (self.XR - k * CPP) / 2
        assert abs(((ref - self.x_left - CPP / 2) / CPP) % 1) < 1e-6, "the banks' pins cannot be on the tracks"
        self.x_right = self.XR - self.x_left

    def m6(self, y, x0, x1, net):
        lo, hi = min(x0, x1), max(x0, x1)
        return ("M6", lo - M6W / 2, y - M6W / 2, hi + M6W / 2, y + M6W / 2, net)

    def down6(self, x, y6, y3, net):
        """From M6 at (x, y6) down to M3 at (x, y3): vias, M5's pad, M4."""
        return [self.via("V5", x, y6, net), self.pad("M5", x, y6, net), self.via("V4", x, y6, net),
                self.m4(x, y6, y3, net), self.via("V3", x, y3, net)]

    def hook(self, net, px, py, x_end, tracks, extra=None):
        """A block's pin (M1 at px, py) by M2 to M3 on the first of tracks where it fits, M3 on to x_end;
        extra(y): more shapes for that track. Returns the track's y."""
        for t in tracks:
            y = ty(t)
            items = [self.via("V1", px, py, net), self.m2(px, py, y, net), self.via("V2", px, y, net), self.m3(y, px, x_end, net)]
            items += extra(y) if extra else []
            if self.free(items):
                self.draw(items)
                return y
        raise M.Clash(f"no track for {net} in {tracks[0]}..{tracks[-1]}")

    def column(self, p):
        """Every data bit's output mux, its inputs from the banks, its output to the macro's side; port 0's
        data inputs from the side to every bank."""
        n, mux = self.banks, self.mux
        bl = [self.bank_left(k) for k in range(n)]
        for b in range(n):                                  # the select lines up the column
            self.draw([self.m4(self.slot[f"S{b}"], self.s_low[p][b], self.YR - MP / 2, f"S{p}_{b}")])
        outs = {}                                           # a data bit (this frame's) -> its name
        for name, _, r in self.pins_of(self.phys(0), lambda nm, layer: nm.startswith(f"DOUT{p}_")):
            g = int(r[1] // (GROUP * H))
            assert abs((r[1] + r[3]) / 2 - ty(g * TRACKS + DOUT_T)) < 1e-6, (name, r)
            outs[g] = name.split("_")[1]
        for g in range(self.width):
            gg, base = outs[g], g * TRACKS
            y0 = g * GROUP * H
            m6y = lambda idx: y0 + M6P / 2 + M6P * (M6_FIRST + idx)    # noqa: E731
            nets = {f"D{b}": f"B{b}_DOUT{p}_{gg}" for b in range(n)}
            nets.update({f"S{b}": f"S{p}_{b}" for b in range(n)}, Y=f"DOUT{p}_{gg}", VDD="VDD", VSS="VSS")
            by = (base + MUX_T0) * MP
            at = self.place(mux, self.mux_x, by, inst=f"OM{p}_{gg}", nets=nets)
            for net, runs in mux.runs.items():              # the rails, on to the spines
                if net in ("VDD", "VSS"):
                    for t, a, _ in runs:
                        yy = by + ty(t)
                        sx = self.spine[net]
                        self.draw([("M1", sx - PAD, yy - MW / 2, self.mux_x + a + 1, yy + MW / 2, net)] + self.stack(sx, yy, "M1", "M4", net))
            own = list(range(base + MUX_T0, base + MUX_T0 + mux.tracks))
            pin_t = lambda py: round((py - MP / 2) / MP)   # noqa: E731
            if p == 0:                                      # the data input: the side to the first bank, M6 on to the others
                y1, y6 = ty(base + DIN_T), m6y(0)
                net = f"DIN0_{gg}"
                xs = self.slot["DIN"]
                self.draw([self.m3(y1, self.x_left, bl[0] + MW, net)] + self.down6(xs, y6, y1, net)
                          + [self.m6(y6, xs, bl[-1] - DIN_X, net)])
                self.label("M3", net, self.x_left + MW / 2, y1, pin=(self.x_left, y1 - MW / 2, self.x_left + PIN_LEN, y1 + MW / 2))
                for k in range(1, n):
                    xc = bl[k] - DIN_X
                    self.draw(self.down6(xc, y6, y1, net) + [self.m3(y1, xc, bl[k] + MW, net)])
            for pin in mux.pins:
                if pin in ("VDD", "VSS"):
                    continue
                net = nets[pin]
                px, py = self.pin_point(mux, at, pin)
                near = sorted(range(base + 4, base + TRACKS - 4), key=lambda t: (t not in own, abs(t - pin_t(py))))
                if pin[0] == "D":
                    k = next(k for k in range(n) if self.phys(k) == int(pin[1:]))
                    if k == 0:                              # the first bank's output: on its own track, straight in
                        self.hook(net, px, py, bl[0] + MW, [base + DOUT_T])
                        continue
                    xs, xc, y6, y3 = self.slot[f"D{k}"], bl[k] - DOUT_X, m6y(k), ty(base + DOUT_T)
                    self.hook(net, px, py, xs, near, lambda y: self.down6(xs, y6, y, net))
                    self.draw([self.m6(y6, xs, xc, net)] + self.down6(xc, y6, y3, net) + [self.m3(y3, xc, bl[k] + MW, net)])
                    if p == 0 and g == 0 and k == 1:
                        self.marks[f"V5 of {net}, a bank's output, in its channel"] = ("V5",) + self.g(xc, y6)
                elif pin[0] == "S":
                    xs = self.slot[pin]
                    y = self.hook(net, px, py, xs, near, lambda y: [self.via("V3", xs, y, net)])
                    if p == 0 and g == 0 and pin == "S0":
                        self.marks[f"V3 of {net}, a select line, at its mux"] = ("V3",) + self.g(xs, y)
                else:                                       # Y: the macro's output pin
                    y = self.hook(net, px, py, self.x_left, near)
                    self.label("M3", net, self.x_left + MW / 2, y, pin=(self.x_left, y - MW / 2, self.x_left + PIN_LEN, y + MW / 2))

    # -- the strip below -----------------------------------------------------------------------------

    def strip_plan(self, p):
        """This frame's lines under the banks: {net: [(kind, x or pin)]}, the bank control's place."""
        n, bc = self.banks, self.bc
        y_e = self.bank_low()
        terms = {}
        for k in range(n):
            b = self.phys(k)
            for name, layer, r in self.pins_of(b, lambda nm, layer: layer == "M2"):
                if abs(r[1] - y_e) > 1e-6:
                    continue                                # the other port's
                net = self.bank_net(b, name)
                through = k == 0 and not name.startswith("EN")
                terms.setdefault(net, []).append(("through" if through else "above", (r[0] + r[2]) / 2))
        x_bc = max(x for ts in terms.values() for kind, x in ts if kind == "through") + 4 * CPP
        x_bc = -(-x_bc // CPP) * CPP
        # A pin of the macro's own on an M2 routing track: half a gate pitch off the gate grid, counted from the
        # outline's left side (the width is a whole number of pitches, so port 1's, turned, are on tracks too).
        on_track = lambda x: self.x_left + CPP / 2 + CPP * -(-(x - self.x_left - CPP / 2) // CPP)    # noqa: E731
        x_pin = on_track(x_bc + bc.w + 4 * CPP)
        nets = {"CLK": "CLK", "EN": f"EN{p}", "VDD": "VDD", "VSS": "VSS"}
        nets.update({f"B{i}": f"A{p}_{self.na + i}" for i in range(self.nb)})
        nets.update({f"S{b}": f"S{p}_{b}" for b in range(n)})
        nets.update({f"E{b}": f"E{p}_{b}" for b in range(n)})
        for pin, net in nets.items():
            if net in ("VDD", "VSS"):
                continue
            terms.setdefault(net, []).append(("below", pin))
            if pin == "EN" or pin.startswith("B"):
                terms[net].append(("edge", x_pin))
                x_pin += 2 * CPP
            elif pin.startswith("S"):
                terms[net].append(("riser", self.slot[pin]))
        clk_x = self.slot["CLK"] if p == 0 else self.XR - self.slot["CLK"]
        terms["CLK"].append(("riser", clk_x))
        order = sorted(terms, key=lambda nm: (nm.startswith(("S", "E")) or nm == "CLK", nm))
        y_t = {net: y_e - (2 + i) * MP for i, net in enumerate(order)}
        y_bc = min(y_t.values()) - MP / 2 - MP - bc.h
        need = y_e - (y_bc - 2 * MP)
        # From UPPER_BANKS banks on, every line that reaches all the banks from the macro's pin (the address bits
        # the banks share, WE0, WM0, the clock) crosses them on M6, each on its own M6 track (108 nm apart, down
        # from the banks' side, none where its M5 pad would meet the bank control's M5 stripes); the strip as
        # high as they need.
        y6 = {}
        if n >= UPPER_BANKS:
            rails = (y_bc + ty(0), y_bc + ty(bc.tracks - 1))
            near = STRIPE_W / 2 + M.SPACE["M5"] + M.METAL_PAD["M5"][1] / 2
            y = y_e - M6P / 2
            up = [nm for nm, ts in terms.items() if nm == "CLK" or any(kind == "through" for kind, _ in ts)]
            # the clock on the track nearest the banks (the shortest M4 from its M3 track at every bank), then the
            # others in their M3 tracks' order
            for net in sorted(up, key=lambda nm: (nm != "CLK", -y_t[nm])):
                while any(abs(y - r) < near for r in rails):
                    y -= M6P
                y6[net], y = y, y - M6P
            need = max(need, y_e - (min(y6.values()) - M6P / 2))
        return {"terms": terms, "y": y_t, "y6": y6, "x_bc": x_bc, "y_bc": y_bc, "nets": nets, "need": need}

    def strip(self, p):
        plan, bc = self.plans[p], self.bc
        y_e = self.bank_low()
        edge = y_e - self.S
        at = self.place(bc, plan["x_bc"], plan["y_bc"], inst=f"BC{p}", nets=plan["nets"])
        for net, ts in plan["terms"].items():
            y = plan["y"][net]
            xs, items = [], []
            for kind, what in ts:
                if kind == "below":
                    x, py = self.pin_point(bc, at, what)
                    items += [self.via("V1", x, py, net), self.m2(x, py, y, net), self.via("V2", x, y, net)]
                elif kind == "above":
                    x = what
                    items += [self.m2(x, y, y_e, net), self.via("V2", x, y, net)]
                    if p == 0 and net == "E0_1":
                        self.marks[f"V2 of {net}, a bank's enable, at the bank"] = ("V2",) + self.g(x, y)
                elif kind == "through":
                    x = what
                    items += [("M2", x - M2W / 2, edge, x + M2W / 2, y_e + MW / 2 + END, net), self.via("V2", x, y, net)]
                    self.label("M2", net, x, edge + MW / 2, pin=(x - M2W / 2, edge, x + M2W / 2, edge + PIN_LEN))
                elif kind == "edge":
                    x = what
                    items += [("M2", x - M2W / 2, edge, x + M2W / 2, y + MW / 2 + END, net), self.via("V2", x, y, net)]
                    self.label("M2", net, x, edge + MW / 2, pin=(x - M2W / 2, edge, x + M2W / 2, edge + PIN_LEN))
                else:                                       # riser: V3 to an M4 line
                    x = what
                    items.append(self.via("V3", x, y, net))
                xs.append(x)
            if net in plan["y6"]:
                # Each terminal from its M3 track up to the net's M6 track: an M3 pad under its V2 (or the riser's
                # V3), M4 along the terminal (M4's own way) to the M6 track, an M5 pad between V4 and V5.
                y6 = plan["y6"][net]
                for x in xs:
                    items += [self.pad("M3", x, y, net), self.via("V3", x, y, net), self.m4(x, y, y6, net),
                              self.via("V4", x, y6, net), self.pad("M5", x, y6, net), self.via("V5", x, y6, net)]
                items.append(self.m6(y6, min(xs), max(xs), net))
                if not self.free(items):
                    raise M.Clash(f"{net}: its way up to its M6 track at y = {y6:.0f} meets another net")
                self.draw(items)
                if p == 0 and net == "CLK":                 # its only way to the clock: no M3 runs beside the M6
                    x_bc = next(x for (kind, _), x in zip(ts, xs) if kind == "below")
                    self.marks["V5 of CLK, the clock's M6 at the bank control"] = ("V5",) + self.g(x_bc, y6)
            elif net == "CLK":
                # The clock across the banks on M6 (about 5 ohm a um), not on its M3 track (about 190): at each
                # terminal its V2 (or the riser's V3) on an M3 pad, and a stack up to the M6 line over the track.
                for x in xs:
                    items += [self.pad("M3", x, y, net)] + self.stack(x, y, "M3", "M6", net)
                self.draw(items + [self.m6(y, min(xs), max(xs), net)])
                if p == 0:                                  # its only way to the clock: no M3 runs beside the M6
                    x_bc = next(x for (kind, _), x in zip(ts, xs) if kind == "below")
                    self.marks["V5 of CLK, the clock's M6 at the bank control"] = ("V5",) + self.g(x_bc, y)
            else:
                self.draw([self.m3(y, min(xs), max(xs), net)] + items)
        self.s_low[p] = {b: plan["y"][f"S{p}_{b}"] for b in range(self.banks)}
        self.clk_y[p] = plan["y"]["CLK"]
        self.rails[p] = [(plan["y_bc"] + ty(0), "VSS", plan["x_bc"], plan["x_bc"] + bc.w),
                         (plan["y_bc"] + ty(bc.tracks - 1), "VDD", plan["x_bc"], plan["x_bc"] + bc.w)]

    # -- power ---------------------------------------------------------------------------------------

    def stripe(self, y, net, w=STRIPE_W):
        """An M5 stripe across the whole macro (this frame's y) on the four spines; a supply pin."""
        xs = (self.spine[net], self.XR - self.spine[net])
        self.draw([self.m5(y, self.x_left, self.x_right, net, w)] + [self.via("V4", x, y, net) for x in xs])
        self.label("M5", net, self.x_left + STRIPE_W, y, pin=(self.x_left, y - w / 2, self.x_right, y + w / 2))

    def power(self, p):
        bot, top = self.outline()[1], self.outline()[3]
        for net in ("VDD", "VSS"):
            self.draw([self.m4(self.spine[net], (bot if p == 0 else self.YR - top) + M4W, (top if p == 0 else self.YR - bot) - M4W, net, SPINE_W)])
        for y, net, x0, x1 in self.rails[p]:
            self.stripe(y, net)
            done, last = 0, -1e9
            for c in range(int(x0 // CPP), int(x1 // CPP)):
                xx = c * CPP + CPP / 2
                if xx - last < 600:
                    continue
                items = self.stack(xx, y, "M1", "M5", net)
                if self.free(items):
                    self.draw(items)
                    done, last = done + 1, xx
            assert done, f"no way down to the bank control's {net} rail at y = {y}"

    # -- the whole -----------------------------------------------------------------------------------

    def build(self):
        t = time.time()
        self.load_banks()
        self.column_x()
        self.plans, self.s_low, self.clk_y, self.rails = {}, {}, {}, {}
        for p in (0, 1):
            self.frame = p
            self.plans[p] = self.strip_plan(p)
        self.S = -(-max(pl["need"] for pl in self.plans.values()) // SITE_H) * SITE_H
        for p in (0, 1):
            self.frame = p
            self.strip(p)
        for p in (0, 1):
            self.frame = p
            self.column(p)
        self.frame = 0
        self.draw([self.m4(self.slot["CLK"], self.clk_y[0], self.YR - self.clk_y[1], "CLK")])
        for p in (0, 1):
            self.frame = p
            self.power(p)
        self.frame = 0
        for net in ("VDD", "VSS"):                          # the banks' stripes on across the channels and columns
            for layer, (x0, y0, x1, y1) in self.bk.pins[net]:
                assert layer == "M5"
                self.stripe((y0 + y1) / 2, net, y1 - y0)
        self.timing["build"] = time.time() - t
        return self

    def outline(self):
        _, by_b, _, by_t = self.b_out
        return self.x_left, by_b - self.S, self.x_right, by_t + self.S


def check(m):
    """As sram/macro.py's check, every bank's cells told to the comparison. Returns (bad, lines, the extraction)."""
    from . import check as K
    t = time.time()
    gds = m.gds()
    sch = m.netlist()
    (C.OUT / f"{m.name}.sp").write_text(sch + "\n")
    kit, own = K.drc(gds)
    t1 = time.time()
    ex = K.Extracted(gds, top=m.name, join=())
    t2 = time.time()
    seeds = [s for b in range(m.banks) for s in C.array_seeds(m.rows, m.bits, x0=m.X[b], prefix=f"B{b}.", pairs=True)]
    ok = ex.compare(sch, C.OUT / f"{m.name}.lvsdb", seeds=seeds)
    lost = M.lost_pins(ex, sch, m.name)
    t3 = time.time()
    x0, y0, x1, y1 = m.outline()
    lines = [f"{m.name}: {m.banks} banks of {m.bk.name}, {(x1 - x0) / 1000:.3f} x {(y1 - y0) / 1000:.3f} um, {len(ex.devices())} transistors; "
             f"the kit's rules: {kit or 'clean'}; with the memory's: {own or 'clean'} ({t1 - t:.0f} s); layout against netlist: "
             f"{'match' if ok else 'MISMATCH'} (extraction {t2 - t1:.0f} s, comparison {t3 - t2:.0f} s, {ex.seen} of {len(seeds)} cells' nets told by place); "
             f"pins on their nets: {'all ' + str(len(m.pins)) if not lost else 'NOT ' + ', '.join(lost[:8])}"]
    m.timing.update(drc=t1 - t, extract=t2 - t1, compare=t3 - t2)
    return (0 if ok and not lost and not kit and not own else 1), lines, ex


def wrong(m):
    """Layouts and a netlist wrong on purpose, each must fail: a shape of the glue taken out (the
    comparison must find it), two select lines swapped at a mux in the netlist. Returns (bad, lines)."""
    from . import check as K
    gds = C.OUT / f"{m.name}.gds"
    sch = (C.OUT / f"{m.name}.sp").read_text()
    path = C.OUT / "wrong_banked.gds"
    seeds = [s for b in range(m.banks) for s in C.array_seeds(m.rows, m.bits, x0=m.X[b], prefix=f"B{b}.", pairs=True)]
    bad, lines = 0, []
    grid = lambda v: round(v * 2) / 2      # noqa: E731
    assert len(m.marks) == 4, sorted(m.marks)
    for what, (layer, x, y) in sorted(m.marks.items()):
        K.wrong_layout(gds, layer, (grid(x), grid(y)), path)
        ex = K.Extracted(path, top=m.name, join=())
        ok = ex.compare(sch, seeds=seeds)
        lost = M.lost_pins(ex, sch, m.name)
        ok = ok and not lost
        lines.append(f"without the {what}: " + ("MATCH (wrong)" if ok else "a pin off its net: " + ", ".join(lost) if lost else "mismatch, as it should be"))
        bad += ok
    path.unlink()
    line = next(l for l in sch.splitlines() if l.startswith("XOM0_0 "))
    w = line.split()
    n = m.banks
    w[1 + n], w[2 + n] = w[2 + n], w[1 + n]          # the pins: D0.., S0.., Y, VDD, VSS
    swapped = sch.replace(line, " ".join(w), 1)
    ok = K.Extracted(gds, top=m.name, join=()).compare(swapped, seeds=seeds)
    lines.append("netlist: two select lines swapped at a mux: " + ("MATCH (wrong)" if ok else "mismatch, as it should be"))
    bad += ok
    return bad, lines


def main():
    args = [a for a in sys.argv[1:] if "=" not in a]
    banks = int(args[0]) if args else 2
    rows, bits = (int(a) for a in (args[1:3] or ["128", "128"]))
    m = Banked(banks, rows, bits).build()
    print(f"built in {m.timing['build']:.0f} s (the bank {m.timing['bank']:.0f} s; {m.n_texts} bank labels, {m.n_near} bank shapes near its sides)", flush=True)
    bad, lines, ex = check(m)
    print("\n".join(lines), flush=True)
    if "WRONG=0" not in sys.argv:
        b, lines = wrong(m)
        bad += b
        print("\n".join(lines), flush=True)
    print("BANKED " + ("OK" if not bad else "BAD"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
