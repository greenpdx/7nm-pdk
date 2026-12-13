"""The memory's bit cell drawn on this node, and arrays of it.

    python3 -m sram.cell [rows bits]     -> build/sram/native/array_<rows>x<bits>.gds   (8 8 by default)

The cell is the two-port 10T one the macro is simulated with: a 6T core that
port 0 reads and writes through WWL, BL and BLB, and a read stack on each
storage node, on RWL and the read bitlines RBL and RBLB, for port 1.

Gates run up the page on the gate pitch, as in the standard cells, and every
gate on the die runs the same way. So a word line, which is a line of gates,
runs up the page too, and the bitlines run across:

    two gate pitches across (76 nm): one word, "a row"
    13 M1 pitches up (351 nm): one bit of the word

Up the cell, six active strips, each on an M1 track, and between them the
tracks of the lines that run across the array on M1:

    track 12  RBLB                     6  VDD
          11  read stack B             5  pull-up A, and Q's M1 to inverter B's gate
          10  BLB                      4  VSS
           9  pull-down B, pass gate B 3  pull-down A, pass gate A
           8  VSS                      2  BL
           7  pull-up B, QB's M1       1  read stack A
                                       0  RBL

Each of the two gate lines is three gates end to end, a gate space apart: a
read pass gate (RWL), a pass gate (WWL), and one inverter's gate, which is
also the other side's read pull-down. The cell is its own half turn. Sources
and drains are contacted by LI between the gates: at the cell's two edges,
shared with the next row (bitlines and supplies), and in the middle (Q, QB).
The two word lines are M2, one over each gate line. M2's pitch is the gate
pitch, so the two fill it: no other line goes up through the array, and the
supplies reach a cell along its M1 rails from the array's two sides.

Rows are mirrored one to the next, and so are bits. An edge cell ends the
active strips under a dummy gate at each side of the array. A strap, where it
is placed, takes WWL from M2 through M3 to an M4 line over the row (M4 holds
one line a row).

Layers beyond the standard cells' (assumptions.yaml, sram): PSEL marks PMOS;
LI, CA and CB are the contacts a layout needs to be compared with a schematic.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import common  # noqa: E402

NODE = "7nm"
A = common.assumptions()
ND = common.node(NODE)
PAR = json.loads((ROOT / "parasitics" / f"{NODE}.json").read_text())
SR = A["sram"]
GDS = {**A["pdk"]["gds"], **SR["gds"]}
DBU = 1 / A["pdk"]["database_microns"]          # um
OUT = ROOT / "build" / "sram" / "native"
LIB = f"sub10_{NODE}_sram"

CPP, LG = ND["gate_pitch"], ND["gate_length"]
MP, MW = PAR["m1"]["pitch_nm"], PAR["m1"]["width_nm"]
M2W = CPP / 2
LIW, EXT = SR["li_width"], SR["gate_past_active"]
SIZE = SR["cell"]
TRACKS = SR["cell_tracks"]
W, H = 2 * CPP, TRACKS * MP                      # the cell: 76 x 351 nm
GAP = CPP - LG                                   # between two gates, side to side or end to end
X1, X2 = CPP / 2, 3 * CPP / 2                    # the two gate lines; LI at 0, CPP and 2 CPP
END = 5.0                                        # M1 past a contact's or via's edge, along the track
M4W = MP                                         # M4's width: half its pitch of two M1 pitches
STRAP_T = 6                                      # the strap's M3 is over this track


def ty(t):
    """An M1 track's centre."""
    return MP / 2 + MP * t


class Shapes:
    """Rectangles (layer, x0, y0, x1, y1) and labels (layer, text, x, y), in nm."""

    def __init__(self):
        self.rects, self.labels = [], []

    def box(self, layer, x0, y0, x1, y1):
        assert x1 > x0 and y1 > y0, (layer, x0, y0, x1, y1)
        self.rects.append((layer, x0, y0, x1, y1))

    def at(self, layer, x, y, w, h):
        self.box(layer, x - w / 2, y - h / 2, x + w / 2, y + h / 2)

    def label(self, layer, text, x, y):
        self.labels.append((layer, text, x, y))

    def half_turn(self, cx, cy):
        """Every shape again, turned half a turn about (cx, cy)."""
        for layer, x0, y0, x1, y1 in list(self.rects):
            self.box(layer, 2 * cx - x1, 2 * cy - y1, 2 * cx - x0, 2 * cy - y0)


