"""The memory's periphery blocks, each drawn with sram/block.py and checked alone.

    python3 -m sram.periphery [block ...]     every block, or those named

The circuits and their transistors' sizes are those the macro is simulated with (the 22 nm
generator's, a 22 nm width of 135 nm being one 12 nm sheet width here: sram/port22.py), so that
the drawn macro can be measured against the scaled one.

rowdrv   a word line's driver: the NAND2 of its two predecoded lines and the inverter (with the
         cascode the 22 nm one has) onto the line. The array gives a row 76 nm, two gate pitches,
         and a NAND2 next to an inverter does not fit in that. So a driver is four gate pitches
         wide, the pitch of two rows, and the two rows' drivers stand one behind the other, the
         second mirrored: each then has its row's word line (M2) over its own half.
"""
import sys

from . import cell as C
from .block import Block, gx, lx, ty, PAD
from .logic import row

W22 = 135.0 / C.ND["sheet_width"]       # nm of 22 nm width for a nm of sheet width


def sheet(w22):
    """A 22 nm width as sheet width here: on the grid, and no narrower than a sheet may be."""
    return max(float(C.ND["sheet_width"]), round(w22 / W22 * 2) / 2)


SAE1_EXTRA = 8      # inverters added to port 1's sense chain (an even number: SAE keeps its sense)
WRITE_START = ("WLEN",)     # what starts the write strobes WENB0-3 (("WLEN",): as the 22 nm control; see native_logic)
WRITE_DRIVE = 2             # the column write NMOS and the group's write pull-downs, against the 22 nm widths


def native_logic(LG):
    """The changes this macro makes to the 22 nm control (here only; the 22 nm tools are not changed):

    The write strobes WENB0-3 may start from other signals than the word-line enable WLEN
    (WRITE_START: the strobe NAND's inputs in WLEN's place). Tried with PREB ("early write"): no
    write, the strobe's path from PREB (its line and the data bit's gate, 81 ps) is slower than the
    word line's (34-48 ps), so it stays as the 22 nm control has it until a write assist is chosen.

    Port 1's sense chain SAE1_EXTRA inverters longer: its read word lines, on M2 only (M4 holds
    one strap a row, port 0's), are slow, and its amplifier fired before the far cells had split
    their bitlines enough for 3 sigma of mismatch."""
    if getattr(LG, "_native", False):
        return LG
    nand, control_columns = LG.nand_cols, LG.control_columns
    state = {"port": 0}

    def nand_cols(ins, y, wp, wn, tag):
        if state["port"] == 0 and y.startswith("WEN0") and "WLEN" in ins:
            k = list(ins).index("WLEN")
            ins = list(ins[:k]) + list(WRITE_START) + list(ins[k + 1:])
        return nand(ins, y, wp, wn, tag)

    def columns(width=None, rows=64, port=0, masks=0):
        state["port"] = port
        try:
            return control_columns(width, rows, port, masks)
        finally:
            state["port"] = 0

    LG.nand_cols, LG.control_columns = nand_cols, columns
    chain = list(LG.G1["sae_chain"])
    LG.G1 = dict(LG.G1, sae_chain=chain[:1] + [LG.G1["small_n"]] * SAE1_EXTRA + chain[1:])
    LG._native = True
    return LG


def reference():
    """The 22 nm generator's modules, set for this node (sram/port22.py) and changed as native_logic
    says: the logic's transistors are read from them."""
    from . import port22
    D = port22.dual()
    native_logic(D.LG)
    return D


def columns(cols):
    """The 22 nm generator's columns (a PMOS and an NMOS each) as sram/logic.py takes them."""
    return [((p.outer, p.gate, p.inner, sheet(p.w)), (n.outer, n.gate, n.inner, sheet(n.w))) for p, n in cols]


ROW_NAND = sheet(540)       # both its NMOS and its PMOS
WL_P = sheet(3240)          # the driver's PMOS; its two NMOS in series are as wide
ROWDRV_TRACKS = 25


