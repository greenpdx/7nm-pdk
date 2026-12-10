"""How the memory's cells come up when the supply is switched on.

A cell's two inverters are equal by design, so the side it falls to at power-up
is set by its transistors' random threshold differences: a fingerprint of the
chip (a PUF), with the cells that are nearly balanced decided by noise (a source
of random bits). This bench measures what the macro's simulation model needs:

- each cell's offset: the voltage that would have to be added at one inverter's
  input for the cell to be exactly balanced. Its sign is the power-up value; its
  spread over many cells against the noise says how many cells are stable;
- the offsets' mean: a pull to one side that every cell shares. It is zero for a
  cell with equal halves (the 6T, and the 10T this node's two-port macro uses)
  and not for one with a read stack on one side only (an 8T) or with unequal
  wiring on the two storage nodes;
- the storage node's capacitance, for the thermal noise sqrt(kT / C).

    python3 -m sram.powerup [CELLS=1024] [JOBS=20]     -> sram/7nm/powerup.json

Each cell is simulated in ngspice with its own random thresholds (sigma = AVT /
sqrt(Weff Lg), port22.py), the supply ramped from 0, word lines low, bitlines on
the supply. The offset is found by bisection, all cells of a batch in one deck.
"""
import json
import math
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from . import port22 as P

P.use()
import sram_bitcell as B  # noqa: E402  (ptm22-pdk's, set for this node by use())

OUT = P.ROOT / "sram" / P.NODE / "powerup.json"
BATCH = 64
STEPS = 11                  # bisection steps from +-SPAN: 0.2 mV
SPAN = 0.2                  # V
RAMPS = {"0.1ns": 1e-10, "10ns": 1e-8, "1us": 1e-6}
# A storage node's wire (contacts and M1 across the cell's two inverters): 0.15 um
# of the cell's 0.35 um width at the field solver's capacitance per um.
C_WIRE = 0.15 * P.C_UM
K_B, T = 1.380649e-23, 298.15

S = dict(B.SIZES10)
DEVICES = {     # name: (drain, gate, source, kind, size key); G is QB behind the offset source
    "PUL": ("Q", "G", "VDD", "p", "pu"), "PDL": ("Q", "G", "0", "n", "pd"), "PGL": ("VDD", "0", "Q", "n", "pg"),
    "PUR": ("QB", "Q", "VDD", "p", "pu"), "PDR": ("QB", "Q", "0", "n", "pd"), "PGR": ("VDD", "0", "QB", "n", "pg"),
    "RPD": ("RN", "QB", "0", "n", "rpd"), "RPG": ("VDD", "0", "RN", "n", "rpg"),
    "RPDB": ("RNB", "Q", "0", "n", "rpd"), "RPGB": ("VDD", "0", "RNB", "n", "rpg"),
}
CELLS = {"6t": ["PUL", "PDL", "PGL", "PUR", "PDR", "PGR"],
         "8t": ["PUL", "PDL", "PGL", "PUR", "PDR", "PGR", "RPD", "RPG"],
         "10t": list(DEVICES)}


def thresholds(n, seed=1):
    """Each cell's devices' threshold shifts (V), the same cells for every case."""
    rng = np.random.default_rng(seed)
    z = rng.standard_normal((n, len(DEVICES)))
    sig = np.array([P.sigma_vth(S[k]) for *_, k in DEVICES.values()])
    return z * sig


def cell_lines(i, kind, dv, vos, imbalance):
    names = list(DEVICES)
    node = lambda x: x if x in ("VDD", "0") else f"{x}{i}"  # noqa: E731
    out = [f"Vos{i} G{i} QB{i} {vos:.6f}",
           f"Cq{i} Q{i} 0 {C_WIRE:.4g}", f"Cqb{i} QB{i} 0 {C_WIRE * (1 + imbalance):.4g}"]
    for name in CELLS[kind]:
        d, g, s, k, size = DEVICES[name]
        body = "VDD" if k == "p" else "0"
        out.append(f"M{name}{i} {node(d)} {node(g)} {node(s)} {body} ptm22_{k}fet_lp w={S[size]}n l=22n delvto={dv[names.index(name)]:.6f}")
    return out


def deck(kind, ramp, dvs, vos, imbalance):
    t0 = 0.1 * ramp
    stop = t0 + ramp + max(2e-9, 0.3 * ramp)
    lines = ["* power-up", ".lib ptm22 tt", ".temp 25", f"vdd VDD 0 pwl(0 0 {t0:.4g} 0 {t0 + ramp:.4g} {P.VDDA})"]
    for i, dv in enumerate(dvs):
        lines += cell_lines(i, kind, dv, vos[i], imbalance)
        lines.append(f".meas tran d{i} find par('v(Q{i})-v(QB{i})') at={stop * 0.999:.5g}")
    lines += [f".tran {ramp / 200:.4g} {stop:.5g} uic", ".end"]
    return "\n".join(lines) + "\n"