def strips():
    """Side A's active strips: {name: (track, {part: sheet width})}. Side B's are these turned."""
    return {"read": (1, SIZE["rpg"], SIZE["rpd"]), "n": (3, SIZE["pg"], SIZE["pd"]), "p": (5, None, SIZE["pu"])}


def cell_shapes():
    """The bit cell. Side A (RBL, BL, Q) is drawn; side B is its half turn."""
    s = Shapes()
    st = strips()
    y_r, y_n, y_p = (ty(st[k][0]) for k in ("read", "n", "p"))
    w_rg, w_rd = st["read"][1:]
    w_pg, w_pd = st["n"][1:]
    w_pu = st["p"][2]
    li = LIW / 2
    # Active: the read stack and the n strip run through the cell (gate line 1 the pass gates, line 2
    # the pull-downs); the pull-up starts at Q's LI and runs on into the next row.
    s.box("ACTIVE", 0, y_r - w_rg / 2, CPP, y_r + w_rg / 2)
    s.box("ACTIVE", CPP, y_r - w_rd / 2, W, y_r + w_rd / 2)
    s.box("ACTIVE", 0, y_n - w_pg / 2, CPP, y_n + w_pg / 2)
    s.box("ACTIVE", CPP, y_n - w_pd / 2, W, y_n + w_pd / 2)
    s.box("ACTIVE", CPP - li, y_p - w_pu / 2, W, y_p + w_pu / 2)
    # Gate line 1, bottom up: the read pass gate (on over the cell's edge into the next bit's, the same
    # word line), the pass gate, inverter B's gate from where Q's M1 meets it. Line 2 is line 1 turned.
    g1 = [(0, y_r + w_rg / 2 + EXT), (y_n - w_pg / 2 - EXT, y_n + w_pg / 2 + EXT)]
    top_b = H - y_r + max(w_rg, w_rd) / 2 + EXT          # past side B's read stack
    g1.append((y_p - MW / 2 - 3.0, top_b))
    for a, b in g1:
        s.box("GATE", X1 - LG / 2, a, X1 + LG / 2, b)
    for (a, b), (c, d) in zip(g1, g1[1:]):
        assert c - b >= GAP - 1e-9, "gates end to end closer than a gate space"
    assert H - top_b >= GAP / 2 and H - top_b <= y_r - max(w_rg, w_rd) / 2 - EXT
    # LI. Left edge: RBL (down to its track), BL (down to its track). Right edge: VSS for both strips,
    # up to its track and down over the cell's edge. Middle: Q, from the n strip to the pull-up.
    s.box("LI", -li, ty(0) - MW / 2, li, y_r + w_rg / 2)
    s.box("LI", -li, ty(2) - MW / 2, li, y_n + w_pg / 2)
    s.box("LI", W - li, 0, W + li, ty(4) + MW / 2)
    s.box("LI", CPP - li, y_n - w_pd / 2, CPP + li, ty(5) + MW / 2)
    s.box("LI", W - li, y_p - w_pu / 2, W + li, ty(6) + MW / 2)       # VDD, up to its track
    for x, t in ((0, 0), (0, 2), (W, 4), (CPP, 5), (W, 6)):
        s.at("CA", x, ty(t), MW, MW)
    for t in (1, 3, 5):                                               # RWL, WWL, Q onto inverter B's gate
        s.at("CB", X1, ty(t), LG, MW)
    pad = MW / 2 + END
    s.box("M1", X1 - LG / 2 - END, ty(5) - MW / 2, CPP + pad, ty(5) + MW / 2)      # Q's M1
    s.half_turn(W / 2, H / 2)
    # The word lines' M1 is not a half turn: WWL's M2 is over line 1 and RWL's over line 2 on both
    # sides. A gate under its own line has a pad and a V1; one under the other line a stub across.
    for t, x_m2 in ((1, X2), (3, X1), (9, X1), (11, X2)):
        x_gate = X1 if t < 6 else X2
        s.box("M1", min(x_gate, x_m2) - pad, ty(t) - MW / 2, max(x_gate, x_m2) + pad, ty(t) + MW / 2)
        s.at("V1", x_m2, ty(t), MW, MW)
    # The lines across: RBL, BL, VSS, VDD, VSS, BLB, RBLB. The word lines up: WWL over line 1, RWL over line 2.
    for t in range(0, TRACKS, 2):
        s.box("M1", 0, ty(t) - MW / 2, W, ty(t) + MW / 2)
    for x in (X1, X2):
        s.box("M2", x - M2W / 2, 0, x + M2W / 2, H)
    s.box("PSEL", 0, ty(4) + MW / 2, W, ty(8) - MW / 2)
    s.box("BOUNDARY", 0, 0, W, H)
    return s


