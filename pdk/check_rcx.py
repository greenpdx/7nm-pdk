"""OpenRCX's rules against what they were made from: each calibration
pattern's capacitance as OpenRCX extracts it with the rules
(build/rcx/extracted.spef, by pdk/rcx/check.tcl) beside the field solver's
(build/rcx/reference.spef). From the repository's top folder:

    python3 pdk/check_rcx.py

The patterns of a wire over, under or between layers must agree within
LIMIT percent. (They agree within 0.5 percent on average; the worst are at
the 13.5 nm spacing of M1 and M3, which OpenRCX keeps as 13: its tables
are in whole nanometres.) The others are only shown: OpenRCX extracts a lone wire, and
a wire beside one of another layer (the diagonal patterns), otherwise than
its own patterns are drawn.
"""

import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIMIT = 7.0
MUST = ("O6", "U6", "OU6")


def totals(path):
    """Each net's total capacitance (fF) in a SPEF."""
    names, scale, out = {}, 1.0, {}
    for line in open(path):
        if line.startswith("*C_UNIT"):
            scale = 1000.0 if "PF" in line else 1.0
        elif m := re.match(r"\*(\d+) (\S+)$", line):
            names[m.group(1)] = m.group(2).replace("\\", "")  # a dot in a name is escaped
        elif m := re.match(r"\*D_NET (\S+) (\S+)", line):
            name = m.group(1)
            out[names.get(name[1:], name) if name.startswith("*") else name] = float(m.group(2)) * scale
    return out


def main():
    ref, ext = totals(ROOT / "build/rcx/reference.spef"), totals(ROOT / "build/rcx/extracted.spef")
    off = defaultdict(list)
    for name, cap in ref.items():
        # The third wire of a pattern is the one its rule is made from.
        if "cntx" in name or not name.endswith("_3") or cap <= 0:
            continue
        off[name.split("_")[0]].append((ext.get(name, 0.0) - cap) / cap * 100)
    bad = 0
    for kind, each in sorted(off.items()):
        worst = max(each, key=abs)
        must = kind in MUST
        ok = abs(worst) <= LIMIT
        bad += must and not ok
        print(f"{kind:4} {len(each):4} patterns  mean {sum(each) / len(each):+6.2f} %  worst {worst:+6.2f} %  "
              f"{'ok' if ok else 'FAIL' if must else 'shown only'}")
    sys.exit(1 if bad else 0)


main()
