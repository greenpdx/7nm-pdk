"""The corners' Liberty files against each other:

    python3 -m char.check_corners [node]   -> results/corners_<node>.json

  cells     every corner's file has the cells of the typical one, each with its timing
  order     ngspice's FO4 and the inverter's and the flip-flop's delays in Liberty: fast
            corner under typical under slow
  window    each flip-flop's setup time is positive and setup plus hold is positive (there is
            a window the data must keep clear of) in every corner
  leakage   the leakage of every cell with timing is there and positive
  opensta   OpenSTA reads each file without a warning
"""
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402
from liberty.parser import parse_liberty  # noqa: E402

import common  # noqa: E402
from char import spice  # noqa: E402

ORDER = ("ff", "tt", "ss")


def read(path):
    """{cell: {"leakage", "delay" (largest, ns), "setup", "hold", "arcs"}}."""
    lib = parse_liberty(path.read_text())
    out = {}
    for c in lib.get_groups("cell"):
        d = {"arcs": 0, "delay": None, "setup": None, "hold": None}
        try:
            d["leakage"] = float(c["cell_leakage_power"])
        except Exception:
            d["leakage"] = None
        for p in c.get_groups("pin"):
            for g in p.get_groups("timing"):
                kind = str(g["timing_type"]).strip('"') if "timing_type" in [a.name for a in g.attributes] else "combinational"
                for table in g.groups:
                    v = float(np.max(table.get_array("values")))
                    if table.group_name in ("cell_rise", "cell_fall"):
                        d["arcs"] += 1
                        d["delay"] = max(d["delay"] or 0.0, v)
                    elif table.group_name in ("rise_constraint", "fall_constraint") and kind.split("_")[0] in ("setup", "hold"):
                        k = kind.split("_")[0]
                        d[k] = max(d[k] if d[k] is not None else -1e9, v)
        out[str(c.args[0])] = d
    return out


def main(node_name):
    root = Path(__file__).resolve().parent
    paths = {c: root / "liberty" / f"sub10_{node_name}_{common.corner_tag(node_name, c)}.lib" for c in ORDER}
    libs = {c: read(p) for c, p in paths.items()}
    out, ok = {"files": {c: p.name for c, p in paths.items()}}, True

    tt = libs["tt"]
    missing = {c: sorted(n for n in tt if n not in libs[c] or (tt[n]["arcs"] and libs[c][n]["arcs"] != tt[n]["arcs"])) for c in ORDER}
    out["cells"] = {"count": len(tt), "missing_or_partial": missing, "ok": not any(missing.values())}
    print(f"cells: {len(tt)} in the typical file; missing or partial elsewhere: {missing}", "OK" if out["cells"]["ok"] else "FAILED")

    fo4 = {c: spice.fo4(node_name, corner=c)["delay_s"] * 1e12 for c in ORDER}
    seq = [n for n in tt if tt[n]["setup"] is not None]
    rows = {"fo4_ps": fo4}
    for n in ["INV_X1"] + seq:
        if all(n in libs[c] and libs[c][n]["delay"] for c in ORDER):
            rows[n + "_ps"] = {c: libs[c][n]["delay"] * 1e3 for c in ORDER}
    ordered = all(v["ff"] < v["tt"] < v["ss"] for v in rows.values()) and all(n + "_ps" in rows for n in ["INV_X1"] + seq)
    out["order"] = {"rows": rows, "ok": bool(ordered)}
    for k, v in rows.items():
        print(f"order {k}: " + ", ".join(f"{c} {v[c]:.2f}" for c in ORDER))
    print("order", "OK" if ordered else "FAILED")

    window, good = {}, bool(seq)
    for n in seq:
        for c in ORDER:
            d = libs[c].get(n, {})
            s, h = d.get("setup"), d.get("hold")
            fine = s is not None and h is not None and s > 0 and s + h > 0
            good &= fine
            window[f"{n} {c}"] = {"setup_ps": None if s is None else s * 1e3, "hold_ps": None if h is None else h * 1e3, "ok": bool(fine)}
            print(f"window {n} {c}: setup {s and s * 1e3:.2f} ps, hold {h and h * 1e3:.2f} ps" if fine else f"window {n} {c}: FAILED {s} {h}")
    out["window"] = {"rows": window, "ok": bool(good)}

    timed = [n for n, d in tt.items() if d["arcs"]]           # fillers, taps and the like have no devices that leak
    bad = {c: sorted(n for n in timed if not libs[c].get(n, {}).get("leakage") or libs[c][n]["leakage"] <= 0) for c in ORDER}
    out["leakage"] = {"missing": bad, "ok": not any(bad.values())}
    print(f"leakage: missing {bad}", "OK" if out["leakage"]["ok"] else "FAILED")

    text, code = "", 0
    for path in paths.values():             # one at a time: together OpenSTA compares the files' cells with each other
        r = subprocess.run(["sta", "-no_init", "-no_splash", "-exit", "/dev/stdin"], input=f"read_liberty {path}\nexit\n",
                           capture_output=True, text=True)
        text, code = text + r.stdout + r.stderr, code or r.returncode
    out["opensta"] = {"ok": code == 0 and not re.search(r"warning|error", text, re.I), "output": text[-2000:]}
    print("opensta", "OK" if out["opensta"]["ok"] else "FAILED\n" + text[-2000:])

    out["ok"] = bool(all(out[k]["ok"] for k in ("cells", "order", "window", "leakage", "opensta")))
    (root.parent / "results" / f"corners_{node_name}.json").write_text(json.dumps(out, indent=1) + "\n")
    print("CORNERS OK" if out["ok"] else "CORNERS FAILED")
    return out["ok"]


if __name__ == "__main__":
    sys.exit(0 if main(sys.argv[1] if len(sys.argv) > 1 else "7nm") else 1)
