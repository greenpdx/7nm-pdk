"""The two-port memory on this node, simulated: the 22 nm macro's circuits
(ptm22-pdk's tools) on this node's transistors (sram/port22.py) and wires
(sram/wires.py). Run where ngspice and ptm22-pdk are:

    python3 -m sram.dual cases [JOBS=n]    every access, into build/sram/<node>/dual_ctl_128x128_pex.json
    python3 -m sram.dual char [JOBS=n]     timing and power for Liberty, into build/sram/<node>/char_128x128_tt.json

In the typical corner; SRAM_CORNER=ss or ff in the environment for another (char_128x128_ss.json, _ff.json).

128 rows by 128 columns: 512 words of 32 bits.
"""
import json
import os
import shutil
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sram import port22, wires  # noqa: E402

ROWS, COLS = 128, 128
CLK_TR = 5            # ps: the clock's ramp in the cases
SLEWS_PS = [5, 20, 60]
LOADS_FF = [0.5, 2, 8]


def setup():
    D = port22.dual()
    path = wires.HERE / port22.NODE / f"wires_{ROWS}x{COLS}.json"
    if not path.exists():
        wires.main()
    shutil.copy(path, D.OUT / f"pex_{ROWS}x{COLS}.json")
    return D


def cases(n_jobs):
    D = setup()
    pex = port22.wires(ROWS, COLS)
    jobs = [(port22.CORNER, ROWS, COLS, name, dict(kw, over={"clk_tr": CLK_TR}, pex=pex)) for name, kw in D.cases(False)]
    with Pool(min(len(jobs), n_jobs)) as pool:
        res = pool.map(D.case, jobs, chunksize=1)
    # one file for every corner (sram_dual_char.py reads its corner's cases from it): this corner's replaced,
    # under a lock, as the corners may run side by side
    import fcntl
    path = D.OUT / f"dual_ctl_{ROWS}x{COLS}_pex.json"
    with open(D.OUT / f"dual_ctl_{ROWS}x{COLS}_pex.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        kept = [r for r in json.loads(path.read_text()) if r.get("corner") != port22.CORNER] if path.exists() else []
        res = kept + res
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(res, indent=1, default=float) + "\n")
        tmp.replace(path)
    res = [r for r in res if r.get("corner") == port22.CORNER]
    for r in res:
        print(("ok    " if r["ok"] else "FAILED"), r["case"], {k: v for k, v in r.items() if k.endswith(("_ps", "_mv", "_fj")) or k == "error"})
    return all(r["ok"] for r in res)


def char(n_jobs):
    setup()
    import sram_dual_char as C
    C.SLEWS_PS, C.LOADS_FF = SLEWS_PS, LOADS_FF
    C.SCALE[port22.CORNER] = 2 if port22.SLOWER > 1 else 1
    sys.argv = ["sram_dual_char.py", str(ROWS), str(COLS), port22.CORNER, f"JOBS={n_jobs}"]
    C.main()
    if port22.COLD:
        cold_leakage()


def cold_leakage():
    """Cold, the decks carry a shunt to ground at every node (port22.run) that leaks far more than
    the transistors. Its part falls as 1/R, so each part is measured with two shunts and the line
    through them is taken to no shunt at all."""
    D = setup()
    import sram_dual_char as C
    job = lambda part: (port22.CORNER, ROWS, COLS, part)
    got = {}
    for part in ("cell", "row", "control0", "control1", "group"):
        at = {}
        for ohm in (1e9, 2e9):
            os.environ["SRAM_SHUNT"] = f"{ohm:g}"
            at[ohm] = C.leak(job(part))
        got[part] = max(2 * at[2e9] - at[1e9], 0.0)
        print(f"leak {part}: {at[1e9]:.4g} nW at 1e9 ohm, {at[2e9]:.4g} at 2e9, {got[part]:.4g} with none", flush=True)
    os.environ.pop("SRAM_SHUNT")
    parts = {"array": got["cell"] * ((ROWS + 1) * (COLS + 1)), "row_drivers": got["row"] * 2 * (ROWS + 2),
             "control": got["control0"] + got["control1"], "groups": got["group"] * 2 * (COLS // 4)}
    path = D.OUT / f"char_{ROWS}x{COLS}_{port22.CORNER}.json"
    res = json.loads(path.read_text())
    res["leakage_nw"], res["leakage_parts_nw"] = round(sum(parts.values()), 1), {k: round(v, 1) for k, v in parts.items()}
    res["leakage_note"] = "taken to no shunt from runs with 1e9 and 2e9 ohm at every node"
    path.write_text(json.dumps(res, indent=1, default=float) + "\n")
    print(f"{port22.CORNER}: leakage {res['leakage_nw']} nW {res['leakage_parts_nw']}", flush=True)


if __name__ == "__main__":
    n = next((int(a[5:]) for a in sys.argv if a.startswith("JOBS=")), 20)
    if sys.argv[1] == "cases":
        sys.exit(0 if cases(n) else 1)
    if sys.argv[1] == "leak":
        sys.exit(cold_leakage())
    char(n)