RAILS = {0: "RBL", 2: "BL", 4: "VSS", 6: "VDD", 8: "VSS", 10: "BLB", 12: "RBLB"}


def edge_shapes(keep=None):
    """The array's side, one bit high, drawn left of x = 0: the strips that reach the side end past
    their LI, under a dummy gate; the lines across (those in `keep`, all by default) go on to the
    edge cell's own edge."""
    s = Shapes()
    st = strips()
    li = LIW / 2
    y_r, y_n, y_p = (ty(st[k][0]) for k in ("read", "n", "p"))
    ends = [(y_r, st["read"][1]), (y_n, st["n"][1]), (H - y_p, st["p"][2]), (H - y_n, st["n"][2]), (H - y_r, st["read"][2])]
    for y, w in ends:
        s.box("ACTIVE", -li, y - w / 2, 0, y + w / 2)
    s.box("GATE", -CPP / 2 - LG / 2, 0, -CPP / 2 + LG / 2, H)
    for t, net in RAILS.items():
        # a line that stops here still covers the contact on the cell's edge
        x0 = -CPP if keep is None or net in keep else -(MW / 2 + END)
        s.box("M1", x0, ty(t) - MW / 2, 0, ty(t) + MW / 2)
    s.box("PSEL", -CPP, ty(4) + MW / 2, 0, ty(8) - MW / 2)
    s.box("BOUNDARY", -CPP, 0, 0, H)
    return s


def strap_shapes():
    """WWL from its M2 up to the row's M4 line, which is over the cell's middle so that mirrored rows'
    lines are a row apart: a V2, M3 across, a V3. Laid over a cell."""
    s = Shapes()
    y = ty(STRAP_T)
    s.at("V2", X1, y, M2W, M2W)
    s.box("M3", X1 - M2W / 2, y - M2W / 2, CPP + MW / 2 + END, y + M2W / 2)
    s.at("V3", CPP, y, MW, MW)
    return s


def cell_netlist(name=f"{LIB}_cell10t"):
    """The cell's schematic: widths are sheet widths, in um; the gate length is the node's."""
    n, p, lg = f"nfet_{NODE[:-2]}", f"pfet_{NODE[:-2]}", LG * 1e-3

    def m(name, d, g, s, kind, w):
        return f"M{name} {d} {g} {s} {'VSS' if kind == n else 'VDD'} {kind} W={w * 1e-3:g}u L={lg:g}u"

    return "\n".join([
        f".subckt {name} BL BLB WWL RBL RBLB RWL VDD VSS",
        m("PUL", "Q", "QB", "VDD", p, SIZE["pu"]), m("PDL", "Q", "QB", "VSS", n, SIZE["pd"]), m("PGL", "BL", "WWL", "Q", n, SIZE["pg"]),
        m("PUR", "QB", "Q", "VDD", p, SIZE["pu"]), m("PDR", "QB", "Q", "VSS", n, SIZE["pd"]), m("PGR", "BLB", "WWL", "QB", n, SIZE["pg"]),
        m("RPD", "RN", "QB", "VSS", n, SIZE["rpd"]), m("RPG", "RBL", "RWL", "RN", n, SIZE["rpg"]),
        m("RPDB", "RNB", "Q", "VSS", n, SIZE["rpd"]), m("RPGB", "RBLB", "RWL", "RNB", n, SIZE["rpg"]),
        f".ends {name}"])


# The replica rows (pairs=True). Beside the array on each side, set off from it by two edge cells, a
# pair of rows of the same cell. A port's replica word line is a word line of the inner row on the side
# away from its column circuits (port 0: WWL of R0, on the right; port 1: RWL of L1, on the left): it is
# as long as a word line and carries a word line's gates. Every other line of the two pairs is tied to
# VSS by the macro. The pairs' cells sit on the bitlines that pass them on the way to the column circuits
# (BL and BLB on the left, RBL and RBLB on the right); the other two lines of each bit stop at the edge
# cells, so a pair's cells drive only short pieces of line of their own.
PAIR_KEEP = {"L": ("BL", "BLB", "VDD", "VSS"), "R": ("RBL", "RBLB", "VDD", "VSS")}
REPLICA = {0: ("R0", "WWL"), 1: ("L1", "RWL")}
PAIR_W = 2 * CPP + 2 * W        # a pair with its two edge cells