def rowdrv(name=f"{C.LIB}_rowdrv", out_col=0, a_col=1, b_col=2):
    """A row's driver. Up the block: VSS, the driver's NMOS (two fingers of two in series), its PMOS
    (four fingers), VDD, the NAND2's PMOS and NMOS, VSS. The M1 of WL, A and B reaches the gate
    columns out_col, a_col and b_col, where the macro's M2 meets them."""
    b = Block(name, 4, ROWDRV_TRACKS)
    full = dict(x0=-PAD, x1=b.w + PAD)      # a rail: past the two LI on the block's edges, into the next block's
    b.strip("dn", "n", 3.5, WL_P / 2)
    b.strip("dp", "p", 11.5, WL_P / 4)
    b.strip("np", "p", 17, ROW_NAND)
    b.strip("nn", "n", 22, ROW_NAND)
    b.mos("dn", 0, "DEC", "VSS", "m0")
    b.mos("dn", 1, "VDD", "m0", "WL")
    b.mos("dn", 2, "VDD", "WL", "m1")
    b.mos("dn", 3, "DEC", "m1", "VSS")
    for k in range(4):
        b.mos("dp", k, "DEC", *(("VDD", "WL") if k % 2 == 0 else ("WL", "VDD")))
    b.mos("np", 0, "A", "VDD", "DEC")
    b.mos("np", 1, "B", "DEC", "VDD")
    b.mos("nn", 0, "A", "VSS", "x")
    b.mos("nn", 1, "B", "x", "DEC")
    b.wire("VSS", 0, **full)
    b.wire("VSS", 24, **full)
    b.wire("VDD", 15, **full)
    b.wire("VDD", 8)                        # the cascodes' gates, from the PMOS's VDD in column 2
    b.tie("VDD", 2, 8, 15)
    b.wire("WL", 7, x0=min(gx(out_col), lx(1)) - PAD, x1=max(gx(out_col), lx(3)) + PAD)
    b.wire("DEC", 14)                       # the driver's gates
    b.wire("DEC", 19)                       # the NAND2's output
    b.tie("DEC", 3, 14, 19)
    b.wire("A", 18, x0=min(gx(0), gx(a_col)) - PAD, x1=max(gx(0), gx(a_col)) + PAD)
    b.wire("B", 20, x0=min(gx(1), gx(b_col)) - PAD, x1=max(gx(1), gx(b_col)) + PAD)
    b.pin("A", "B", "WL", "VDD", "VSS")
    return b


def databit(name=f"{C.LIB}_databit"):
    """A data bit: the input's flip-flop, the write driver's two gates with the byte's write strobe, and the
    output's latch and driver."""
    LG = reference().LG
    cols = [c for part in LG.databit_columns() for c in part]
    return row(name, columns(cols), list(LG.DATABIT_PINS))


PRE, EQ, RMUX, WMUX = sheet(540), sheet(270), sheet(270), sheet(350 * WRITE_DRIVE)    # (the write NMOS: see native_logic)
# Write-through precharge (port 0): a PMOS from VDD onto each bitline, on while the column is written and
# its write driver pulls the other bitline down, and its gate's NAND2 (sizes as the bench's, sram/bench_nbl.py).
HOLD, HOLD_NP, HOLD_NN = sheet(540), sheet(270), sheet(360)
# The column block's gate columns (its M2 tracks): what the macro's lines up the array's side meet there.
MUX_COLS = 26
MUX_M2 = {"RSB": (1, 2, 3, 4), "MO": 5, "PREB": 6, "MOB": 7, "WSEL": (8, 9, 10, 11), "WD": 12, "WDB": 13, "VDD": 14, "VSS": 15,
          "WGB": 20, "WG": 25}
MUX_TRACK = {"MO": 3, "PREB": 5, "RSB": 7, "WSEL": (7, 5), "MOB": 9, "WD": 1, "WDB": 11, "VDD": (6,), "VSS": (4, 8),
             "WGB": 7, "WG": 7}


