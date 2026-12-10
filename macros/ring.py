"""The ring oscillator macros: RO_REF, RO_TRNG and the DCO, built from library cells
and simulated whole in ngspice at every condition (macros/bench.py).

    python3 -m macros.ring [ro_ref] [ro_trng] [dco] [jitter] [step]   -> macros/<node>/*.json

A ring is a NAND2 (the enable) and an even number of inversions after it, so it holds
still with EN low and starts on one edge when EN rises. A ring's power does not depend
on its length (one edge is always on its way round), only on the cells it is made of,
so the slow rings are made of the delay cells.

RO_REF, the reference near 1 MHz for a clock monitor and a watchdog: a ring of
REF_RING and a ripple divider by 2^REF_DIV.

RO_TRNG, two rings of TRNG_RINGS delay cells that run free of each other, their
outputs raw, for a sampler to take random bits from their jitter.

DCO, a ring whose speed a code sets, with a divider by 2^DCO_DIV: after the NAND, one
section per code bit, 2^i buffers that a multiplexer takes in or passes by, then
DCO_FIXED buffers. Half a period is so many buffer delays, so the period rises by one
buffer delay for each step of the code and the frequency falls steadily.

CODE is taken into a register inside once in every period of CLK, half a period after
CLK's rising edge, by a strobe from the ring itself: just after the ring's falling edge
has passed the tap, DCO_TAP buffers beyond the sections. A multiplexer can switch
without a pulse only while both its inputs are low, so every section's buffers must have
emptied by then, and the rising edge must not yet be back. That is why the sections
stand longest first: a section that a step of one switches in has all the shorter ones
after it switched in before the step, so the edge is still on its way through them while
the long one empties; and the fixed buffers after the tap keep the rising edge away. With
the shortest first, a step from 63 to 64 put two more edges in the ring (run_step found it).
So CODE comes from flip-flops on CLK's rising edge, has half a period to arrive, and
may change by one a time.
"""
import math
import sys

from macros import bench as B

REF_RING = ("DLY_X4",) * 5 + ("DLY_X2",)
REF_DIV = 10
TRNG_RINGS = (2, 3)                 # DLY_X1 cells in each ring
DCO_BITS, DCO_FIXED, DCO_TAP, DCO_DIV = 7, 61, 30, 5
TARGET_MHZ = (40.0, 50.0)           # the chip's clock: the DCO must reach both ends at every condition
MAX_STEP = 0.02                     # of the frequency, for one step of the code
# How much slower than tt a condition is: only to set how long a run lasts.
SLOWER = {"tt": 1.0, "ss": 1.45, "ff": 0.8, "tt_n40c": 1.08, "tt_125c": 0.92}
K_BOLTZMANN = 1.380649e-23


def divider(net, clk, reset_b, stages, p):
    """A ripple counter: each stage toggles when the one before falls. Its last Q."""
    for i in range(1, stages + 1):
        net.add("DFFR_X1", CLK=clk, D=f"{p}qn{i}", RESET_B=reset_b, Q=f"{p}q{i}")
        net.add("INV_X1", A=f"{p}q{i}", Y=f"{p}qn{i}")
        clk = f"{p}qn{i}"
    return f"{p}q{stages}"


def ro_ref(net, en="en", out="clk", div=REF_DIV, p="r"):
    net.add("NAND2_X1", A=en, B=f"{p}fb", Y=f"{p}0")
    for i, cell in enumerate(REF_RING):
        net.add(cell, A=f"{p}{i}", X=f"{p}fb" if i == len(REF_RING) - 1 else f"{p}{i + 1}")
    q = divider(net, f"{p}fb", en, div, p)
    net.add("BUF_X2", A=q, X=out)
    return net


def trng_ring(net, cells, en="en", out="ro", p="t", buffer=True):
    net.add("NAND2_X1", A=en, B=f"{p}fb", Y=f"{p}0")
    net.chain("DLY_X1", f"{p}0", f"{p}fb", cells, f"{p}d")
    if buffer:
        net.add("BUF_X2", A=f"{p}fb", X=out)
    return net


def ro_trng(net, en="en", outs=("ro0", "ro1")):
    for i, cells in enumerate(TRNG_RINGS):
        trng_ring(net, cells, en, outs[i], f"t{i}")
    return net


