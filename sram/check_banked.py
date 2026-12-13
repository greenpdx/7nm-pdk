"""The banked memory's extracted netlist in ngspice (as sram/check_macro.py does the bank's): it works as
one memory. In the corner SRAM_CORNER names (tt by default):

    python3 -m sram.check_banked [banks rows bits]     (2 128 16 by default: 1024 words of 4 bits)

Three words: A (address 0, the first bank), B (every address bit 1, the last bank) and C (the last bank,
its own address 0, so the same cells of another bank as A). Five clock cycles, both ports driven only at
their pins:
  1. port 0 writes A with one pattern;
  2. port 0 writes B with the opposite, while port 1 reads A;
  3. port 0 writes C with the opposite, while port 1 reads B;
  4. port 0 reads A, port 1 reads C;
  5. neither port enabled: both outputs must keep what they last read.
So each port reads from either bank and goes from one to the other, a write to one bank leaves the other's
cells at the same place alone (A is read after C is written), and the bank last read stays selected.

Writes build/sram/native/check_banked_<corner>.json; exits 1 if a read is wrong.
"""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sram import check_macro as CM  # noqa: E402  (sets this node's transistors up)
from sram import banked as BD  # noqa: E402
from sram import cell as C  # noqa: E402

S = CM.S
CORNER, PERIOD, SETUP = CM.CORNER, CM.PERIOD, CM.SETUP


def bench(banks, rows, bits):
    import numpy as np
    t0 = time.time()
    m = BD.Banked(banks, rows, bits).build()
    bad, lines, ex = BD.check(m)
    if bad:
        raise SystemExit("\n".join(lines) + "\nthe memory is not clean")
    text, pins = ex.spice("mac", ex.wires())
    fix = lambda n: re.sub(r"[^A-Za-z0-9_]", "_", n)       # noqa: E731
    db = ex.db
    q_of = {}
    for b in range(banks):
        for layer, x, y, name in C.array_seeds(rows, bits, x0=m.X[b], prefix=f"B{b}.", pairs=True):
            if name.endswith((".Q", ".QB")):
                q_of[name] = fix(ex.lvs.probe_net(ex.layers[layer], db.Point(C.nm(x), C.nm(y))).name)
    t1 = time.time()
    vdd = CM.R.CORNERS[CORNER]["vdd"]
    width = bits // 4
    na = len([p for p in pins if re.fullmatch(r"A0_\d+", p)])
    A, B, Cw = 0, (1 << na) - 1, (banks - 1) << m.na
    pat_a = [k % 2 for k in range(width)]
    pat_b = [1 - v for v in pat_a]
    edges = [PERIOD * (k + 1) for k in range(5)]
    t_end = edges[-1] + PERIOD

    def wave(node, values):
        pts, last = [(0, vdd * values[0])], values[0]
        for e, v in zip(edges, values):
            if v != last:
                pts += [(e - SETUP, vdd * last), (e - SETUP + 20, vdd * v)]
                last = v
        return f"v{node} {node} 0 {S.pwl(pts)}"

    clk = [(0, 0)]
    for e in edges:
        clk += [(e, 0), (e + 10, vdd), (e + PERIOD / 2, vdd), (e + PERIOD / 2 + 10, 0)]
    out = [l for l in S.head(CORNER) if not l.startswith("vdda")] + [text, "xm " + " ".join(pins) + " mac", f"vclk CLK 0 {S.pwl(clk)}"]
    drive = {"EN0": [1, 1, 1, 1, 0], "WE0": [1, 1, 1, 0, 0], "EN1": [0, 1, 1, 1, 0]}
    a0, a1 = [A, B, Cw, A, A], [A, A, B, Cw, Cw]
    for k in range(na):
        drive[f"A0_{k}"] = [(w >> k) & 1 for w in a0]
        drive[f"A1_{k}"] = [(w >> k) & 1 for w in a1]
    for g in range(width):
        drive[f"DIN0_{g}"] = [pat_a[g], pat_b[g], pat_b[g], pat_b[g], pat_b[g]]
    for p in pins:
        if p.startswith("WM0_"):
            drive[p] = [1] * 5
    for p, v in drive.items():
        assert p in pins, p
        out.append(wave(p, v))
    outs = [f"DOUT0_{g}" for g in range(width)] + [f"DOUT1_{g}" for g in range(width)]
    out += [f"c{o} {o} VSS 2f" for o in outs]
    out += [".ic " + f"v(xm.{net})={0 if name.endswith('.Q') else vdd}" for name, net in q_of.items()]
    out += [".control", "option rshunt=1e12", "option klu", f"tran 1p {t_end:.0f}p uic",
            f"wrdata @DIR@/m.txt v(CLK) {' '.join(f'v({o})' for o in outs)}", ".endc", ".end"]
    d = CM.ngspice("\n".join(out))
    t2 = time.time()
    t = d[:, 0] * 1e12
    v = {o: d[:, 2 * (n + 1) + 1] for n, o in enumerate(outs)}
    at = lambda o, ps: float(np.interp(ps, t, v[o]))      # noqa: E731
    got = {}
    checks = ((1, 1, "A", pat_a), (2, 1, "B", pat_b), (3, 0, "A", pat_a), (3, 1, "C", pat_b), (4, 0, "A, held", pat_a), (4, 1, "C, held", pat_b))
    for k, port, word, want in checks:
        o_ = [f"DOUT{port}_{g}" for g in range(width)]
        read = [int(at(o, edges[k] + PERIOD - SETUP) > vdd / 2) for o in o_]
        delay = []
        for o in o_:
            c = S.crossing(t, v[o], vdd / 2, at(o, edges[k]) < vdd / 2, edges[k])
            if c is not None and c < edges[k] + PERIOD:
                delay.append(round(c - edges[k], 1))
        # the held cycle: no output may cross at all
        got[f"cycle {k + 1}, port {port}, word {word}"] = {"dout": read, "want": want, "ok": read == want and not (word.endswith("held") and delay),
                                                           "clock_to_data_ps": max(delay) if delay else None}
    res = {"corner": CORNER, "vdd": vdd, "banks": banks, "rows": rows, "bits": bits, "transistors": len(ex.devices()),
           "period_ps": PERIOD, "words": {"A": A, "B": B, "C": Cw}, "reads": got,
           "seconds": {"build_check": round(t1 - t0), "simulate": round(t2 - t1)}}
    res["ok"] = all(g["ok"] for g in got.values())
    return res


def main():
    banks, rows, bits = (int(a) for a in (sys.argv[1:4] or ["2", "128", "16"]))
    res = bench(banks, rows, bits)
    C.OUT.mkdir(parents=True, exist_ok=True)
    (C.OUT / f"check_banked_{CORNER}.json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    for k, g in res["reads"].items():
        print(f"{CORNER} {k}: reads {g['dout']} (want {g['want']}), the slowest output that changed {g['clock_to_data_ps']} ps after the clock: "
              f"{'ok' if g['ok'] else 'WRONG'}")
    print(f"{CORNER} {banks} banks of {rows} x {bits}, {res['transistors']} transistors extracted: {res['seconds']} s")
    print("EXTRACTED BANKED " + ("OK" if res["ok"] else "BAD"))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
