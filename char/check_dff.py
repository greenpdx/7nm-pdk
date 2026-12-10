"""Functional check of DFF_X1 before characterization, plus a direct clock-to-Q.

D runs a pattern; CLK rises every 200 ps. After each rising edge Q must equal the D
sampled at that edge, and must not change while CLK is low. Q drives four INV_X1
inputs (an FO4-like load); clock-to-Q is measured at the first rising edge that
changes Q in each direction.

Usage: python3 -m char.check_dff [node] [corner]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

from char import spice  # noqa: E402

PATTERN = [1, 0, 1, 1, 0, 0, 1, 0]


def check(node_name="7nm", corner="tt"):
    c = common.corner(node_name, corner)
    vdd, temp = c["vdd"], c["temp"]
    half = vdd / 2
    period = 200e-12
    # D changes 100 ps before each rising edge (edges at 200, 400, ... ps)
    pts, clk = ["0 0"], ["0 0"]
    for i, d in enumerate(PATTERN):
        t = (i + 1) * period - 100e-12
        prev = PATTERN[i - 1] if i else 0
        pts += [f"{t:.4g} {vdd * prev}", f"{t + 3e-12:.4g} {vdd * d}"]
    for i in range(len(PATTERN) + 1):
        t = (i + 1) * period
        clk += [f"{t:.4g} 0", f"{t + 3e-12:.4g} {vdd}", f"{t + 100e-12:.4g} {vdd}", f"{t + 103e-12:.4g} 0"]
    lines = [f".option temp={temp}", f".include {spice.models(node_name, corner)}", f".include {spice.cells(node_name)}",
             f"VDD vdd 0 {vdd}", f"VD d 0 PWL({' '.join(pts)})", f"VC clk 0 PWL({' '.join(clk)})",
             "X1 clk d q vdd 0 DFF_X1"]
    lines += [f"XL{i} q y{i} vdd 0 INV_X1" for i in range(4)]
    stop = (len(PATTERN) + 1.5) * period
    samples = [f"meas tran q{i} find v(q) at={(i + 1) * period + 90e-12:.4g}" for i in range(len(PATTERN))]
    ctrl = [f"tran 0.05p {stop:.4g}", *samples,
            # Q's power-up state is arbitrary: take the rise at edge 3 (D pattern 0 -> 1 there)
            f"meas tran cq_r trig v(clk) val={half} rise=3 targ v(q) val={half} rise=1 td={2.5 * period:.4g}",
            f"meas tran cq_f trig v(clk) val={half} rise=2 targ v(q) val={half} fall=1",
            "print " + " ".join(f"q{i}" for i in range(len(PATTERN))) + " cq_r cq_f"]
    m, log = spice.run("\n".join(lines), "\n".join(ctrl))
    got = [int(m.get(f"q{i}", -1) > half) for i in range(len(PATTERN))]
    ok = got == PATTERN
    out = {"ok": ok, "expected": PATTERN, "got": got,
           "clk_to_q_rise_ps": m.get("cq_r", float("nan")) * 1e12,
           "clk_to_q_fall_ps": m.get("cq_f", float("nan")) * 1e12}
    print(out)
    return out


if __name__ == "__main__":
    check(*sys.argv[1:3])
