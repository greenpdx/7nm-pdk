"""The native macro (sram/macro.py) simulated from its own layout: its wires as extracted, its cell
as drawn, in the same benches and by the same method as the scaled macro (sram/dual.py).

    python3 -m sram.native wires              extract the macro, measure its nets' wires, into
                                              build/sram/native/wires_128x128.json
    python3 -m sram.native cases [JOBS=n]     every access, into build/sram/native/dual_ctl_128x128_pex.json
    python3 -m sram.native char [JOBS=n]      timing and power for Liberty, build/sram/native/char_128x128_<corner>.json

SRAM_CORNER=ss or ff in the environment for another corner, as with sram/dual.py.

The benches (ptm22-pdk's sram_dual_ctl.py and sram_dual_char.py, on this node's transistors through
sram/port22.py) model one access path in full: the control, the far row's driver and word lines,
the far column's bitlines and cells, the long lines as ladders. They take each net's wire as
{"um", "c_ff", "r_ohm"} by the names the 22 nm extraction used. Here every one of those comes from
the native layout instead:

- each net's metal, from the flat extraction (sram/check.py, Extracted.wires): its capacitance per
  layer from the kit's own field solver (sram/check.py, wire_rc: a wire among minimum-pitch
  neighbours held still, between the layers below and above), its resistance from its shapes as a
  resistor network, end to end, vias included;
- a block's inner nets by the netlist's names, through the comparison of layout and netlist;
- the cell's transistors at their drawn widths (assumptions.yaml, sram: cell);
- the control as the macro draws it (sram/periphery.py, native_logic): port 1's sense chain
  longer; the column write NMOS and the group's write pull-downs WRITE_DRIVE times the 22 nm widths.

Left out: coupling as such (a neighbour switching the other way doubles its part of a wire's
capacitance, which is in c_couple_ff and not in what the benches take), the transistors' own
gate-to-contact capacitance beyond what the models hold, and the inductance of the long lines.
"""
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sram import cell as C  # noqa: E402

ROWS, COLS = 128, 128
WIRES = C.OUT / f"wires_{ROWS}x{COLS}.json"


