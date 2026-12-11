"""Bench only, not part of the flow: stronger write strobe and negative bitline write assist in the bench (not part of the flow).
a: control's WEN1/WENB inverters 2x/3x, a local buffer per byte at the data bits.
b: negative bitline: the group's write pull-downs' sources on VNEG, a switch to VSS, a boost capacitor
   CB from VNEG to KICK; KICK = NOR(WG, WGB) through two inverters (falls ~3 gates after the drive).
c: both. Options: CB (fF), BL (the bitline's length against 128 rows: 0 or 1 as 128, 2 as 256 rows, h as
64 rows and q as 32, a local bitline of a hierarchical column; R, C and its cells scaled the same)."""
import json
import os
import re
import sys
from multiprocessing import Pool

import numpy as np

CB_FF = 1.5
BL_SCALE = {"False": 1, "0": 1, "True": 2, "1": 2, "2": 2, "h": 0.5, "q": 0.25}     # rows / 128
PROBES = ["WBL0", "WBLB0", "WBL128", "WBLB128", "WD", "WDB", "xg0.vneg", "xg0.kick", "WG", "WGB", "PREB", "WT0", "WT128", "xt.q", "xt.qb", "wenbl", "wenb3_8"]


def job(j):
    try:
        return job1(j)
    except Exception as e:
        return dict(tag=j[0], case=j[1], error=repr(e))