def layout(rows, pairs=False):
    """The array's rows, left to right: [(name, x of its left side, mirrored)], and its edge cells:
    [(lines kept or None for all, x, mirrored)], x an edge cell's right side, or its left if mirrored."""
    cells = [(str(i), i * W, i % 2 == 1) for i in range(rows)]
    if not pairs:
        return cells, [(None, 0, False), (None, rows * W, True)]
    L, R = PAIR_KEEP["L"], PAIR_KEEP["R"]
    xl, xr = -2 * CPP - 2 * W, rows * W + 2 * CPP
    cells = [("L0", xl, False), ("L1", xl + W, True)] + cells + [("R0", xr, False), ("R1", xr + W, True)]
    edges = [(L, xl, False), (L, xl + 2 * W, True), (L, 0, False), (R, rows * W, True), (R, xr, False), (R, xr + 2 * W, True)]
    return cells, edges


def extent(rows, pairs=False):
    """The array's left and right sides (nm), its edge cells included."""
    return -CPP - (PAIR_W if pairs else 0), rows * W + CPP + (PAIR_W if pairs else 0)


def line_x(x0, mirrored, line):
    """The M2 of a row's WWL or RWL, the row's left side at x0."""
    off = X1 if line == "WWL" else X2
    return x0 + (W - off if mirrored else off)


def pair_names(tie=None):
    """{(row, line): net} of the pairs' lines: the two replica lines, and the others tied (`tie`, or a name of their own)."""
    out = {(r, line): tie or f"TIE_{r}{line}" for r in ("L0", "L1", "R0", "R1") for line in ("WWL", "RWL")}
    out[REPLICA[0]], out[REPLICA[1]] = "REPWL0", "REPWL1"
    return out


def cell_nets(r, j, names):
    """The nets a cell of row r on bit j is on, in cell_netlist's order (but VDD, VSS)."""
    side = r[0] if r[0] in "LR" else None
    bl = {n: (f"ISL{side}_{n}{j}" if side and n not in PAIR_KEEP[side] else f"{n}{j}") for n in ("BL", "BLB", "RBL", "RBLB")}
    wl = {line: (names[(r, line)] if side else f"{line}{r}") for line in ("WWL", "RWL")}
    return [bl["BL"], bl["BLB"], wl["WWL"], bl["RBL"], bl["RBLB"], wl["RWL"]]


def array_netlist(rows, bits, name=None, pairs=False, names=None):
    name = name or f"{LIB}_array_{rows}x{bits}"
    names = names or pair_names()
    cells, _ = layout(rows, pairs)
    pins = [f"{n}{j}" for j in range(bits) for n in ("BL", "BLB", "RBL", "RBLB")] + [f"{n}{i}" for i in range(rows) for n in ("WWL", "RWL")]
    if pairs:
        pins += sorted({v for v in names.values() if v not in ("VDD", "VSS")})
    out = [cell_netlist(), f".subckt {name} {' '.join(pins)} VDD VSS"]
    for j in range(bits):
        for r, _, _ in cells:
            out.append(f"X{r}_{j} {' '.join(cell_nets(r, j, names))} VDD VSS {LIB}_cell10t")
    return "\n".join(out + [f".ends {name}"])


def array_seeds(rows, bits, x0=0.0, y0=0.0, prefix="", pairs=False):
    """Where each cell's four inner nets are in an array at (x0, y0), for the comparison with the schematic
    (sram/check.py, compare): [(layer, x, y, net)], the net as the flattened array_netlist names it (instance X0_0, net 0_0.Q)."""
    out = []
    cells, _ = layout(rows, pairs)
    for r, xc, _ in cells:
        for j in range(bits):
            for layer, t, net in (("M1", 5, "Q"), ("M1", 7, "QB"), ("nsd", 1, "RN"), ("nsd", 11, "RNB")):
                y = H - ty(t) if j % 2 else ty(t)
                out.append((layer, x0 + xc + CPP, y0 + j * H + y, f"{prefix}{r}_{j}.{net}"))
    return out


def nm(v):
    """nm to database units; every coordinate must be on the grid."""
    d = v / (DBU * 1000)
    assert abs(d - round(d)) < 1e-6, f"{v} nm is off the {DBU * 1000:g} nm grid"
    return round(d)


def to_cell(ly, name, shapes):
    import klayout.db as db
    c = ly.create_cell(name)
    for layer, x0, y0, x1, y1 in shapes.rects:
        c.shapes(ly.layer(GDS[layer], 0)).insert(db.Box(nm(x0), nm(y0), nm(x1), nm(y1)))
    for layer, text, x, y in shapes.labels:
        c.shapes(ly.layer(GDS[layer], 1)).insert(db.Text(text, db.Trans(nm(x), nm(y))))
    return c


