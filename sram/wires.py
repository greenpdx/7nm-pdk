"""The memory's wires on this node: sram/<node>/wires_<rows>x<cols>.json.

There is no layout to extract them from here. They are the 22 nm macro's
wires (ptm22-pdk's extraction of its layout, sram/ptm22_wires_*.json: each
net's length, capacitance and resistance), carried to this node:

- lengths shrink with the bit cell: by its width along the word lines, by
  its height along the bitlines, by their mean elsewhere;
- capacitance per length is the 22 nm net's, times the ratio of the two
  nodes' minimum-pitch wires (the field solver's M1 here);
- resistance per length is the 22 nm net's, times the ratio of the two
  nodes' metal: 1x metal for a net on the thin layers there, 2x metal for
  one on the thick layers.

A transistor here is some five times faster than the 22 nm one and a thin
wire no better, so the long lines are set from this node's own stack instead.
A row is 76 nm, which holds two M3 tracks and one M5 track.

- Word lines: the row drivers stand in the middle of the array, so a line
  is two halves of half the columns. Its far end sees a quarter of the whole
  line's resistance behind the whole line's capacitance. Port 0's is M3
  strapped by the row's M5 track, port 1's read word line M3 alone.
- Bitlines: M2.
- The control lines along the array (precharge, sense enable, the data
  clock, the column and write selects): M5, three tracks wide, in the strips
  below and above the array.
- The predecoded address lines, the replica bitlines and the clock: M4.

Usage: python3 -m sram.wires [rows cols]
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from sram import port22 as P  # noqa: E402

# 22 nm: the 10T cell, the minimum-pitch wire's capacitance and the metals' resistance.
CELL22_W, CELL22_H = 1.398, 0.256              # um
C22_UM = (3.984e-4 * 0.032 + 2 * 5.678e-5) * 1e-12   # F per um
R22_THIN, R22_THICK = 0.75 / 0.032, 0.2667 / 0.064   # ohm per um, M1 to M3 and M4 up
# Here: M2 is 19 x 38 nm of 7 uohm cm copper, the 2x metal (M4, M5) 27 x 54 nm of 4.
R_M2 = 7.0e-8 / (19e-9 * 38e-9) * 1e-6
R_THICK = 4.0e-8 / (27e-9 * 54e-9) * 1e-6
R_WIDE = 4.0e-8 / (135e-9 * 54e-9) * 1e-6      # M5, three tracks wide


def table(rows, cols):
    src = json.loads((HERE / f"ptm22_wires_{rows}x{cols}.json").read_text())
    sx, sy = P.CELL10_W / CELL22_W, P.CELL_H / CELL22_H
    s = (sx * sy) ** 0.5
    c_ratio = P.C_UM / C22_UM
    width, height = cols * P.CELL10_W, rows * P.CELL_H
    strapped = 1 / (1 / P.R_THIN + 1 / R_THICK)
    out = {}
    for net, v in src.items():
        um, r_um = v["um"], v["r_ohm"] / v["um"] if v["um"] > 0.5 else 0.0
        thick = 0 < r_um < 1.1 * R22_THICK
        k = sx if re.fullmatch(r"X?(PREB|CKB?|SAE|RSB\d|WSEL\d|WENB\d)", net) else sy if re.fullmatch(r"X?(P[AB]\d+|RBL|RA)", net) else s
        w = {"um": um * k, "c_ff": v["c_ff"] * k * c_ratio,
             "r_ohm": v["r_ohm"] * k * (R_THICK / R22_THICK if thick else P.R_THIN / R22_THIN)}
        if re.fullmatch(r"WL\d+|RWL", net):          # port 0's word lines and its replica's
            w = {"um": 2 * width, "c_ff": 2 * width * P.C_UM * 1e15, "r_ohm": width * strapped / 4}
        elif re.fullmatch(r"XL\d+|XRWL", net):       # port 1's read word lines and its replica's
            w = {"um": width, "c_ff": width * P.C_UM * 1e15, "r_ohm": width * P.R_THIN / 4}
        elif re.fullmatch(r"(BLB?|XBB?)\d+", net):   # bitlines, read bitlines
            w = {"um": height, "c_ff": height * P.C_UM * 1e15, "r_ohm": height * R_M2}
        elif k == sx:                                 # along the array: the trunk wide, its branches as scaled
            w = {"um": w["um"], "c_ff": w["c_ff"] + 2 * width * P.C_UM * 1e15, "r_ohm": width * R_WIDE}
        elif k == sy or net == "CLK":
            w["r_ohm"] = w["um"] * R_THICK
        out[net] = {k2: round(x, 4) for k2, x in w.items()}
    for i in range(rows):                             # every row's lines, where the extraction names a few
        out.setdefault(f"WL{i}", out["WL0"])
        out.setdefault(f"XL{i}", out["XL0"])
    return out


def main():
    rows, cols = (int(a) for a in (sys.argv[1:3] or ["128", "128"]))
    t = table(rows, cols)
    path = HERE / P.NODE / f"wires_{rows}x{cols}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(t, indent=1) + "\n")
    for n in ("WL0", "XL0", "BL0", "XB0", "PREB", "CK", "SAE", "CLK", "PA0", "RBL"):
        if n in t:
            print(f"{n:6} {t[n]['um']:7.1f} um  {t[n]['c_ff']:6.2f} fF  {t[n]['r_ohm']:8.1f} ohm")
    print(f"{len(t)} nets -> {path.relative_to(HERE.parent)}")


if __name__ == "__main__":
    main()