def dco(net, en="en", code=None, out="clk", div=DCO_DIV, register=True, p="d"):
    code = code or [f"code{i}" for i in range(DCO_BITS)]
    sel = [f"{p}s{i}" for i in range(DCO_BITS)] if register else code
    net.add("NAND2_X1", A=en, B=f"{p}fb", Y=f"{p}n0")
    for k, i in enumerate(reversed(range(DCO_BITS))):       # the longest section first: see the module's text
        net.chain("BUF_X1", f"{p}n{k}", f"{p}e{k}", 2 ** i, f"{p}g{k}_")
        net.add("MUX2_X1", A0=f"{p}n{k}", A1=f"{p}e{k}", S=sel[i], X=f"{p}n{k + 1}")
    net.chain("BUF_X1", f"{p}n{DCO_BITS}", f"{p}tap", DCO_TAP, f"{p}fa")
    net.chain("BUF_X1", f"{p}tap", f"{p}fb", DCO_FIXED - DCO_TAP, f"{p}fc")
    q = divider(net, f"{p}tap", en, div, p)
    # the strobe that takes CODE in: CLK low, seen at the ring's falling edge at the tap
    net.add("INV_X1", A=f"{p}tap", Y=f"{p}tapn")
    net.add("DFFR_X1", CLK=f"{p}tapn", D=f"{p}qn{div}", RESET_B=en, Q=f"{p}ld")
    if register:
        for i in range(DCO_BITS):
            net.add("DFFR_X1", CLK=f"{p}ld", D=code[i], RESET_B=en, Q=sel[i])
    net.add("BUF_X4", A=q, X=out)
    return net


def period(net, cond, node, estimate_ps, extra=()):
    """A ring's period (s) between the second and third rising edges at `node`, and the
    power (W) over that period. The run starts from every node at 0 V with EN high."""
    vdd, half = cond["vdd"], cond["vdd"] / 2
    stop = 3.4 * estimate_ps * SLOWER[cond["name"]]
    m, log = B.run(B.head(cond) + [f"VEN en 0 {vdd}", *extra] + net.lines,
                   [f"tran 0.1p {stop:.0f}p uic", f"meas tran t1 when v({node})={half} rise=2",
                    f"meas tran t2 when v({node})={half} rise=3", "meas tran iavg avg i(vdd) from=t1 to=t2"])
    if "t2" not in m:
        raise RuntimeError(f"{cond['name']}: no third edge by {stop:.0f} ps\n{log[-800:]}")
    return m["t2"] - m["t1"], -m["iavg"] * vdd


def run_ro_ref():
    def one(name):
        cond = B.condition(name)
        net = ro_ref(B.Net(), div=1)
        t, p = period(net, cond, "rfb", 1000)
        return name, {"vdd": cond["vdd"], "temp": cond["temp"], "ring_mhz": 1e-6 / t, "out_mhz": 1e-6 / t / 2 ** REF_DIV,
                      "power_uw": p * 1e6}
    out = {"ring": list(REF_RING), "divide": 2 ** REF_DIV, "conditions": dict(B.each(one, B.CONDITIONS))}
    # the divider at speed: the ring and three stages, typical; the third output's period is eight of the ring's
    cond = B.condition("tt")
    net, vdd = ro_ref(B.Net(), div=3), cond["vdd"]
    w, _ = B.wave(B.head(cond) + [f"VEN en 0 {vdd}"] + net.lines, ["tran 0.2p 14000p uic"], ["v(rfb)", "v(rq3)"])
    ring, q3 = B.crossings(w[:, 0], w[:, 1], vdd / 2), B.crossings(w[:, 0], w[:, 2], vdd / 2)
    ratio = (q3[1] - q3[0]) / (ring[-1] - ring[-2])
    out["divider_check"] = {"stages": 3, "ratio": ratio, "ok": bool(abs(ratio - 8) < 0.05)}
    full = ro_ref(B.Net())
    out.update(cells=full.cells, devices=full.devices(), cell_area_um2=full.area())
    tt = out["conditions"]["tt"]
    spread = [c["out_mhz"] / tt["out_mhz"] - 1 for c in out["conditions"].values()]
    out["spread"] = [min(spread), max(spread)]
    out["ok"] = bool(out["divider_check"]["ok"] and 0.5 < tt["out_mhz"] < 2)
    print("RO_REF", {k: round(v["out_mhz"], 3) for k, v in out["conditions"].items()}, "MHz;",
          f"{tt['power_uw']:.1f} uW; divider ratio {ratio:.3f}", "OK" if out["ok"] else "FAILED")
    B.save("ro_ref", out)
    return out["ok"]