def array(rows, bits, strap_every=8, path=None, pairs=False):
    """rows x bits cells with the edge cells at the two sides, straps on every strap_every-th bit, and
    the lines' names. Returns the GDS's path. The array's corner is at (0, 0), the left edge cells left of it."""
    import klayout.db as db
    ly = db.Layout()
    ly.dbu = DBU
    array_cell(ly, rows, bits, strap_every, pairs=pairs)
    path = path or OUT / f"array_{rows}x{bits}{'_pairs' if pairs else ''}.gds"
    path.parent.mkdir(parents=True, exist_ok=True)
    opt = db.SaveLayoutOptions()
    opt.write_timestamps = False
    ly.write(str(path), opt)
    return path


def array_cell(ly, rows, bits, strap_every=8, pairs=False, names=None):
    """The array as a cell of the layout `ly` (see array). pairs: with the replica rows; names: their
    lines' names (pair_names(); a line named None is not labelled)."""
    import klayout.db as db
    assert rows % 2 == 0, "an even number of rows: both sides of the array then end the same way"
    T = db.Trans
    names = names if names is not None else pair_names()
    made = {}

    def lib(key, shapes):
        if key not in made:
            made[key] = to_cell(ly, f"{LIB}_{key}", shapes())
        return made[key]

    bit, strap = lib("cell10t", cell_shapes), (lib("strap", strap_shapes) if strap_every else None)
    cells, edges = layout(rows, pairs)
    edge = {}
    for keep, _, _ in edges:
        side = next((s.lower() for s, k in PAIR_KEEP.items() if k == keep), None)
        edge[keep] = lib(f"edge_{side}" if side else "edge", lambda keep=keep: edge_shapes(keep))
    name = f"{LIB}_array_{rows}x{bits}"
    top = ly.create_cell(name)

    def put(c, x, j, mx, w):
        """c with its left side at x (or, mirrored, its right side at x + w); on bit j."""
        my = j % 2 == 1
        rot = T.R180 if mx and my else T.M90 if mx else T.M0 if my else T.R0
        top.insert(db.CellInstArray(c.cell_index(), T(rot, nm(x + (w if mx else 0)), nm((j + my) * H))))

    strapped = [(x0, mx) for r, x0, mx in cells if r[0] not in "LR" or (r, "WWL") == REPLICA[0]]
    for j in range(bits):
        for r, x0, mx in cells:
            put(bit, x0, j, mx, W)
        if strap_every and j % strap_every == strap_every // 2:
            for x0, mx in strapped:
                put(strap, x0, j, mx, W)
        for keep, x, mx in edges:
            put(edge[keep], x, j, mx, 0)
    wires = Shapes()
    if strap_every:
        for x0, _ in strapped:
            x = x0 + CPP
            wires.box("M4", x - M4W / 2, 0, x + M4W / 2, bits * H)
    for j in range(bits):
        for t, net in RAILS.items():
            y = j * H + (H - ty(t) if j % 2 else ty(t))
            wires.label("M1", net if net in ("VDD", "VSS") else f"{net}{j}", CPP / 2, y)
    for r, x0, mx in cells:
        for line in ("WWL", "RWL"):
            net = names.get((r, line)) if r[0] in "LR" else f"{line}{r}"
            if net:
                wires.label("M2", net, line_x(x0, mx, line), MP)
    for layer, x0, y0, x1, y1 in wires.rects:
        top.shapes(ly.layer(GDS[layer], 0)).insert(db.Box(nm(x0), nm(y0), nm(x1), nm(y1)))
    for layer, text, x, y in wires.labels:
        top.shapes(ly.layer(GDS[layer], 1)).insert(db.Text(text, db.Trans(nm(x), nm(y))))
    left, right = extent(rows, pairs)
    top.shapes(ly.layer(GDS["BOUNDARY"], 0)).insert(db.Box(nm(left), 0, nm(right), nm(bits * H)))
    return top


def main():
    rows, bits = (int(a) for a in (sys.argv[1:3] or ["8", "8"]))
    path = array(rows, bits)
    print(f"cell {W:g} x {H:g} nm = {W * H * 1e-6:.5f} um2; array {rows} x {bits} with its edge cells: "
          f"{(rows * W + 2 * CPP) / 1000:g} x {bits * H / 1000:g} um -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
