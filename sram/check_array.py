"""The drawn bit cell simulated, in the corner SRAM_CORNER names (tt by default):

    python3 -m sram.check_array [rows bits]      (8 8 by default)

- The cell's margins with the sheet widths it is drawn with, beside those of the cell the
  scaled macro was simulated with (ptm22-pdk's bit cell bench on this node's transistors).
- The array's netlist as extracted from its layout (sram/check.py), with its wires'
  capacitance, in ngspice: the far cell is written 1 through port 0, read by both ports at
  once, written 0 and read again. A read is right if the bitline of the side that holds 0
  falls and the other stays up. The lines are driven and precharged by ideal switches: this
  is the array alone, not the macro.

Writes build/sram/native/check_array_<corner>.json; exits 1 if a read or a write is wrong.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sram import port22  # noqa: E402

R = port22.use()
import sram_bitcell as B  # noqa: E402  (ptm22-pdk's, set for this node)
import sram_periph as S  # noqa: E402
from sram import cell as C  # noqa: E402
from sram import check as K  # noqa: E402

CORNER = port22.CORNER
K_T = port22.SLOWER          # the bench's times against tt's


def sizes(drawn=True):
    """The cell in the bench's terms (nm of 22 nm width; port22.W0 is a sheet width)."""
    s = dict(B.SIZES10)
    if drawn:
        s.update({k: v / C.ND["sheet_width"] * port22.W0 for k, v in C.SIZE.items()})
    return s


def margins():
    out = {}
    for name, s in (("drawn", sizes()), ("scaled", sizes(False))):
        m = B.measure(s, CORNER)
        out[name] = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items()}
    return out


def array(rows, bits):
    gds = C.array(rows, bits)
    ex = K.Extracted(gds)
    wires = ex.wires()
    text, pins = ex.spice("arr", wires)
    i, j = rows - 1, bits - 1
    dev = ex.devices()
    q = next(s if d == f"BL{j}" else d for _, d, g, s, w, _ in dev if g == f"WWL{i}" and f"BL{j}" in (d, s))
    qb = next(s if d == f"BLB{j}" else d for _, d, g, s, w, _ in dev if g == f"WWL{i}" and f"BLB{j}" in (d, s))
    vdd = R.CORNERS[CORNER]["vdd"]
    T = lambda ps: ps * K_T  # noqa: E731

    def pulse(name, node, spans, level=None):
        pts, lv = [(0, 0)], level or vdd
        for a, b in spans:
            pts += [(T(a), 0), (T(a) + 5, lv), (T(b), lv), (T(b) + 5, 0)]
        return f"v{name} {node} 0 {S.pwl(pts)}"

    lines = [l for l in S.head(CORNER) if not l.startswith("vdda")] + [text, "xa " + " ".join(pins) + " arr",
             ".model sw sw(vt=0.3 vh=0.05 ron=200 roff=1e13)"]
    # Controls (1 V closes a switch): precharge of port 0's bitlines and of the read bitlines, the write driver.
    lines += [pulse("pre", "PRE", [(0, 100), (350, 480), (800, 900), (1150, 1280)], 1.0),
              pulse("wen", "WEN", [(100, 350), (900, 1150)], 1.0),
              pulse("wwl", f"WWL{i}", [(150, 300), (500, 700), (950, 1100), (1300, 1500)]),
              pulse("rwl", f"RWL{i}", [(500, 700), (1300, 1500)]),
              f"vd DIN 0 {S.pwl([(0, vdd), (T(800), vdd), (T(800) + 5, 0)])}",
              f"vdb DINB 0 {S.pwl([(0, 0), (T(800), 0), (T(800) + 5, vdd)])}"]
    for n, d in ((f"BL{j}", "DIN"), (f"BLB{j}", "DINB")):
        lines += [f"sp{n} {n} VDD PRE 0 sw", f"sw{n} {n} {d} WEN 0 sw"]
    for n in (f"RBL{j}", f"RBLB{j}"):
        lines.append(f"sp{n} {n} VDD PRE 0 sw")
    for p in pins:      # every other line: word lines off, bitlines held up
        if p in ("VDD", "VSS", f"WWL{i}", f"RWL{i}", f"BL{j}", f"BLB{j}", f"RBL{j}", f"RBLB{j}"):
            continue
        lines.append(f"v{p} {p} 0 0" if "WL" in p else f"r{p} {p} VDD 200")
    probes = [f"v(xa.{q})", f"v(xa.{qb})", f"v(BL{j})", f"v(BLB{j})", f"v(RBL{j})", f"v(RBLB{j})"]
    lines += [f".ic v(xa.{q})=0 v(xa.{qb})={vdd}", ".control", "option rshunt=1e12", f"tran 0.5p {T(1600)}p",
              f"wrdata @DIR@/a.txt {' '.join(probes)}", ".endc", ".end"]
    _, data = S.run("\n".join(lines), ["a.txt"])
    d = data["a.txt"]
    t = d[:, 0] * 1e12
    v = {k: d[:, 2 * n + 1] for n, k in enumerate(("q", "qb", "bl", "blb", "rbl", "rblb"))}
    import numpy as np
    at = lambda k, ps: float(np.interp(T(ps), t, v[k]))  # noqa: E731
    res = {"rows": rows, "bits": bits, "transistors": len(dev), "vdd": vdd,
           "wire_ff": {n: wires[n]["c_ff"] for n in (f"BL{j}", f"RBL{j}", f"WWL{i}", f"RWL{i}")}}
    res["write1"] = at("q", 340) > 0.9 * vdd and at("qb", 340) < 0.1 * vdd
    res["write0"] = at("q", 1140) < 0.1 * vdd and at("qb", 1140) > 0.9 * vdd
    for name, ts, low, high in (("read1", 690, ("blb", "rblb"), ("bl", "rbl")), ("read0", 1490, ("bl", "rbl"), ("blb", "rblb"))):
        res[name] = {k + "_v": round(at(k, ts), 4) for k in ("bl", "blb", "rbl", "rblb")}
        res[name]["ok"] = all(at(k, ts) < 0.5 * vdd for k in low) and all(at(k, ts) > 0.9 * vdd for k in high)
        res[name]["kept"] = (at("q", ts + 90) > 0.9 * vdd) == (name == "read1") and (at("qb", ts + 90) > 0.9 * vdd) == (name == "read0")
        fall = S.crossing(t, v[low[1]], vdd / 2, False, T(ts - 190))
        res[name]["read_bitline_half_ps"] = round(fall - T(ts - 190), 1) if fall else None
    res["ok"] = bool(res["write1"] and res["write0"] and all(res[r]["ok"] and res[r]["kept"] for r in ("read1", "read0")))
    return res


def main():
    rows, bits = (int(a) for a in (sys.argv[1:3] or ["8", "8"]))
    out = {"corner": CORNER, "margins": margins(), "array": array(rows, bits)}
    C.OUT.mkdir(parents=True, exist_ok=True)
    (C.OUT / f"check_array_{CORNER}.json").write_text(json.dumps(out, indent=1, default=float) + "\n")
    for name, m in out["margins"].items():
        print(f"{CORNER} {name:6} cell: " + ", ".join(f"{k} {v}" for k, v in m.items()), flush=True)
    a = out["array"]
    print(f"{CORNER} extracted {rows} x {bits} array, {a['transistors']} transistors: write 1 {a['write1']}, read 1 {a['read1']}, "
          f"write 0 {a['write0']}, read 0 {a['read0']}; wires {a['wire_ff']} fF")
    print("EXTRACTED ARRAY " + ("OK" if a["ok"] else "BAD"))
    return 0 if a["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