def run_ro_trng():
    jobs = [(name, i) for name in B.CONDITIONS for i in range(len(TRNG_RINGS))]

    def one(job):
        name, i = job
        cond = B.condition(name)
        net = trng_ring(B.Net(), TRNG_RINGS[i], out="ro")
        t, p = period(net, cond, "tfb", 25 * TRNG_RINGS[i] * 2)
        return {"vdd": cond["vdd"], "temp": cond["temp"], "ghz": 1e-9 / t, "period_ps": t * 1e12, "power_uw": p * 1e6}
    got = dict(zip(jobs, B.each(one, jobs)))
    out = {"rings": list(TRNG_RINGS), "cell": "DLY_X1",
           "conditions": {name: [got[name, i] for i in range(len(TRNG_RINGS))] for name in B.CONDITIONS}}
    full = ro_trng(B.Net())
    out.update(cells=full.cells, devices=full.devices(), cell_area_um2=full.area(), ok=True)
    print("RO_TRNG", {k: [round(r["ghz"], 2) for r in v] for k, v in out["conditions"].items()}, "GHz;",
          [round(r["power_uw"], 1) for r in out["conditions"]["tt"]], "uW")
    old = B.load("ro_trng") if (B.OUT / "ro_trng.json").exists() else {}
    out["jitter"] = old.get("jitter")
    B.save("ro_trng", out)
    return True


# ---- jitter: thermal noise put into the ring as current at every node


def open_cell(cell, name, nodes):
    """A library cell's netlist again under `name`, with inner `nodes` brought out as pins."""
    text = B.spice.cells(B.NODE).read_text()
    start = text.index(f".subckt {cell} ")
    body = text[start:text.index(".ends", start) + 5]
    first, rest = body.split("\n", 1)
    return f"{first.replace(cell, name, 1)} {' '.join(nodes)}\n{rest}\n"


def transconductance(cond, slow):
    """dI/dV (S) at mid supply of a delay cell's slow inverter, or of a plain inverter."""
    from cells import netlist
    import json
    nd, par = B.common.node(B.NODE), json.loads((B.ROOT / "parasitics" / f"{B.NODE}.json").read_text())
    c = netlist.Gen("G", ["A", "Y", "VDD", "VSS"], nd, par)
    c.slow("A", "Y") if slow else c.inv("A", "Y")
    half = cond["vdd"] / 2
    out = []
    for dv in (-0.005, 0.005):
        m, _ = B.run(B.head(cond) + [c.text(), f"VA a 0 {half + dv}", f"VY y 0 {half}", "X1 a y vdd 0 G"],
                     ["op", "let iy = i(vy)", "print iy"])
        out.append(m["iy"])
    return abs(out[1] - out[0]) / 0.01


def jitter(job):
    """Period jitter of one ring with noise: the standard deviation of PERIODS periods."""
    name, ring, gamma, noisy = job
    cond = B.condition(name)
    vdd, cells = cond["vdd"], TRNG_RINGS[ring]
    kt = K_BOLTZMANN * (cond["temp"] + 273.15)
    step = 0.05e-12
    inner = ["d1", "d2", "xn"]
    lines = B.head(cond) + [open_cell("DLY_X1", "DLY_OPEN", inner), f"VEN en 0 {vdd}", "X0 en fb n0 vdd 0 NAND2_X1"]
    g_slow, g_fast = transconductance(cond, True), transconductance(cond, False)
    nodes = [("n0", g_fast)]
    for i in range(cells):
        a, x = ("n0" if i == 0 else f"c{i}"), ("fb" if i == cells - 1 else f"c{i + 1}")
        lines.append(f"XD{i} {a} {x} vdd 0 c{i}_d1 c{i}_d2 c{i}_xn DLY_OPEN")
        nodes += [(f"c{i}_d1", g_slow), (f"c{i}_d2", g_slow), (f"c{i}_xn", g_fast), (x, g_fast)]
    if noisy:
        for k, (node, g) in enumerate(nodes):
            rms = math.sqrt(2 * kt * gamma * g / step)        # white, 4 k T gamma g A2/Hz one-sided
            lines.append(f"IN{k} {node} 0 dc 0 trnoise({rms:.4g} {step:.4g} 0 0)")
    est = 50e-12 * cells * SLOWER[name]
    w, _ = B.wave(lines, [f"tran {step:.4g} {est * (PERIODS + 4):.4g} uic"], ["v(fb)"])
    import numpy as np
    edges = B.crossings(w[:, 0], w[:, 1], vdd / 2)[3:]
    periods = np.diff(edges)
    return {"condition": name, "ring": ring, "noisy": noisy, "periods": len(periods), "period_ps": float(periods.mean() * 1e12),
            "sigma_fs": float(periods.std(ddof=1) * 1e15), "g_slow_us": g_slow * 1e6, "g_fast_us": g_fast * 1e6}


