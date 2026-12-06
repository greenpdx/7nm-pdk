"""Choose the NAND4_X1 NMOS width so its pull-down roughly balances its pull-up.

For each width factor (wider sheets, same 3-sheet stack), FO4 through the bottom
input D (the slowest: it discharges the whole stack). The choice is the smallest
factor whose fall delay is within 10 % of the rise delay, or the most balanced one
that still fits half the cell. Written to cells/<node>/sizing.json.

Usage: python3 -m cells.size_nand4 [node]
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

from cells import netlist  # noqa: E402
from char import spice  # noqa: E402

FACTORS = [1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
BALANCED = 0.10


def size(node_name):
    rows = []
    with common.timed("characterization", node_name, "nand4_sizing") as note, tempfile.TemporaryDirectory() as tmp:
        for f in FACTORS:
            try:
                path = netlist.build(node_name, ["NAND4_X1"], {"nand4_nmos_width": f}, Path(tmp) / f"n{f}.spice")
            except ValueError:
                break                                     # no longer fits the cell
            r = spice.fo4(node_name, "NAND4_X1", pin="D", cells_path=path)
            rows.append({"width": f, "tphl_ps": r["tphl_s"] * 1e12, "tplh_ps": r["tplh_s"] * 1e12,
                         "ratio": r["tphl_s"] / r["tplh_s"]})
            print(rows[-1], flush=True)
        ok = [r for r in rows if abs(r["ratio"] - 1) <= BALANCED]
        pick = ok[0] if ok else min(rows, key=lambda r: abs(r["ratio"] - 1))
        note["note"] = f"{len(rows)} widths; chose {pick['width']} (fall/rise {pick['ratio']:.2f})"
    out = common.ROOT / "cells" / node_name / "sizing.json"
    data = json.loads(out.read_text()) if out.exists() else {}
    data.update({"nand4_nmos_width": pick["width"], "nand4_sweep": rows,
                 "nand4_rule": f"smallest NMOS width factor with FO4 fall within {BALANCED:.0%} of rise (input D)"})
    out.write_text(json.dumps(data, indent=1))
    return pick


if __name__ == "__main__":
    print(size(sys.argv[1] if len(sys.argv) > 1 else "7nm"))
