"""The native macro's extracted netlist in ngspice: it works as a memory. In the corner SRAM_CORNER
names (tt by default):

    python3 -m sram.check_macro [rows bits]        (128 16 by default: 512 words of 4 bits)

The macro comes from the same generator as the 512 x 32 (sram/macro.py), narrower so that a
simulation of all of it, every transistor as extracted from its layout, ends in reasonable time.
The netlist is the flat extraction (sram/check.py, Extracted.spice), each net with its wire's
capacitance (no resistance), on this node's transistors (sram/port22.py). Every cell starts
holding 0, but those the checks write.

Three clock cycles, both ports driven only at their pins:
  1. port 0 writes word A (address 0) with one pattern;
  2. port 0 writes word B (every address bit the other way) with the opposite, while port 1 reads A;
  3. port 0 reads A while port 1 reads B.
Each read must give what was written: port 0's own word back, port 1 both words, so the two ports
decode an address to the same cells and a write leaves the other word alone. The clock-to-data time of the reads
is reported as well (for a full-size macro the characterization's numbers are the ones to use).

Writes build/sram/native/check_macro_<corner>.json; exits 1 if a read is wrong.

    python3 -m sram.check_macro powerup [ramp_ps] [rows bits]

The supply switched on instead (see powerup()): no word line may rise while it comes up, so that
the cells come up as the cell's power-up bench has them (the memory's top words are a PUF).
Writes build/sram/native/check_powerup_macro_<corner>_<ramp>ps.json.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sram import port22  # noqa: E402

R = port22.use()
import sram_periph as S  # noqa: E402  (ptm22-pdk's, set for this node)
from sram import cell as C  # noqa: E402
from sram import check as K  # noqa: E402
from sram import macro as M  # noqa: E402

CORNER = port22.CORNER
PERIOD = 1000 * port22.SLOWER        # ps
SETUP = 200 * port22.SLOWER          # ps: the inputs change this long before the clock rises


def ngspice(deck):
    """Run a deck (through sram/port22.py, which puts this node's transistors in); its m.txt."""
    import subprocess
    import tempfile
    import numpy as np
    with tempfile.TemporaryDirectory(prefix="sram_macro_") as tmp:
        path = Path(tmp) / "deck.sp"
        path.write_text(deck.replace("@DIR@", tmp))
        done = subprocess.run(["ngspice", "-b", str(path)], capture_output=True, text=True, timeout=6 * 3600,
                              env={"OMP_NUM_THREADS": "1", "PATH": "/usr/bin:/bin"})
        out = Path(tmp) / "m.txt"
        if not out.exists():
            raise RuntimeError((done.stdout + done.stderr)[-3000:])
        return np.loadtxt(out)


def bench(rows, bits):
    t0 = time.time()
    m = M.Macro(rows, bits).build()
    bad, lines, ex = M.check(m)
    if bad:
        raise SystemExit("\n".join(lines) + "\nthe macro is not clean")
    wires = ex.wires()
    text, pins = ex.spice("mac", wires)
    fix = lambda n: re.sub(r"[^A-Za-z0-9_]", "_", n)       # noqa: E731
    t1 = time.time()
    db = ex.db
    q_of = {}
    for layer, x, y, name in C.array_seeds(rows, bits, pairs=True):
        if name.endswith((".Q", ".QB")):
            net = ex.lvs.probe_net(ex.layers[layer], db.Point(C.nm(x), C.nm(y)))
            q_of[name] = fix(net.name)
    vdd = R.CORNERS[CORNER]["vdd"]
    width = bits // 4
    na = len([p for p in pins if re.fullmatch(r"A0_\d+", p)])
    a_word, b_word = 0, (1 << na) - 1
    pat_a = [(k % 2) for k in range(width)]
    pat_b = [1 - v for v in pat_a]
    edges = [PERIOD * (k + 1) for k in range(3)]
    t_end = edges[-1] + PERIOD

    def wave(node, values):
        """values[k]: the level for edge k (0 or 1), set SETUP before it and held."""
        pts, last = [(0, vdd * values[0])], values[0]
        for e, v in zip(edges, values):
            if v != last:
                pts += [(e - SETUP, vdd * last), (e - SETUP + 20, vdd * v)]
                last = v
        return f"v{node} {node} 0 {S.pwl(pts)}"

    clk = [(0, 0)]
    for e in edges:
        clk += [(e, 0), (e + 10, vdd), (e + PERIOD / 2, vdd), (e + PERIOD / 2 + 10, 0)]
    lines = [l for l in S.head(CORNER) if not l.startswith("vdda")] + [text, "xm " + " ".join(pins) + " mac", f"vclk CLK 0 {S.pwl(clk)}"]
    drive = {"EN0": [1, 1, 1], "WE0": [1, 1, 0], "EN1": [0, 1, 1]}
    for k in range(na):
        bit = lambda w: (w >> k) & 1                         # noqa: E731
        drive[f"A0_{k}"] = [bit(a_word), bit(b_word), bit(a_word)]
        drive[f"A1_{k}"] = [bit(a_word), bit(a_word), bit(b_word)]
    for g in range(width):
        drive[f"DIN0_{g}"] = [pat_a[g], pat_b[g], pat_b[g]]
    for p in pins:
        if p.startswith("WM0_"):
            drive[p] = [1, 1, 1]
    for p, v in drive.items():
        assert p in pins, p
        lines.append(wave(p, v))
    outs = [f"DOUT0_{g}" for g in range(width)] + [f"DOUT1_{g}" for g in range(width)]
    lines += [f"c{o} {o} VSS 2f" for o in outs]
    # Inner nets to look at (SRAM_PROBES=SAE,RA,...: the netlist's names), through the comparison's pairs.
    probes = {}
    want = [n.strip().upper() for n in os.environ.get("SRAM_PROBES", "").split(",") if n.strip()]
    if want:
        xref = ex.lvs.xref()
        for cp in xref.each_circuit_pair():
            for np_ in xref.each_net_pair(cp):
                a, b = np_.first(), np_.second()
                if a is not None and b is not None and b.name and b.name.upper() in want:
                    probes[b.name.upper()] = f"xm.{fix(a.name)}" if fix(a.name) not in pins else fix(a.name)
    ic = []
    for name, net in q_of.items():
        ic.append(f"v(xm.{net})={0 if name.endswith('.Q') else vdd}")
    lines += [".ic " + " ".join(ic[k:k + 1]) for k in range(len(ic))]
    lines += [".control", "option rshunt=1e12", "option klu", f"tran 1p {t_end:.0f}p uic",
              f"wrdata @DIR@/m.txt v(CLK) {' '.join(f'v({o})' for o in outs + list(probes.values()))}", ".endc", ".end"]
    deck = "\n".join(lines)
    if os.environ.get("PROBE_PS"):          # a short run, to see how long the whole would take
        deck = deck.replace(f"tran 1p {t_end:.0f}p uic", f"tran 1p {os.environ['PROBE_PS']}p uic")
    d = ngspice(deck)
    t2 = time.time()
    if os.environ.get("PROBE_PS"):
        raise SystemExit(f"{os.environ['PROBE_PS']} ps of {t_end:.0f} in {t2 - t1:.0f} s (extraction {t1 - t0:.0f} s)")
    t = d[:, 0] * 1e12
    v = {o: d[:, 2 * (n + 1) + 1] for n, o in enumerate(outs)}
    import numpy as np
    at = lambda o, ps: float(np.interp(ps, t, v[o]))      # noqa: E731
    got = {}
    for k, port, want in ((1, 1, pat_a), (2, 0, pat_a), (2, 1, pat_b)):
        sample = edges[k] + PERIOD - SETUP
        o_ = [f"DOUT{port}_{g}" for g in range(width)]
        read = [int(at(o, sample) > vdd / 2) for o in o_]
        delay = []
        for o in o_:
            c = S.crossing(t, v[o], vdd / 2, at(o, edges[k]) < vdd / 2, edges[k])
            if c is not None and c < edges[k] + PERIOD:
                delay.append(round(c - edges[k], 1))
        got[f"cycle {k + 1}, port {port}"] = {"dout": read, "want": want, "ok": read == want,
                                              "clock_to_data_ps": max(delay) if delay else None}
    res = {"corner": CORNER, "vdd": vdd, "rows": rows, "bits": bits, "transistors": len(ex.devices()),
           "period_ps": PERIOD, "words": {"A": a_word, "B": b_word}, "reads": got,
           "seconds": {"extract": round(t1 - t0), "simulate": round(t2 - t1)}}
    res["ok"] = all(g["ok"] for g in got.values())
    if probes:
        res["probes"] = {"t_ps": [round(x) for x in range(0, int(t_end), 25)]}
        for n, (name, node) in enumerate(probes.items()):
            col = d[:, 2 * (len(outs) + n + 1) + 1]
            res["probes"][name] = [round(float(np.interp(x, t, col)), 3) for x in res["probes"]["t_ps"]]
    return res


WL_LIMIT = 0.05      # V: the most a word line may rise while the supply comes up (a pass gate's threshold is ~0.25)


def powerup(rows, bits, ramp_ps, settle_ps=2000):
    """The supply ramped from 0 to its level in ramp_ps, every pin held low (as a powered-down
    driver leaves it), no node set to begin with. Every word line of both ports, the replica rows'
    and the lines that gate them (predecoded lines, write selects and strobes, the write's word line
    hold) are watched to the end, settle_ps after the ramp: if none rises past WL_LIMIT, no pass gate
    opens and the cells come up on their own transistors alone, as the cell's power-up bench
    (sram/powerup.py) has them. The cells' final split is reported as well; without mismatch in the
    extraction it shows only a pull every cell shares (none expected: the cell's halves are equal)."""
    import numpy as np
    t0 = time.time()
    m = M.Macro(rows, bits).build()
    bad, lines, ex = M.check(m)
    if bad:
        raise SystemExit("\n".join(lines) + "\nthe macro is not clean")
    text, pins = ex.spice("mac", ex.wires())
    fix = lambda n: re.sub(r"[^A-Za-z0-9_]", "_", n)       # noqa: E731
    db = ex.db
    q_of = {}
    for layer, x, y, name in C.array_seeds(rows, bits, pairs=True):
        if name.endswith((".Q", ".QB")):
            q_of[name] = fix(ex.lvs.probe_net(ex.layers[layer], db.Point(C.nm(x), C.nm(y))).name)
    watch = re.compile(r"(X?)(WWL\d+|RWL\d+|REPWL[01]|PA\d+|PB\d+|RA|WSEL\d|WENB\d|WHOLD|SAE|PREB)$")
    nets = {}
    xref = ex.lvs.xref()
    for cp in xref.each_circuit_pair():
        for np_ in xref.each_net_pair(cp):
            a, b = np_.first(), np_.second()
            if a is not None and b is not None and b.name:
                name = b.name.upper().split(".")[-1] if b.name.upper().startswith(("C0", "C1")) else b.name.upper()
                if watch.fullmatch(name) and name not in nets:
                    nets[name] = fix(a.name) if fix(a.name) in pins else f"xm.{fix(a.name)}"
    vdd = R.CORNERS[CORNER]["vdd"]
    t_end = ramp_ps + settle_ps
    head = [l for l in S.head(CORNER) if not l.startswith(("vdda", "vdd "))]
    lines = head + [f"vdd VDD 0 {S.pwl([(0, 0), (ramp_ps, vdd)])}", text, "xm " + " ".join(pins) + " mac"]
    lines += [f"v{p} {p} 0 0" for p in pins if p not in ("VDD", "VSS")]
    cells = sorted({n.rsplit(".", 1)[0] for n in q_of})
    nodes = list(nets.values()) + [f"xm.{q_of[c + s]}" for c in cells for s in (".Q", ".QB")]
    step = max(1, ramp_ps // 2000)
    lines += [".control", "option rshunt=1e12", "option klu", f"tran {step}p {t_end}p uic",
              f"wrdata @DIR@/m.txt v(VDD) {' '.join(f'v({n})' for n in nodes)}", ".endc", ".end"]
    t1 = time.time()
    d = ngspice("\n".join(lines))
    t2 = time.time()
    col = lambda k: d[:, 2 * (k + 1) + 1]                   # noqa: E731
    peak = {name: round(float(np.max(col(k))), 4) for k, name in enumerate(nets)}
    wl = {n: v for n, v in peak.items() if re.fullmatch(r"X?(WWL|RWL)\d+|X?REPWL[01]", n)}
    base = len(nets)
    ones = sum(int(col(base + 2 * i)[-1] > col(base + 2 * i + 1)[-1]) for i in range(len(cells)))
    split = [abs(float(col(base + 2 * i)[-1] - col(base + 2 * i + 1)[-1])) for i in range(len(cells))]
    worst = max(wl, key=wl.get)
    res = {"corner": CORNER, "vdd": vdd, "rows": rows, "bits": bits, "ramp_ps": ramp_ps, "settle_ps": settle_ps,
           "word_lines_watched": len(wl), "word_line_peak_v": {"worst": worst, "v": wl[worst]},
           "gating_lines_peak_v": {n: v for n, v in sorted(peak.items()) if n not in wl},
           "cells": len(cells), "ones": ones, "ones_share": round(ones / len(cells), 4),
           "cells_not_settled": sum(s < vdd / 2 for s in split),
           "seconds": {"extract": round(t1 - t0), "simulate": round(t2 - t1)}}
    res["ok"] = wl[worst] < WL_LIMIT and len(wl) >= 2 * rows + 2
    return res


def main():
    if sys.argv[1:2] == ["powerup"]:
        ramp = int(sys.argv[2]) if len(sys.argv) > 2 else 100
        rows, bits = (int(a) for a in (sys.argv[3:5] or ["128", "16"]))
        res = powerup(rows, bits, ramp)
        C.OUT.mkdir(parents=True, exist_ok=True)
        (C.OUT / f"check_powerup_macro_{CORNER}_{ramp}ps.json").write_text(json.dumps(res, indent=1, default=float) + "\n")
        print(f"{CORNER} supply ramped in {ramp} ps: {res['word_lines_watched']} word lines, the highest {res['word_line_peak_v']}; "
              f"gating lines' peaks {res['gating_lines_peak_v']}; {res['cells']} cells, {res['ones']} came up 1, "
              f"{res['cells_not_settled']} not settled; {res['seconds']} s")
        print("MACRO POWER-UP " + ("OK" if res["ok"] else "BAD"))
        return 0 if res["ok"] else 1
    rows, bits = (int(a) for a in (sys.argv[1:3] or ["128", "16"]))
    res = bench(rows, bits)
    C.OUT.mkdir(parents=True, exist_ok=True)
    (C.OUT / f"check_macro_{CORNER}.json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    for k, g in res["reads"].items():
        print(f"{CORNER} {k} reads {g['dout']} (wrote {g['want']}), the slowest output that changed {g['clock_to_data_ps']} ps "
              f"after the clock: {'ok' if g['ok'] else 'WRONG'}")
    print(f"{CORNER} {rows} x {bits} macro, {res['transistors']} transistors extracted: {res['seconds']} s")
    print("EXTRACTED MACRO " + ("OK" if res["ok"] else "BAD"))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