def job1(j):
    tag, name, kw, cb, bl2 = j
    from sram import native, dual, port22
    D = native.setup()
    import os
    D.STEP = float(os.environ.get("SRAM_STEP", "0.25"))
    import sram_bank_ctl as BC
    import sram_periph_layout as PL
    import sram_periph as S
    LG = D.LG
    strong, nbl = tag[0] in ("a", "c"), tag[0] in ("b", "c")
    nd = int(tag[1:] or 8)
    if strong:
        inv = LG.inv_cols

        def inv_cols(a, y, wp, wn, split=1440):
            if y.startswith("WENB"):
                wp, wn = 3 * wp, 3 * wn
            elif y.startswith("WEN1"):
                wp, wn = 2 * wp, 2 * wn
            return inv(a, y, wp, wn, split)
        LG.inv_cols = inv_cols
    if nbl:
        gn = PL.group_netlist

        def group_netlist():
            out = []
            for line in gn().splitlines():
                if line.startswith(("MWD ", "MWDB ")):
                    f = line.split()
                    f[3] = "VNEG"
                    line = " ".join(f)
                if line.startswith(".ends"):
                    p, n = "ptm22_pfet", "ptm22_nfet"
                    # kick after a fixed delay: X = NOR(WG, WGB), ND inverters (even), last one drives CB
                    out += [f"MXP1 XS WG VDD VDD {p} w=360n l=22n", f"MXP2 X WGB XS VDD {p} w=360n l=22n",
                            f"MXN1 X WG VSS VSS {n} w=120n l=22n", f"MXN2 X WGB VSS VSS {n} w=120n l=22n"]
                    prev = "X"
                    for i in range(nd):
                        nxt = "KICK" if i == nd - 1 else f"KD{i}"
                        wp, wn = (720, 480) if i == nd - 1 else (120, 80)
                        out += [f"MKD{i}P {nxt} {prev} VDD VDD {p} w={wp}n l=22n", f"MKD{i}N {nxt} {prev} VSS VSS {n} w={wn}n l=22n"]
                        prev = nxt
                    out += [f"MSW VNEG KICK VSS VSS {n} w=540n l=22n", f"CB VNEG KICK {cb}f"]
                out.append(line)
            return "\n".join(out)
        PL.group_netlist = group_netlist
    import time
    for _ in range(60):     # other jobs rewrite this file; retry a half-written read
        try:
            pex = json.loads((D.OUT / "pex_128x128.json").read_text())
            break
        except ValueError:
            time.sleep(1)
    bl = BL_SCALE[str(bl2)]
    if bl != 1:
        for k, v in pex.items():
            if isinstance(v, dict) and k[:2] == "BL" and k[2:].lstrip("B").isdigit():
                v["r_ohm"] *= bl
                v["c_ff"] *= bl
        S.C_CELL_BL *= bl       # the column's cells' contacts, scaled with the rows
    p = D.OUT / f"dbg_pex_{tag}_{name}_{cb}_{bl2}.json"
    p.write_text(json.dumps(pex))
    run = D.run

    def patched(deck, files, timeout=7200):
        if strong:      # the byte's local buffer at the data bits: the long line drives only its gate
            loads = re.findall(r"^(MLWENB3\S*) \S+ (\S+) ", deck, re.M)
            deck = re.sub(r"^(MLWENB3\S* \S+ )(\S+)( )", r"\1wenbl\3", deck, flags=re.M)
            deck = deck.replace(" wenb3_8 VDD VSS db", " wenbl VDD VSS db")
            c_local = json.loads(p.read_text()).get("WENB3", {}).get("c_ff", 20) / 4
            deck = deck.replace("\n.ic ", "\n" + "\n".join([
                "MBF1P wenbx wenb3_8 VDD VDD ptm22_pfet w=720n l=22n", "MBF1N wenbx wenb3_8 VSS VSS ptm22_nfet w=480n l=22n",
                "MBF2P wenbl wenbx VDD VDD ptm22_pfet w=2160n l=22n", "MBF2N wenbl wenbx VSS VSS ptm22_nfet w=1440n l=22n",
                f"cwenbl wenbl VSS {c_local:.4g}f"]) + "\n.ic ", 1)
            assert " wenbl VDD VSS db" in deck and loads
        return run(deck, files, timeout)
    D.run = patched
    store = {}
    mac = D.macro

    def macro(*a, **k):
        r = mac(*a, **k)
        store["r"] = r
        return r
    D.macro = macro
    probes = [k for k in PROBES if (nbl or not k.startswith("xg0.")) and (strong or k != "wenbl")]
    over = {"clk_tr": dual.CLK_TR, "probes": probes}
    r = D.case((port22.CORNER, 128, 128, name, dict(kw, over=over, pex=BC.Pex(p))))
    r.update(tag=tag, cb_ff=cb if nbl else None, bl2=bl2)
    if "r" in store:
        t, v, vdd = store["r"][0], store["r"][1], store["r"][2]
        win = t > 600
        for k in probes:
            s = v.get(f"probe:{k}")
            if s is None:
                continue
            r[f"min:{k}"] = round(float(np.min(s[win])), 3)
            up = next((round(float(t[i]), 1) for i in range(1, len(t)) if t[i] > 700 and s[i - 1] < vdd / 2 <= s[i]), None)
            dn = next((round(float(t[i]), 1) for i in range(1, len(t)) if t[i] > 700 and s[i - 1] > vdd / 2 >= s[i]), None)
            r[f"x:{k}"] = (up, dn)
    return r


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "abc"
    W0, W1 = dict(op0="write", value=1), dict(op0="write", value=0)
    jobs = {"abc": [("a", "p0_write0", W0, CB_FF, False), ("a", "p0_write1", W1, CB_FF, False),
                    ("b", "p0_write0", W0, CB_FF, False), ("b", "p0_write1", W1, CB_FF, False),
                    ("c", "p0_write0", W0, CB_FF, False), ("c", "p0_write1", W1, CB_FF, False)]}
    for a in sys.argv[2:]:
        tag, name, cb, bl2 = a.split(":")
        jobs.setdefault(which, []).append((tag, name, {"p0_write0": W0, "p0_write1": W1, "p0_read0": dict(op0="read", value=0),
                                                     "p0_read1": dict(op0="read", value=1)}[name], float(cb), bl2))
    js = jobs[which]
    with Pool(len(js), maxtasksperchild=1) as pool:
        out = pool.map(job, js, chunksize=1)
    json.dump(out, open(os.path.join("build", "sram", "native", f"bench_nbl_{which}.json"), "w"), default=float)
    for r in out:
        keep = ("tag", "case", "cb_ff", "bl2", "ok", "cells_ok", "write_slack_ps", "clk_to_wl_ps", "clk_to_sae_ps", "split0_mv",
                "clk_to_dout0_ps", "cycle0_ps", "energy_fj", "error")
        print({k: r.get(k) for k in keep}, {k: v for k, v in r.items() if k.startswith(("min:", "x:"))}, flush=True)