def through(b, wsel_col):
    """Write-through precharge in a port 0 column block, gate columns 16 to 25: while the column is written
    (WSEL high), the bitline its write driver leaves high is held at VDD by a PMOS, so the cell's read
    current cannot pull it down before the driver's side wins. BL is held when WGB (the driver of WDB) is on,
    BLB when WG is: HL = NAND(WSEL, WGB) on the hold PMOS of BL, HR = NAND(WSEL, WG) on that of BLB. The hold
    is switched by the write data, not by the bitlines, so it never fights the driver and cannot latch the
    wrong way. Half-selected columns (WSEL low) and reads are untouched.

    Left (BL, under the VDD rail):  NAND PMOS 16 and 17, hold PMOS 18 on the rail's strip; NAND NMOS 16 and 17
    on track 3. HL is on track 1 (the NMOS's output) and track 9 (the PMOS's, and the hold's gate), joined by
    M2 in column 19. Right (BLB, over it): hold PMOS 21, NAND PMOS 22 and 23; NAND NMOS 22 and 23 on track 9;
    HR on tracks 3 and 11, joined in column 24. WGB comes in on track 7 under its line (column 20), WG on
    track 7 under its own (column 25); WSEL on track 5 from its line, wsel_col, to both NANDs. Nothing new
    goes past tracks 1 and 11: the bits' blocks meet mirrored, edge to edge."""
    b.strip("lp", "p", 6, HOLD)
    b.strip("ln", "n", 3, HOLD_NN)
    b.mos("lp", 16, "WSEL", "VDD", "HL", HOLD_NP, gt=5, at=6, bt=9)
    b.mos("lp", 17, "WGB", "HL", "VDD", HOLD_NP, gt=7, at=9, bt=6)
    b.mos("lp", 18, "HL", "VDD", "BL", gt=9, at=6, bt=2)
    b.mos("ln", 16, "WSEL", "HL", "xl", gt=5, at=1)
    b.mos("ln", 17, "WGB", "xl", "VSS", gt=7, bt=4)
    b.strip("rp", "p", 6, HOLD)
    b.strip("rn", "n", 9, HOLD_NN)
    b.mos("rp", 21, "HR", "BLB", "VDD", gt=3, at=10, bt=6)
    b.mos("rp", 22, "WSEL", "VDD", "HR", HOLD_NP, gt=5, at=6, bt=3)
    b.mos("rp", 23, "WG", "HR", "VDD", HOLD_NP, gt=7, at=3, bt=6)
    b.mos("rn", 22, "WSEL", "HR", "xr", gt=5, at=11)
    b.mos("rn", 23, "WG", "xr", "VSS", gt=7, bt=8)
    b.wire("HL", 1, x0=lx(16) - PAD, x1=gx(19) + PAD)
    b.wire("HL", 9, x0=lx(17) - PAD, x1=gx(19) + PAD)
    b.jump("HL", 19, [1, 9])
    b.wire("HR", 3, x0=gx(21) - PAD, x1=gx(24) + PAD)
    b.wire("HR", 11, x0=lx(22) - PAD, x1=gx(24) + PAD)
    b.jump("HR", 24, [3, 11])
    b.wire("WGB", 7, x0=gx(17) - PAD, x1=gx(MUX_M2["WGB"]) + PAD)
    b.wire("WG", 7, x0=gx(23) - PAD, x1=gx(MUX_M2["WG"]) + PAD)
    b.wire("WSEL", 5, x0=gx(wsel_col) - PAD, x1=gx(22) + PAD)