def sides(args):
    """One deck: which side each cell fell to (+1 Q high, -1 QB high, 0 not settled)."""
    kind, ramp, dvs, vos, imbalance = args
    said, _ = B.ngspice(deck(kind, ramp, dvs, vos, imbalance))
    out = np.zeros(len(dvs))
    for line in said.splitlines():
        part = line.split()
        if len(part) >= 3 and part[0].startswith("d") and part[1] == "=" and part[0][1:].isdigit():
            v = float(part[2])
            out[int(part[0][1:])] = 0 if abs(v) < 0.5 * P.VDDA else math.copysign(1, v)
    if "gave up" in said or not out.any():
        raise RuntimeError("ngspice: " + said[-400:])
    return out


def offsets(pool, kind, ramp, dvs, imbalance=0.0):
    """Each cell's offset (V): the source at the left inverter's input that balances it.
    A positive source raises that input and so pulls Q low, so the offset has the sign of
    the side the cell falls to with no source: positive, Q comes up high."""
    n = len(dvs)
    lo, hi = np.full(n, -SPAN), np.full(n, SPAN)
    first = None
    for step in range(STEPS + 1):
        vos = np.zeros(n) if step == 0 else (lo + hi) / 2
        got = np.concatenate(pool.map(sides, [(kind, ramp, dvs[a:a + BATCH], vos[a:a + BATCH], imbalance) for a in range(0, n, BATCH)]))
        if step == 0:
            first = got
            continue
        up = got > 0            # still falls to Q high: the balance is above this source
        lo, hi = np.where(up, vos, lo), np.where(up, hi, vos)
    return (lo + hi) / 2, first


def node_capacitance():
    """A storage node's capacitance (F) with the cell near balance at half the supply."""
    lines = ["* node capacitance", ".lib ptm22 tt", ".temp 25", f"vdd VDD 0 {P.VDDA / 2}", f"vqb QB0 0 {P.VDDA / 4}",
             f"vq Q0 0 dc {P.VDDA / 4} ac 1"]
    lines += [l for l in cell_lines(0, "10t", np.zeros(len(DEVICES)), 0.0, 0.0) if not l.startswith("Vos")]
    lines += ["Vos0 G0 QB0 0", ".ac lin 1 1e9 1e9", ".control", "run", "print imag(i(vq))", ".endc", ".end"]
    said, _ = B.ngspice("\n".join(lines) + "\n")
    for line in said.splitlines():
        if line.startswith("imag(i(vq))"):
            return abs(float(line.split("=")[1])) / (2 * math.pi * 1e9)
    raise RuntimeError("ngspice: " + said[-400:])


def summary(off, first):
    n = len(off)
    return {"cells": n, "mean_mv": round(float(off.mean()) * 1e3, 2), "sigma_mv": round(float(off.std(ddof=1)) * 1e3, 2),
            "mean_error_mv": round(float(off.std(ddof=1) / math.sqrt(n)) * 1e3, 2),
            "ones": round(float((first > 0).mean()), 4), "not_settled": int((first == 0).sum())}


def main():
    arg = dict(a.split("=") for a in sys.argv[1:] if "=" in a)
    n, jobs = int(arg.get("CELLS", 1024)), min(int(arg.get("JOBS", 20)), 24)
    dvs = thresholds(n)
    c_node = node_capacitance()
    noise = math.sqrt(K_B * T / c_node)
    result = {"node": P.NODE, "vdd": P.VDDA, "avt_mv_um": P.AVT_MV_UM, "c_wire_af": round(C_WIRE * 1e18, 1),
              "c_node_af": round(c_node * 1e18, 1), "noise_mv": round(noise * 1e3, 2),
              "sigma_vth_mv": {k: round(P.sigma_vth(S[k]) * 1e3, 1) for k in ("pu", "pd", "pg", "rpd")}, "cases": {}}
    cases = [("10t", 0.0), ("6t", 0.0), ("8t", 0.0), ("10t", 0.1)]
    keep = None
    with Pool(jobs) as pool:
        for kind, imbalance in cases:
            for ramp_name, ramp in RAMPS.items():
                off, first = offsets(pool, kind, ramp, dvs, imbalance)
                name = f"{kind}{'_c+10%' if imbalance else ''}_{ramp_name}"
                result["cases"][name] = summary(off, first)
                if name == "10t_1us":
                    keep = off
                print(name, result["cases"][name], flush=True)
                OUT.write_text(json.dumps(result, indent=1) + "\n")
    # the macro's cell at a slow ramp: what the simulation model takes
    sig = float(keep.std(ddof=1))
    p_one = 0.5 * (1 + np.vectorize(math.erf)(keep / (noise * math.sqrt(2))))
    flips = float((2 * p_one * (1 - p_one)).mean())                 # two power-ups of a cell differ
    stable = float(((p_one < 1e-2) | (p_one > 1 - 1e-2)).mean())    # the same value 99 times in 100
    result["model"] = {"cell": "10t", "ramp": "1us", "offset_sigma_mv": round(sig * 1e3, 2), "offset_mean_mv": round(float(keep.mean()) * 1e3, 2),
                       "noise_mv": round(noise * 1e3, 2), "stable_share": round(stable, 3), "distance_same_chip": round(flips, 4)}
    OUT.write_text(json.dumps(result, indent=1) + "\n")
    print("model", result["model"])


if __name__ == "__main__":
    main()
