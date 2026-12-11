"""The memory's periphery drawn on this node: a block of transistors from a short description.

A block is drawn as the bit cell is (sram/cell.py): gates up the page on the gate pitch, active
strips across, LI on every source and drain between two gates, M1 across on its tracks. Its
description says where each transistor is and which track each net has; the shapes follow:

    b = Block("inv", cols=1, tracks=6)
    b.strip("p", "p", at=4, w=24)            # an active strip: PMOS, centred on track 4, 24 nm sheets
    b.strip("n", "n", at=1, w=12)
    b.mos("p", 0, "A", "VDD", "Y")           # on strip p, gate column 0: gate A, left VDD, right Y
    b.mos("n", 0, "A", "VSS", "Y")
    b.wire("VDD", 5); b.wire("VSS", 0); b.wire("A", 2); b.wire("Y", 3)

    column k's gate is at x = (k + 1/2) gate pitches, its left source or drain's LI at k pitches
    a strip    is active area wherever it has transistors; next to each other they share an LI, and
               must then have the same net there; a column left out breaks the strip
    a gate     reaches from its transistors (all of one column with the same gate net are one gate)
               to its net's track, where a CB joins it to M1
    an LI      reaches from its source or drain to its net's nearest track, where a CA joins it to
               M1; two of a net in one column that reach the same track are a strap
    a wire     is M1 on the net's track from its first contact to its last, or as far as told
    a net with no wire has no contact: a node between two transistors in series

Nothing here knows whether two nets collide. The block is then checked as the cell is
(sram/check.py): the rules, and the layout against the netlist this same description gives. A
gate drawn across another strip, two nets on one track, an LI over the wrong drain: each is a
mismatch or a rule broken, found there.
"""
from . import cell as C

CPP, LG, MP, MW, LIW, EXT, END = C.CPP, C.LG, C.MP, C.MW, C.LIW, C.EXT, C.END
PAD = MW / 2 + END          # M1 from a contact's centre to its end
CB_PAST = 3.0               # a gate past its contact
ty = C.ty


def lx(k):
    """LI column k's centre."""
    return k * CPP


def gx(k):
    """Gate column k's centre: also an M2 track."""
    return k * CPP + CPP / 2


