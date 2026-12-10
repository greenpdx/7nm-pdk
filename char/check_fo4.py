"""Check a Liberty file against ngspice: FO4 delay of INV_X1.

The Liberty delay is interpolated (bilinear in log load and log slew) at a load of
four input capacitances (from the Liberty) and the FO4 slew measured by ngspice;
it must agree with the ngspice FO4 delay within AGREE. Also reads the leakage per
input state.

Usage: python3 -m char.check_fo4 <liberty file> [node]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402
from liberty.parser import parse_liberty  # noqa: E402

AGREE = 0.15


def values(group, name):
    attr = group[name]
    raw = attr if isinstance(attr, list) else [attr]
    text = ",".join(str(getattr(r, "value", r)) for r in raw)
    return np.array([float(v) for v in text.replace('"', "").replace("\\", "").split(",") if v.strip()])


def lookup(group, load, slew):
    i1 = values(group, "index_1")          # loads
    i2 = values(group, "index_2")          # slews
    v = values(group, "values").reshape(len(i1), len(i2))
    x, y = np.log(load), np.log(slew)
    lx, ly = np.log(i1), np.log(i2)
    i = int(np.clip(np.searchsorted(lx, x) - 1, 0, len(lx) - 2))
    j = int(np.clip(np.searchsorted(ly, y) - 1, 0, len(ly) - 2))
    tx = (x - lx[i]) / (lx[i + 1] - lx[i])
    ty = (y - ly[j]) / (ly[j + 1] - ly[j])
    return ((1 - tx) * (1 - ty) * v[i, j] + tx * (1 - ty) * v[i + 1, j]
            + (1 - tx) * ty * v[i, j + 1] + tx * ty * v[i + 1, j + 1])


def check(lib_path, node_name="7nm"):
    lib = parse_liberty(Path(lib_path).read_text())
    cell = next(c for c in lib.get_groups("cell") if c.args[0] == "INV_X1")
    pin_a = next(p for p in cell.get_groups("pin") if p.args[0] == "A")
    pin_y = next(p for p in cell.get_groups("pin") if p.args[0] == "Y")
    cin = float(pin_a["capacitance"])                         # pF
    timing = pin_y.get_groups("timing")[0]
    grid = json.loads((Path(lib_path).parent.parent / "build" / Path(lib_path).stem / "grid.json").read_text())
    ref = grid["fo4"]
    slew = ref["slew_s"] * 1e9
    rise = lookup(timing.get_groups("cell_rise")[0], 4 * cin, slew)
    fall = lookup(timing.get_groups("cell_fall")[0], 4 * cin, slew)
    lib_delay = (rise + fall) / 2 * 1e-9
    leak = {}
    for g in cell.get_groups("leakage_power"):
        leak[str(g["when"]).strip('"')] = float(g["value"])  # nW
    diff = lib_delay / ref["delay_s"] - 1
    out = {"ngspice_fo4_ps": ref["delay_s"] * 1e12, "liberty_fo4_ps": lib_delay * 1e12, "difference": diff,
           "ok": bool(abs(diff) <= AGREE), "cin_liberty_af": cin * 1e6, "cin_ngspice_af": ref["cin_f"] * 1e18,
           "leakage_nw": leak, "energy_per_transition_fj": ref["energy_per_transition_j"] * 1e15,
           "edp_fj_ps": ref["edp_js"] * 1e27}
    print(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    sys.exit(0 if check(sys.argv[1], *(sys.argv[2:3] or ["7nm"]))["ok"] else 1)