def colmux(port, sel, name=None):
    """One bit's column circuit on one port, as high as the cell and on its tracks, the array to its right:
    the bitlines' two precharge PMOS and the one between them, the two PMOS onto the group's read lines
    (MO, MOB), and for port 0 the two NMOS from its write lines (WD, WDB) and the write-through precharge
    (through: two hold PMOS and their NAND2s, on the group's WG and WGB). Port 0's bitlines are the cell's
    BL and BLB, port 1's RBL and RBLB. sel: which of the group's four select lines this bit's gates are on.
    The lines up the array's side are M2 over the block's gate columns (MUX_M2); the block has their V1."""
    b = Block(name or f"{C.LIB}_colmux{port}_{sel}", MUX_COLS, C.TRACKS)
    t_bl, t_blb = (2, 10) if port == 0 else (0, 12)
    b.strip("p", "p", 6, PRE)
    b.mos("p", 1, "RSB", "MO", "BL", RMUX)
    b.mos("p", 2, "PREB", "BL", "VDD")
    b.mos("p", 3, "PREB", "VDD", "BLB")
    b.mos("p", 4, "RSB", "BLB", "MOB", RMUX)
    b.mos("p", 6, "PREB", "BL", "BLB", EQ)
    nets = ["BL", "BLB", "MO", "MOB", "PREB", "RSB"]
    if port == 0:
        b.strip("na", "n", 3, WMUX)
        b.strip("nb", "n", 9, WMUX)
        b.mos("na", 8, "WSEL", "WD", "BL", gt=7)
        b.mos("nb", 8, "WSEL", "WDB", "BLB", gt=7)
        b.wire("WSEL", 7, x0=gx(8) - PAD, x1=gx(11) + PAD)
        b.wire("WD", 1, x1=gx(12) + PAD)
        b.wire("WDB", 11, x1=gx(13) + PAD)
        nets += ["WSEL", "WD", "WDB", "WG", "WGB"]
        through(b, MUX_M2["WSEL"][sel])
    for t in (4, 8):
        b.wire("VSS", t, x0=-PAD, x1=b.w + PAD)
    b.wire("VDD", 6, x0=-PAD, x1=b.w + PAD)
    b.wire("BL", t_bl, x1=b.w)
    b.wire("BLB", t_blb, x1=b.w)
    b.wire("MO", 3, x1=gx(5) + PAD)
    b.wire("MOB", 9, x1=gx(7) + PAD)
    b.wire("PREB", 5)
    b.wire("RSB", 7, x0=gx(1) - PAD, x1=gx(4) + PAD)
    for net in nets[2:] + ["VDD", "VSS"]:
        col = MUX_M2[net]
        for t in MUX_TRACK[net] if isinstance(MUX_TRACK[net], tuple) else (MUX_TRACK[net],):
            b.more.at("V1", gx(col[sel] if isinstance(col, tuple) else col), ty(t), C.MW, C.MW)
    b.pin(*nets, "VDD", "VSS")
    return b


def group(name=f"{C.LIB}_group"):
    """A group of four bits' sense amplifier (its two PMOS from the read lines, the cross-coupled pair, the
    tail), the two inverters after it and the write lines' two pull-downs (WRITE_DRIVE times the 22 nm
    width: the drawn cell's pull-up current through a minimum-width bitline needs them); and, not in the 22 nm block,
    two PMOS that hold the read lines at VDD while the bitlines are precharged (PREB low).

    Without them the read lines keep what the amplifier left on them after a write (the read
    selects are off through a write, and the amplifier fires on every access), and a read right
    after a write starts from them: the extracted macro read all its bits as 0 so (sram/check_macro.py).
    The 22 nm block has the same gap; its benches start every access from an idle cycle."""
    s = sheet
    cols = [(("VDD", "PREB", "MO", s(135)), None),
            (("MO", "SAE", "SA", s(270)), None),
            (("SA", "SAB", "VDD", s(135)), ("SA", "SAB", "TAIL", s(270))),
            (None, ("TAIL", "SAE", "VSS", s(540))),
            (("SAB", "SA", "VDD", s(135)), ("SAB", "SA", "TAIL", s(270))),
            (("MOB", "SAE", "SAB", s(270)), None),
            (("VDD", "PREB", "MOB", s(135)), None),
            (("DOUTN", "SA", "VDD", s(270)), ("DOUTN", "SA", "VSS", s(180))),
            (("DOUTP", "SAB", "VDD", s(270)), ("DOUTP", "SAB", "VSS", s(180))),
            (None, ("WD", "WG", "VSS", s(360 * WRITE_DRIVE))),
            (None, ("WDB", "WGB", "VSS", s(360 * WRITE_DRIVE)))]
    return row(name, cols, ["MO", "MOB", "WD", "WDB", "SAE", "PREB", "WG", "WGB", "DOUTN", "DOUTP", "VDD", "VSS"])


def predrv(name=f"{C.LIB}_predrv"):
    """One of the precharge line's drivers along the array: an inverter."""
    G = reference().LG.G
    n = G["pre_chain"][-1] // reference().LG.PRE_DRIVERS
    return row(name, [(("PREB", "PREI", "VDD", sheet(1.5 * n)), ("PREB", "PREI", "VSS", sheet(n)))], ["PREI", "PREB", "VDD", "VSS"])


K_ON = {0: 4, 1: 1}         # a replica bitline's cells that the replica word line turns on (port22.dual: K0, K1)
STRIP_LEFT = 8              # the replica strip's gate columns left of the array's first row
STRIP_TRACKS = 7


