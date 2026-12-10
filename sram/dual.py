"""The two-port memory on this node, simulated: the 22 nm macro's circuits
(ptm22-pdk's tools) on this node's transistors (sram/port22.py) and wires
(sram/wires.py). Run where ngspice and ptm22-pdk are:

    python3 -m sram.dual cases [JOBS=n]    every access, into build/sram/<node>/dual_ctl_128x128_pex.json
    python3 -m sram.dual char [JOBS=n]     timing and power for Liberty, into build/sram/<node>/char_128x128_tt.json

128 rows by 128 columns: 512 words of 32 bits.
"""
import json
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
    jobs = [("tt", ROWS, COLS, name, dict(kw, over={"clk_tr": CLK_TR}, pex=pex)) for name, kw in D.cases(False)]
    with Pool(min(len(jobs), n_jobs)) as pool:
        res = pool.map(D.case, jobs, chunksize=1)
    (D.OUT / f"dual_ctl_{ROWS}x{COLS}_pex.json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    for r in res:
        print(("ok    " if r["ok"] else "FAILED"), r["case"], {k: v for k, v in r.items() if k.endswith(("_ps", "_mv", "_fj")) or k == "error"})
    return all(r["ok"] for r in res)


def char(n_jobs):
    setup()
    import sram_dual_char as C
    C.SLEWS_PS, C.LOADS_FF = SLEWS_PS, LOADS_FF
    sys.argv = ["sram_dual_char.py", str(ROWS), str(COLS), "tt", f"JOBS={n_jobs}"]
    C.main()


if __name__ == "__main__":
    n = next((int(a[5:]) for a in sys.argv if a.startswith("JOBS=")), 20)
    if sys.argv[1] == "cases":
        sys.exit(0 if cases(n) else 1)
    char(n)