PERIODS = 400
SAMPLE_NS = {"every clock at 40 MHz": 25.0, "every 64 clocks at 40 MHz": 1600.0}


def entropy(sigma_s, period_s, sample_s):
    """A ring sampled every sample_s by a steady clock (Baudet et al., 2011): the jitter
    gathered between samples as a share of the period, q; a lower bound on a bit's Shannon
    entropy; and its min-entropy from the most the bit can lean one way."""
    q = sigma_s ** 2 * (sample_s / period_s) / period_s ** 2
    shannon = max(0.0, 1 - 4 / (math.pi ** 2 * math.log(2)) * math.exp(-4 * math.pi ** 2 * q))
    lean = min(0.5, 2 / math.pi * math.exp(-2 * math.pi ** 2 * q))
    return {"q": q, "shannon_bits": shannon, "min_entropy_bits": -math.log2(0.5 + lean)}


def run_jitter():
    gamma = B.common.assumptions()["macros"]["noise_gamma"]
    jobs = [(name, i, gamma, True) for name in B.CORNERS for i in range(len(TRNG_RINGS))] + [("tt", 0, gamma, False)]
    got = B.each(jitter, jobs)
    quiet = got[-1]
    rows = []
    for r in got[:-1]:
        t, s = r["period_ps"] * 1e-12, r["sigma_fs"] * 1e-15
        r["sigma_of_period"] = s / t
        r["sampled"] = {k: entropy(s, t, ns * 1e-9) for k, ns in SAMPLE_NS.items()}
        rows.append(r)
        print(f"jitter {r['condition']} ring {r['ring']}: period {r['period_ps']:.2f} ps, sigma {r['sigma_fs']:.1f} fs "
              f"({100 * r['sigma_of_period']:.3f} %), min-entropy per bit",
              {k: round(v["min_entropy_bits"], 4) for k, v in r["sampled"].items()})
    out = B.load("ro_trng")
    out["jitter"] = {"gamma": gamma, "periods": PERIODS, "rows": rows, "without_noise_sigma_fs": quiet["sigma_fs"],
                     "ok": bool(quiet["sigma_fs"] < 0.1 * min(r["sigma_fs"] for r in rows))}
    print("without noise:", round(quiet["sigma_fs"], 3), "fs")
    B.save("ro_trng", out)
    return out["jitter"]["ok"]


# ---- the DCO


def dco_period(job):
    name, code = job
    cond = B.condition(name)
    vdd = cond["vdd"]
    net = dco(B.Net(), div=1, register=False)
    bits = [f"VC{i} code{i} 0 {vdd if code >> i & 1 else 0}" for i in range(DCO_BITS)]
    t, p = period(net, cond, "dtap", 2 * 2.9 * (DCO_FIXED + 13 + code), bits)
    return t, p


CARRIES = sorted({0, 2 ** DCO_BITS - 1} | {2 ** j - 1 for j in range(DCO_BITS)} | {2 ** j for j in range(DCO_BITS)})
MORE = [20, 21, 42, 43, 85, 86, 95, 96, 111, 112, 119, 120, 123, 124, 125, 126]      # typical only: more neighbours