def repstrip(port, rows, right, name=None):
    """A port's replica bitline, under the array (over it for port 1): RBL on M1 the array's width, with a
    cell's two transistors in series on it for every row, their gates on the array's gate columns: the
    access transistor (port 0: the pass gate; port 1: the read pass gate) and the one below it (the
    pull-down, its gate held at VDD, as a cell that holds a 0). The access transistor of the last K_ON
    rows has its gate on RWLF, the replica word line's far end; the others are off (VSS). Left of the
    array, the line's precharge PMOS. Up the block: VSS, VDD, the strip, RBL, RWLF and PREB.
    right: the block's right side, in gate columns from the array's first row."""
    s = C.SIZE
    wg, wd = (s["pg"], s["pd"]) if port == 0 else (s["rpg"], s["rpd"])
    b = Block(name or f"{C.LIB}_repstrip{port}", STRIP_LEFT + right, STRIP_TRACKS)
    b.strip("n", "n", 2.5, wd)
    b.strip("p", "p", 2.5, PRE)
    b.mos("p", 4, "PREB", "VDD", "RBL")
    for i in range(rows):
        c, g, n = STRIP_LEFT + 2 * i, ("RWLF" if i >= rows - K_ON[port] else "VSS"), f"n{i}"
        if i % 2 == 0:
            b.mos("n", c, g, "RBL", n, wg)
            b.mos("n", c + 1, "VDD", n, "VSS", wd)
        else:
            b.mos("n", c, "VDD", "VSS", n, wd)
            b.mos("n", c + 1, g, n, "RBL", wg)
    full = dict(x0=-PAD, x1=b.w + PAD)
    b.wire("VSS", 0, **full)
    b.wire("VDD", 1, **full)
    b.wire("RBL", 4, x0=gx(1) - PAD)
    b.wire("PREB", 5, x0=gx(0) - PAD)
    b.wire("RWLF", 5, x1=gx(b.cols - 1) + PAD)
    b.pin("RBL", "PREB", "RWLF", "VDD", "VSS")
    b.access = {"PREB": (0, [5]), "RBL": (1, [4]), "RWLF": (b.cols - 1, [5])}
    return b


ROWS, MASKS = 128, 4


def control(port, part, name=None, rows=ROWS):
    """One of a port's two rows of control: the clock's pulse, the address flip-flops and predecoders, the
    timing from the replica bitline, port 0's write strobes. part: 0 or 1 (the 22 nm strip's lower and upper
    row). Its pins are the control's own and every net the two rows share."""
    LG = reference().LG
    masks = MASKS if port == 0 else 0
    parts = [columns(c) for c in LG.control_columns(None, rows, port, masks)[:2]]
    down, up = LG.control_ports(rows, port, masks)
    nets = [{n for col in c for d in col for n in d[:3]} for c in parts]
    outer = [n for n in down + up + ["PREI"] if n in nets[part]]
    shared = sorted((nets[0] & nets[1]) - set(outer) - {"VDD", "VSS"})
    return row(name or f"{C.LIB}_control{port}{'ab'[part]}", parts[part], outer + shared + ["VDD", "VSS"])


BLOCKS = {"rowdrv": rowdrv, "databit": databit, "group": group, "predrv": predrv,
          "repstrip0": lambda: repstrip(0, 16, 40), "repstrip1": lambda: repstrip(1, 16, 40),
          "colmux0": lambda: colmux(0, 0), "colmux0_3": lambda: colmux(0, 3), "colmux1": lambda: colmux(1, 1)}
for _port in (0, 1):
    for _part in (0, 1):
        BLOCKS[f"control{_port}{'ab'[_part]}"] = lambda port=_port, part=_part: control(port, part)


def main():
    from . import check as K
    bad = 0
    for name in sys.argv[1:] or BLOCKS:
        b = BLOCKS[name]()
        n, lines = K.block(b)
        if hasattr(b, "net_tracks"):
            lines[0] += f"; {b.net_tracks} net tracks"
        bad += n
        print("\n".join(lines), flush=True)
    print("PERIPHERY " + ("OK" if not bad else "BAD"))
    return bad


if __name__ == "__main__":
    sys.exit(main())