class Block:
    def __init__(self, name, cols, tracks):
        self.name, self.cols, self.tracks = name, cols, tracks
        self.w, self.h = cols * CPP, tracks * MP
        self.strips, self.devs, self.wires, self.pins, self.ties = {}, [], {}, [], []
        self.told, self.jumps = {}, []
        self.more = C.Shapes()          # shapes drawn by hand, added as they are
        self.more_devs = []             # and transistors they make: (kind, d, g, s, w)

    def strip(self, key, kind, at, w):
        """An active strip: kind "n" or "p", centred on track `at` (a half is between two), sheet width w nm."""
        self.strips[key] = (kind, ty(at), w)

    def mos(self, strip, col, g, a, b, w=None, gt=None, at=None, bt=None):
        """A transistor on `strip` under gate column `col`: gate net g, a on its left, b on its right.
        gt, at, bt: the track its gate, its left and its right are joined to M1 on, where the nearest of the
        net's is not the one meant."""
        self.devs.append((strip, col, g, a, b, w or self.strips[strip][2]))
        self.told[len(self.devs) - 1] = (gt, at, bt)

    def jump(self, net, col, tracks):
        """M2 up gate column `col` joining the net's M1 on `tracks`."""
        self.jumps.append((net, col, sorted(tracks)))

    def wire(self, net, track, x0=None, x1=None):
        """The net's M1: on `track`, from its first contact to its last, or from x0 to x1 (nm) where given.
        A net may have wires on several tracks: each gate and LI is joined to the nearest."""
        self.wires.setdefault(net, []).append((track, x0, x1))

    def tie(self, net, col, t0, t1):
        """An LI in column `col` from track t0 to t1, joined to the net's M1 on both: two wires of a net made one."""
        self.ties.append((net, col, t0, t1))

    def pin(self, *nets):
        self.pins += [n for n in nets if n not in self.pins]

    # -- the shapes ----------------------------------------------------------------------------

    def _tracks(self, net):
        return [t for t, _, _ in self.wires.get(net, [])]

    def shapes(self, labels=True):
        s = C.Shapes()
        li = LIW / 2
        contacts = {}       # net: {track: [x]}
        # active: one box a transistor, the first and last of a run out to their LI's far edge
        by_strip = {}
        for strip, col, g, a, b, w in self.devs:
            by_strip.setdefault(strip, {})[col] = (g, a, b, w)
        for strip, at in by_strip.items():
            kind, yc, _ = self.strips[strip]
            for col in sorted(at):
                g, a, b, w = at[col]
                if col - 1 in at:
                    assert at[col - 1][2] == a, f"{self.name}: strip {strip}, columns {col - 1} and {col} share an LI but not a net"
                x0 = lx(col) - (0 if col - 1 in at else li)
                x1 = lx(col + 1) + (0 if col + 1 in at else li)
                s.box("ACTIVE", x0, yc - w / 2, x1, yc + w / 2)
                if kind == "p":
                    s.box("PSEL", lx(col) - li - EXT, yc - w / 2 - EXT, lx(col + 1) + li + EXT, yc + w / 2 + EXT)
        # gates: per column and net, from the transistors to the net's nearest track
        gates = {}
        for i, (strip, col, g, a, b, w) in enumerate(self.devs):
            yc = self.strips[strip][1]
            key = (col, g, self.told[i][0])
            lo, hi = gates.get(key, (yc, yc))
            gates[key] = (min(lo, yc - w / 2 - EXT), max(hi, yc + w / 2 + EXT))
        for (col, g, told), (lo, hi) in gates.items():
            for t in ([told] if told is not None else self._near(g, lo, hi)):
                lo, hi = min(lo, ty(t) - MW / 2 - CB_PAST), max(hi, ty(t) + MW / 2 + CB_PAST)
                s.at("CB", gx(col), ty(t), LG, MW)
                contacts.setdefault(g, {}).setdefault(t, []).append(gx(col))
            s.box("GATE", gx(col) - LG / 2, lo, gx(col) + LG / 2, hi)
        # LI: each source and drain's, from it to the net's nearest track (two of a net that meet there are a strap)
        for i, (strip, col, g, a, b, w) in enumerate(self.devs):
            yc = self.strips[strip][1]
            for k, net, told in ((col, a, self.told[i][1]), (col + 1, b, self.told[i][2])):
                lo, hi = yc - w / 2, yc + w / 2
                for t in ([told] if told is not None else self._near(net, lo, hi)):
                    lo, hi = min(lo, ty(t) - MW / 2), max(hi, ty(t) + MW / 2)
                    if lx(k) not in contacts.setdefault(net, {}).setdefault(t, []):
                        s.at("CA", lx(k), ty(t), MW, MW)
                        contacts[net][t].append(lx(k))
                    s.box("LI", lx(k) - li, lo, lx(k) + li, hi)
        for net, k, t0, t1 in self.ties:
            s.box("LI", lx(k) - li, ty(min(t0, t1)) - MW / 2, lx(k) + li, ty(max(t0, t1)) + MW / 2)
            for t in (t0, t1):
                s.at("CA", lx(k), ty(t), MW, MW)
                contacts.setdefault(net, {}).setdefault(t, []).append(lx(k))
        # M1
        self.runs = {}      # net: [(track, x0, x1)]
        for net, wires in self.wires.items():
            for t, x0, x1 in wires:
                xs = contacts.get(net, {}).get(t, [])
                a = x0 if x0 is not None else min(xs) - PAD
                b = x1 if x1 is not None else max(xs) + PAD
                s.box("M1", a, ty(t) - MW / 2, b, ty(t) + MW / 2)
                self.runs.setdefault(net, []).append((t, a, b))
        for net, col, tracks in self.jumps:
            s.box("M2", gx(col) - C.M2W / 2, ty(tracks[0]) - MW / 2 - END, gx(col) + C.M2W / 2, ty(tracks[-1]) + MW / 2 + END)
            for t in tracks:
                s.at("V1", gx(col), ty(t), MW, MW)
        for layer, x0, y0, x1, y1 in self.more.rects:
            s.box(layer, x0, y0, x1, y1)
        if labels:
            for net in self.pins:
                for t, a, b in self.runs[net]:
                    s.label("M1", net, a + MW / 2, ty(t))
            s.labels += self.more.labels
        s.box("BOUNDARY", 0, 0, self.w, self.h)
        return s

    def _near(self, net, lo, hi):
        """The net's track a gate or LI over (lo, hi) is joined at: the nearest; none if the net has no wire."""
        ts = self._tracks(net)
        return sorted(ts, key=lambda t: max(lo - ty(t), ty(t) - hi, 0))[:1]

    # -- the netlist ---------------------------------------------------------------------------

    def devices(self):
        """[(kind, drain, gate, source, sheet width nm)]."""
        out = [(self.strips[strip][0], a, g, b, w) for strip, col, g, a, b, w in self.devs]
        return out + list(self.more_devs)

    def netlist(self, name=None):
        n, p, lg = f"nfet_{C.NODE[:-2]}", f"pfet_{C.NODE[:-2]}", LG * 1e-3
        out = [f".subckt {name or self.name} {' '.join(self.pins)}"]
        for k, (kind, d, g, s_, w) in enumerate(self.devices()):
            out.append(f"M{k} {d} {g} {s_} {'VSS' if kind == 'n' else 'VDD'} {n if kind == 'n' else p} W={w * 1e-3:g}u L={lg:g}u")
        return "\n".join(out + [f".ends {name or self.name}"])

    def gds(self, path=None, labels=True):
        import klayout.db as db
        ly = db.Layout()
        ly.dbu = C.DBU
        C.to_cell(ly, self.name, self.shapes(labels))
        path = path or C.OUT / f"{self.name}.gds"
        path.parent.mkdir(parents=True, exist_ok=True)
        opt = db.SaveLayoutOptions()
        opt.write_timestamps = False
        ly.write(str(path), opt)
        return path