def run_dco():
    jobs = [(name, code) for name in B.CONDITIONS for code in CARRIES] + [("tt", code) for code in MORE]
    got = dict(zip(jobs, B.each(dco_period, jobs)))
    out = {"bits": DCO_BITS, "fixed": DCO_FIXED, "tap": DCO_TAP, "divide": 2 ** DCO_DIV, "target_mhz": TARGET_MHZ,
           "conditions": {}}
    ok = True
    for name in B.CONDITIONS:
        codes = sorted(c for n, c in jobs if n == name)
        rows = [{"code": c, "ring_period_ps": got[name, c][0] * 1e12, "mhz": 1e-6 / got[name, c][0] / 2 ** DCO_DIV,
                 "power_uw": got[name, c][1] * 1e6} for c in codes]
        # between neighbours measured (code, code + 1): the step; between others: falling
        steps = [(a["code"], 1 - b["mhz"] / a["mhz"]) for a, b in zip(rows, rows[1:]) if b["code"] == a["code"] + 1]
        falling = all(b["mhz"] < a["mhz"] for a, b in zip(rows, rows[1:]))
        lo, hi = rows[-1]["mhz"], rows[0]["mhz"]
        cond = B.condition(name)
        c = {"vdd": cond["vdd"], "temp": cond["temp"], "rows": rows, "min_mhz": lo, "max_mhz": hi,
             "smallest_step": min(s for _, s in steps), "largest_step": max(s for _, s in steps),
             "largest_step_any": 1 / (rows[0]["ring_period_ps"] / (rows[1]["ring_period_ps"] - rows[0]["ring_period_ps"])),
             "falling": falling, "covers_target": bool(lo <= TARGET_MHZ[0] and hi >= TARGET_MHZ[1])}
        c["ok"] = bool(falling and c["covers_target"] and 0 < c["smallest_step"] and c["largest_step"] <= MAX_STEP)
        ok &= c["ok"]
        out["conditions"][name] = c
        print(f"DCO {name}: {lo:.1f} to {hi:.1f} MHz, steps {100 * c['smallest_step']:.3f} to {100 * c['largest_step']:.3f} %, "
              f"{rows[len(rows) // 2]['power_uw']:.1f} uW", "OK" if c["ok"] else "FAILED")
    full = dco(B.Net())
    old = B.load("dco") if (B.OUT / "dco.json").exists() else {}
    out.update(cells=full.cells, devices=full.devices(), cell_area_um2=full.area(), ok=bool(ok), code_step=old.get("code_step"))
    B.save("dco", out)
    return ok


def run_step():
    """CODE changed while the ring runs, typical: 63 to 64 (every multiplexer switches) and
    back, with the whole macro but for a divider by 4, so that CODE is taken in every
    fourth period of the ring. No period may be shorter than the faster code's or longer
    than the slower one's (an extra pulse in the ring would halve one)."""
    cond = B.condition("tt")
    vdd = cond["vdd"]
    net = dco(B.Net(), div=2)
    a, b = 2 ** (DCO_BITS - 1) - 1, 2 ** (DCO_BITS - 1)
    t1, t2, stop = 7e-9, 14e-9, 21e-9
    src = []
    for i in range(DCO_BITS):
        va, vb = (vdd if a >> i & 1 else 0), (vdd if b >> i & 1 else 0)
        src.append(f"VC{i} code{i} 0 PWL(0 {va} {t1:.4g} {va} {t1 + 5e-12:.4g} {vb} {t2:.4g} {vb} {t2 + 5e-12:.4g} {va})")
    w, _ = B.wave(B.head(cond) + [f"VEN en 0 {vdd}", *src] + net.lines, [f"tran 0.1p {stop:.4g} uic"],
                  ["v(dtap)", "v(clk)"] + [f"v(ds{i})" for i in range(DCO_BITS)])
    import numpy as np
    edges = B.crossings(w[:, 0], w[:, 1], vdd / 2)
    periods = np.diff(edges)[2:]
    fast, slow = float(np.median(periods[edges[2:-1] < t1])), float(np.median(periods[(edges[2:-1] > t1 + 2e-9) & (edges[2:-1] < t2)]))
    out = {"from": a, "to": b, "periods": len(periods), "period_ps": [fast * 1e12, slow * 1e12],
           "shortest_ps": float(periods.min() * 1e12), "longest_ps": float(periods.max() * 1e12)}
    out["ok"] = bool(out["shortest_ps"] > 0.995 * fast * 1e12 and out["longest_ps"] < 1.005 * slow * 1e12 and slow > fast)
    full = B.load("dco")
    full["code_step"] = out
    B.save("dco", full)
    print("DCO code step", out, "OK" if out["ok"] else "FAILED")
    return out["ok"]


RUNS = {"ro_ref": run_ro_ref, "ro_trng": run_ro_trng, "dco": run_dco, "jitter": run_jitter, "step": run_step}

if __name__ == "__main__":
    names = sys.argv[1:] or list(RUNS)
    sys.exit(0 if all([RUNS[n]() for n in names]) else 1)
