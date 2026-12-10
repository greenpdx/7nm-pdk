"""Stage 1: I-V and C-V of NMOS and PMOS at one node and temperature, cached to npz.

1. Tune the gate work function so Ioff (Vgs = 0, Vds = VDD) hits the target:
   in a ballistic device a work-function shift is exactly a Vgs shift, so one
   Id-Vg sweep at Vds = VDD finds it.
2. Sweep the full grid (Vgs step 25 mV, Vds step 50 mV), one process per Vds line,
   each line continuing from the previous Vgs point.

PMOS is solved mirrored: its numbers are |Vgs|, |Vds|, |Id|.

A corner's temperature is the same device hotter or colder, so its gate keeps the
work function tuned at the baseline temperature: --gate-from 25.

Usage: python3 -m physics.run_iv [node] [temperature] [--jobs N] [--gate-from T]
"""
import argparse
import sys
import time
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

common.single_thread()
import numpy as np  # noqa: E402

from physics.negf import Sheet  # noqa: E402

CACHE = common.ROOT / "physics" / "cache"


def w_eff_um(nd):
    """Effective width of one device: 2 (W + T) per sheet, in um."""
    return nd["sheets"] * 2 * (nd["sheet_width"] + nd["sheet_thickness"]) * 1e-3


def tune(nd, kind, temp):
    """The gate offset (work function) that gives the Ioff target."""
    s = Sheet(nd, nd["carriers"][kind], temp)
    target = nd["device"]["ioff_target"] * w_eff_um(nd) / nd["sheets"]       # A per sheet
    margin = nd["sweep"]["tune_vgs_margin"]
    vgs = np.arange(-margin, 0.2001, 0.05)
    phi, cur = None, []
    for vg in vgs:
        r, phi = s.solve(vg, nd["vdd"], 0.0, phi)
        cur.append(r["current"])
    cur = np.array(cur)
    log_i = np.log10(np.maximum(cur, 1e-30))
    # the offset is where the gate must sit at Vgs = 0: the Vg that gave the target
    if cur[0] > target:
        # out of reach: take the lowest current point and say so
        return vgs[0], cur[0], vgs, cur, False
    vg_star = np.interp(np.log10(target), log_i, vgs)
    return vg_star, target, vgs, cur, True


def line(job):
    """One Vds line: Id, Qg and the carrier line density for every Vgs."""
    nd, kind, temp, offset, vds, vgs = job
    s = Sheet(nd, nd["carriers"][kind], temp)
    out = {"id": [], "qg": [], "n": [], "it": [], "ok": []}
    phi = None
    start = time.time()
    for vg in vgs:
        r, phi = s.solve(vg, vds, offset, phi)
        out["id"].append(r["current"])
        out["qg"].append(r["gate_charge"])
        out["n"].append(r["line_density"])
        out["it"].append(r["iterations"])
        out["ok"].append(r["converged"])
    out = {k: np.array(v) for k, v in out.items()}
    out["seconds"] = time.time() - start
    return out


def run(node_name, temp, jobs, gate_from=None):
    nd = common.node(node_name)
    sw = nd["sweep"]
    vdd = nd["vdd"]
    vgs = np.round(np.arange(0, vdd + 1e-9, sw["vgs_step"]), 4)
    vds = np.round(np.arange(0, vdd + 1e-9, sw["vds_step"]), 4)
    if vds[-1] < vdd - 1e-9:
        vds = np.append(vds, vdd)
    if vgs[-1] < vdd - 1e-9:
        vgs = np.append(vgs, vdd)
    CACHE.mkdir(parents=True, exist_ok=True)
    for kind in ("nmos", "pmos"):
        with common.timed("physics", node_name, f"negf_{kind}_{temp}C") as note:
            if gate_from is None:
                offset, ioff, tv, ti, reached = tune(nd, kind, temp)
                print(f"{kind}: gate offset {offset:+.4f} V, Ioff {'reached' if reached else 'NOT reached'}", flush=True)
            else:
                base = np.load(CACHE / f"{node_name}_{kind}_{gate_from}C.npz")
                offset, reached, tv, ti = float(base["gate_offset"]), bool(base["ioff_reached"]), base["tune_vgs"], base["tune_id"] / nd["sheets"]
                print(f"{kind}: gate offset {offset:+.4f} V, as tuned at {gate_from} C", flush=True)
            with Pool(jobs) as pool:
                lines = pool.map(line, [(nd, kind, temp, offset, v, vgs) for v in vds])
            s = Sheet(nd, nd["carriers"][kind], temp)
            sheets = nd["sheets"]
            data = {
                "node": node_name, "kind": kind, "temperature": temp,
                "vgs": vgs, "vds": vds, "x": s.x, "gate": np.array(s.x_gate),
                "id": np.array([l["id"] for l in lines]) * sheets,      # A per device, [vds, vgs]
                "qg": np.array([l["qg"] for l in lines]) * sheets,      # C per device
                "line_density": np.array([l["n"] for l in lines]) * sheets,   # per nm, all sheets
                "iterations": np.array([l["it"] for l in lines]),
                "converged": np.array([l["ok"] for l in lines]),
                "line_seconds": np.array([l["seconds"] for l in lines]),
                "gate_offset": offset, "ioff_reached": reached,
                "tune_vgs": tv, "tune_id": np.array(ti) * sheets,
                "w_eff_um": w_eff_um(nd), "vdd": vdd,
            }
            path = CACHE / f"{node_name}_{kind}_{temp}C.npz"
            np.savez_compressed(path, **data)
            bad = int((~data["converged"]).sum())
            points = data["id"].size
            note["note"] = (f"{points} bias points, {len(vds)} lines on {jobs} processes; "
                            f"{bad} not converged; mean {data['iterations'].mean():.1f} iterations")
            print(f"{kind}: {points} points, {bad} not converged -> {path.name}", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("node", nargs="?", default="7nm")
    p.add_argument("temperature", nargs="?", type=int, default=25)
    p.add_argument("--jobs", type=int, default=12)
    p.add_argument("--gate-from", type=int, default=None, help="keep the gate offset tuned at this temperature")
    a = p.parse_args()
    run(a.node, a.temperature, a.jobs, a.gate_from)


if __name__ == "__main__":
    main()