def names(rows, bits):
    """{the bench's name: the native macro's net (its top's, or an instance's inner net)}."""
    groups, out = bits // 4, {}
    for i in range(rows):
        out[f"WL{i}"], out[f"XL{i}"] = f"WWL{i}", f"RWL{i}"
    for j in range(bits):
        out.update({f"BL{j}": f"BL{j}", f"BLB{j}": f"BLB{j}", f"XB{j}": f"RBL{j}", f"XBB{j}": f"RBLB{j}"})
    out.update(RWL="REPWL0", XRWL="REPWL1", CLK="CLK", CK="CK", CKB="CKB")
    for x in ("", "X"):
        for n in ["PREB", "SAE", "RA", "RBL"] + [f"RSB{k}" for k in range(4)] + [f"PA{a}" for a in range(8)] + [f"PB{b}" for b in range(rows // 8)]:
            out[x + n] = x + n
    for k in range(4):
        out[f"WSEL{k}"], out[f"WENB{k}"] = f"WSEL{k}", f"WENB{k}"
    for g in range(groups):
        out[f"DOUT{g}"], out[f"DOUT1_{g}"], out[f"DIN{g}"] = f"DOUT0_{g}", f"DOUT1_{g}", f"DIN0_{g}"
        for p, x in ((0, ""), (1, "X")):
            for n in ("MO", "MOB", "WD", "WDB", "WG", "WGB", "DOUTN", "DOUTP"):
                out[f"XCP{p}.{n}{g}"] = f"{x}{n}{g}"
    return out


def extract(rows=ROWS, bits=COLS):
    """The macro built, checked and its wires measured: the bench's table, written to WIRES."""
    from sram import macro as M
    t = time.time()
    m = M.Macro(rows, bits).build()
    bad, lines, ex = M.check(m)
    print("\n".join(lines), flush=True)
    if bad:
        raise SystemExit("the macro is not clean: its wires are not worth measuring")
    t1 = time.time()
    # Every net that has no name in the layout gets the netlist's, through the comparison.
    named = {}
    xref = ex.lvs.xref()
    for cp in xref.each_circuit_pair():
        for np in xref.each_net_pair(cp):
            a, b = np.first(), np.second()
            if a is not None and b is not None and b.name:
                named[a.name] = b.name.upper()
    want = names(rows, bits)
    inner = re.compile(r"X?(C[01][AB]|DB[01]_\d+|G[01]_\d+)[.:/](.+)")
    pick = {}
    for net in ex.top.each_net():
        ref = named.get(net.name, net.name.upper())
        mm = inner.fullmatch(ref)
        if ref in {v.upper() for v in want.values()} or mm and (mm.group(1).startswith("C") or mm.group(1).endswith(f"_{bits // 4 - 1}")):
            pick[ref] = net
    measured = {k: v for k, v in ex.wires(only=list(pick.values())).items()}
    by_ref = {ref: measured[net.name] for ref, net in pick.items() if net.name in measured}
    table = {}
    for bench, ref in want.items():
        if ref.upper() in by_ref:
            table[bench] = by_ref[ref.upper()]
    # The blocks' inner nets, as the benches look them up (XCTL<port>.<net>, XCP<port>.<net>_<group>);
    # what the two rows of a control share is a top net here (X before it on port 1's side).
    for ref, v in by_ref.items():
        mm = inner.fullmatch(ref)
        if not mm:
            continue
        inst, net = mm.groups()
        if inst.startswith("C"):
            table[f"XCTL{inst[1]}.{net}"] = v
        else:
            port = inst[1] if inst.startswith("G") else inst[2]
            table[f"XCP{port}.{net}_{inst.split('_')[1]}"] = v
    from sram import periphery as PF
    for p, x in ((0, ""), (1, "X")):
        for n in PF.control(p, 0, rows=rows).pins:
            key = f"XCTL{p}.{n}"
            if key not in table and (x + n).upper() in by_ref:
                table[key] = by_ref[(x + n).upper()]
        if f"{x}PREI" in by_ref:
            table[f"XCTL{p}.PREI"] = by_ref[f"{x}PREI"]
    path = C.OUT / f"wires_{rows}x{bits}.json"
    path.write_text(json.dumps(table, indent=1, sort_keys=True) + "\n")
    print("the netlist's names, a few:", sorted(named.values())[::max(1, len(named) // 12)][:12], flush=True)
    print(f"{len(table)} of the bench's nets measured ({len(pick)} picked from the layout) in {time.time() - t1:.0f} s, "
          f"after building and checking in {t1 - t:.0f} s -> {path.relative_to(C.ROOT)}", flush=True)
    for n in ("WL0", "XL0", "BL124", "XB124", "PREB", "XPREB", "SAE", "CK", "CLK", "PA0", "PB0", "RA", "RBL", "RWL", "XRWL", "XCTL0.WEQ"):
        if n in table:
            print(f"  {n:10} {table[n]['um']:8.2f} um {table[n]['c_ff']:7.2f} fF (of it {table[n]['c_couple_ff']:6.2f} to neighbours) {table[n]['r_ohm']:8.1f} ohm")
    return table


def setup():
    """The two-port bench set for the native macro: the cell as drawn, the wires as extracted, its
    results under build/sram/native."""
    from sram import port22
    port22.CELL = {k: C.SIZE[k] / C.ND["sheet_width"] * port22.W0 for k in ("pu", "pg", "pd")}
    D = port22.dual()
    from sram import periphery as PF
    PF.native_logic(D.LG)        # the control as this macro draws it: port 1's later SAE
    import sram_periph_layout as PL     # the write path as drawn: WRITE_DRIVE times the 22 nm widths
    if not getattr(PL, "_native", False):
        PL.CWD["wmux"] *= PF.WRITE_DRIVE
        for k in ("MWD", "MWDB"):
            PL.GD[k] = (PL.GD[k][0], PF.WRITE_DRIVE * PL.GD[k][1])
        PL._native = True
    import sram_bitcell as B
    import sram_periph as S
    B.SIZES10.update(rpd=C.SIZE["rpd"] / C.ND["sheet_width"] * port22.W0, rpg=C.SIZE["rpg"] / C.ND["sheet_width"] * port22.W0)
    D.C_CELL_RBL = S.C_CELL_BL * B.SIZES10["rpg"] / B.SIZES10["pg"]
    D.OUT = C.OUT
    if not WIRES.exists():
        extract()
    # copied whole, then renamed: the corners may start side by side, and one must never read another's half-written copy
    tmp = D.OUT / f"pex_{ROWS}x{COLS}.json.{os.getpid()}"
    shutil.copy(WIRES, tmp)
    tmp.replace(D.OUT / f"pex_{ROWS}x{COLS}.json")
    return D


def replica1_far(deck):
    """Port 1's replica cells on the far end of the replica word line, as drawn (sram/macro.py: REPWL1 runs
    from its driver along the replica row, then back over the array to the strip's RWLF). The 22 nm bench
    (RWL1=3) builds the row but hangs the cells on a short line from the driver's end (rxrw XRWL0 XRWL1),
    so port 1's amplifier fired a word line's delay early: at ff a 3-sigma read split only 55 mV.
    The extracted REPWL1 (the row's segments) already holds the return, so the bench's guess at it
    (rxrw's resistance, cxrw) goes; a 0 V source joins the row's far end to the cells' gates."""
    segs = re.findall(r"^rxrt(\d+) \S+ (XRWT\d+) ", deck, re.M)
    assert segs and [int(j) for j, _ in segs] == list(range(len(segs))), "the deck has no replica-1 row (rxrt0..)"
    far = segs[-1][1]
    assert far == f"XRWT{len(segs)}", far
    for pat in (r"^rxrw XRWL0 XRWL1 \S+$", r"^cxrw XRWL1 VSS \S+$"):
        assert len(re.findall(pat, deck, re.M)) == 1, f"the deck has not one {pat!r}"
    deck = re.sub(r"^rxrw XRWL0 XRWL1 \S+$", f"vxrw {far} XRWL1 0", deck, flags=re.M)
    return re.sub(r"^cxrw XRWL1 VSS \S+\n", "", deck, flags=re.M)


def flow_fixes(D):
    """What the column bench (sram/bench_nbl.py, at 128 rows, tt, ss and ff) found the macro's decks need,
    put into every deck of the whole macro (sram_dual_ctl.macro: the column under test and both ports'
    sense groups) on its way to ngspice. The other decks (the flip-flops' constraints, the pins'
    capacitance, the leakage parts) are left as they are.
    - The drawn group's read-line precharge (sram/periphery.py, group), both ports: two PMOS hold the read
      lines MO and MOB at VDD while the port's bitlines are precharged. The 22 nm group netlist has none;
      without them a read line sits low, pulls its bitline down when the read select opens, and the read
      starts the wrong way (and at ff ngspice finds no starting point).
    - The write-through precharge (sram/periphery.py, through) on the column under test: while the column
      is written, the bitline its driver leaves high is held at VDD by a PMOS gated by NAND(WSEL, WG or WGB).
    - Simulator only: 50 ohm in series with each signal source, 0.2 fF on WD and WDB, gear and rshunt=1e10.
      With the models' RDSMOD=2 these got the column bench through every case it had aborted, its results
      unchanged (a write's slack 129.3 / 130.0 ps against 129.4 / 130, its cycle 292.8 against 292.9)."""
    if getattr(D, "_flow_fixes", False):
        return D
    run = D.run
    P, N = "ptm22_pfet", "ptm22_nfet"
    signal = re.compile(r"dd|ss", re.I)

    def fixed(deck, files, timeout=7200):
        if "\nxg0 MO MOB WD WDB SAE WG WGB " in deck:
            for need in ("\nxg1 XMO XMOB ", "\nMPB WBL0 pre_8 ", " wsel0_8 ", " PREB ", " XPREB ", "\n.ic "):
                assert need in deck, f"the macro's deck has no {need.strip()!r}"
            out = []
            for line in deck.splitlines():       # 50 ohm in series with each top-level signal source
                f = line.split()
                if len(f) >= 4 and f[0][:1].lower() == "v" and f[2] == "0" and "#" not in f[0] and not signal.search(f[0]) and not signal.search(f[1]):
                    out += [" ".join([f[0], f[1] + "_src", "0"] + f[3:]), f"R{f[0]}_s {f[1]}_src {f[1]} 50"]
                else:
                    out.append(line)
            deck = "\n".join(out)
            add = ["cfix_wd WD 0 0.2f", "cfix_wdb WDB 0 0.2f",
                   f"MPMO MO PREB VDD VDD {P} w=135n l=22n", f"MPMOB MOB PREB VDD VDD {P} w=135n l=22n",
                   f"MXPMO XMO XPREB VDD VDD {P} w=135n l=22n", f"MXPMOB XMOB XPREB VDD VDD {P} w=135n l=22n"]
            for side, bl, g in (("L", "WBL0", "WGB"), ("R", "WBLB0", "WG")):     # BL held while WGB pulls BLB, and the other way
                h = f"hold{side}"
                add += [f"MH{side} {bl} {h} VDD VDD {P} w=540n l=22n",
                        f"MH{side}1 {h} wsel0_8 VDD VDD {P} w=270n l=22n", f"MH{side}2 {h} {g} VDD VDD {P} w=270n l=22n",
                        f"MH{side}3 {h} wsel0_8 {h}x VSS {N} w=360n l=22n", f"MH{side}4 {h}x {g} VSS VSS {N} w=360n l=22n"]
            add.append(".options method=gear rshunt=1e10")
            deck = deck.replace("\n.ic ", "\n" + "\n".join(add) + "\n.ic ", 1)
            deck = replica1_far(deck)
        return run(deck, files, timeout)

    D.run = fixed
    D._flow_fixes = True
    return D


def use():
    """sram/dual.py, pointed here."""
    from sram import dual, port22
    import sram_bank_ctl as BC  # noqa: F401  (on the path once port22 is used)
    dual.setup = setup
    port22.wires = lambda rows=ROWS, cols=COLS: __import__("sram_bank_ctl").Pex(C.OUT / f"pex_{rows}x{cols}.json")
    return dual


def main():
    n = next((int(a[5:]) for a in sys.argv if a.startswith("JOBS=")), 4)
    what = sys.argv[1] if len(sys.argv) > 1 else "wires"
    t = time.time()
    if what == "wires":
        extract(*(int(a) for a in sys.argv[2:4] if "=" not in a))
        return 0
    os.environ.setdefault("SRAM_STEP", "0.25")     # the time step the column bench passed every corner with (port22.dual reads it)
    flow_fixes(setup())
    dual = use()
    if what == "cases":
        ok = dual.cases(n)
    else:
        dual.char(n)
        ok = True
    print(f"{what} in the {os.environ.get('SRAM_CORNER', 'tt')} corner: {time.time() - t:.0f} s", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
