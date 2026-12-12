"""Bench only, not part of the flow: one column of the 22 nm generator's circuit at this node, with its
wires' R and C (pex_128x128.json), for trying write and read fixes before they are drawn.

    python3 sram/bench_nbl.py NAME TAG:CASE:CB:BL ...     results in build/sram/native/bench_nbl_NAME.json

CASE is p0_write0, p0_write1, p0_read0 or p0_read1. CB is the boost capacitor in fF (option b). BL is the
bitline's length against 128 rows: 0 or 1 as 128, 2 as 256, h as 64 and q as 32, a local bitline of a
hierarchical column (R, C and the column's cells scaled the same). The options are the TAG's letters before
its first digit; the rest of it is a free label (w256ss is option w):
  a  stronger write strobe: control's WEN1/WENB inverters 2x/3x, a local buffer per byte at the data bits
  b  negative bitline: the group's write pull-downs' sources on VNEG, a switch to VSS, a boost capacitor CB
     from VNEG to KICK; KICK = NOR(WG, WGB) through inverters (the digits after the letters, 8 if none)
  c  both a and b
  k  a weak cross-coupled PMOS keeper on WD/WDB (KEEP_W nm wide; KEEP_ONLY=1 on the written group only)
  w  write-through precharge, as drawn in sram/periphery.py (through): the written column's high bitline
     held at VDD by a PMOS whose gate is NAND(WSEL, WG or WGB)
  s  port 0 reads with 3 sigma between the cell and its sense amplifier
The corner is SRAM_CORNER's (sram/port22.py). Environment, simulator only: SIM_FIX=1 the models with
RDSMOD=2, 50 ohm in series with each signal source and 0.2 fF on WD/WDB; SPICE_OPTS added as .options;
SRAM_STEP the time step in ps; C_DRAIN_AF the devices' drain node capacitance; DUMP_DECK writes the deck."""
import json
import os
import re
import sys
from multiprocessing import Pool

import numpy as np

CB_FF = 1.5
BL_SCALE = {"False": 1, "0": 1, "1": 1, "True": 2, "2": 2, "h": 0.5, "q": 0.25}     # rows / 128 (True: the old BL2 flag)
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
    if os.environ.get("SIM_FIX") == "1":   # bench only: the models with RDSMOD=2 (internal S/D nodes collapse)
        new = D.OUT / ("rdsmod2_" + port22.MODELS.name)
        txt = port22.MODELS.read_text()
        assert "RDSMOD=0" in txt
        new.write_text(txt.replace("RDSMOD=0", "RDSMOD=2"))
        assert str(port22.MODELS) in port22.HEAD
        port22.HEAD = port22.HEAD.replace(str(port22.MODELS), str(new))
    if os.environ.get("C_DRAIN_AF"):    # the device drain node's capacitance (port22 has 2 aF)
        port22.C_DRAIN = float(os.environ["C_DRAIN_AF"]) * 1e-18
    import sram_bank_ctl as BC
    import sram_periph_layout as PL
    import sram_periph as S
    LG = D.LG
    opts, digits = re.match(r"([a-z]*)(\d*)", tag).groups()     # the options: the letters before the first digit
    strong, nbl = "a" in opts or "c" in opts, "b" in opts or "c" in opts
    keeper = "k" in opts
    kw_p = int(os.environ.get("KEEP_W", "120"))
    nd = int(digits or 8)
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
    keep_only = os.environ.get("KEEP_ONLY", "") == "1"
    if keeper and not keep_only:      # weak cross-coupled PMOS keeper on the group's WD/WDB: holds the unwritten side high
        gk = PL.group_netlist

        def group_netlist_k():
            out = []
            for line in gk().splitlines():
                if line.startswith("MWD "):
                    out += [f"MKPL WD WDB VDD VDD ptm22_pfet w={kw_p}n l=22n", f"MKPR WDB WD VDD VDD ptm22_pfet w={kw_p}n l=22n"]
                out.append(line)
            return "\n".join(out)
        PL.group_netlist = group_netlist_k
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
    p = D.OUT / f"dbg_pex_{port22.CORNER}_{tag}_{name}_{cb}_{bl2}_{os.getpid()}.json"     # one per run: runs side by side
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
        if keeper and keep_only:    # the keeper on the written group (xg0) only, at its instance's WD/WDB/VDD
            m = re.search(r"^(xg0 [^\n]*)$", deck, re.M | re.I)
            assert m, "no xg0 instance"
            f = m.group(1).split()
            wd, wdb, vdd = f[3], f[4], f[10]
            deck = deck.replace("\n.ic ", "\n" + "\n".join([
                f"MKPL {wd} {wdb} {vdd} {vdd} ptm22_pfet w={kw_p}n l=22n",
                f"MKPR {wdb} {wd} {vdd} {vdd} ptm22_pfet w={kw_p}n l=22n"]) + "\n.ic ", 1)
            print("keeper on", wd, wdb, vdd, "|", m.group(1)[:200], flush=True)
        if os.environ.get("SIM_FIX") == "1":     # bench only: simulator fixes, not circuit changes
            out, nsrc = [], 0
            for line in deck.splitlines():       # 50 ohm in series with each top-level signal source
                f = line.split()
                if (len(f) >= 4 and f[0][:1].lower() == "v" and f[2] == "0" and "#" not in f[0]
                        and not re.search(r"dd|ss", f[0], re.I) and not re.search(r"dd|ss", f[1], re.I)):
                    out += [" ".join([f[0], f[1] + "_src", "0"] + f[3:]), f"R{f[0]}_s {f[1]}_src {f[1]} 50"]
                    nsrc += 1
                else:
                    out.append(line)
            deck = "\n".join(out)
            deck = deck.replace("\n.ic ", "\ncfix_wd WD 0 0.2f\ncfix_wdb WDB 0 0.2f\n.ic ", 1)
            print("simfix: sources", nsrc, "| head", port22.HEAD.splitlines()[0][:160], flush=True)
        # the drawn group's read-line precharge (sram/periphery.py, group): two PMOS hold MO and MOB at VDD while
        # PREB is low. The 22 nm group netlist has none, and a read line left low pulls its bitline down when the
        # column's read select opens: the read then starts the wrong way (130 mV at ff).
        assert "\nxg0 MO MOB " in deck
        deck = deck.replace("\n.ic ", "\nMPMO MO PREB VDD VDD ptm22_pfet w=135n l=22n\nMPMOB MOB PREB VDD VDD ptm22_pfet w=135n l=22n\n.ic ", 1)
        if "w" in opts:      # write-through precharge: the selected column's high side held at VDD during the write
            P, N = "ptm22_pfet", "ptm22_nfet"
            hold = []
            for side, bl, g in (("L", "WBL0", "WGB"), ("R", "WBLB0", "WG")):     # BL held when WGB pulls the other side
                h = f"hold{side}"
                hold += [f"MH{side} {bl} {h} VDD VDD {P} w=540n l=22n",
                         f"MH{side}1 {h} wsel0_8 VDD VDD {P} w=270n l=22n", f"MH{side}2 {h} {g} VDD VDD {P} w=270n l=22n",
                         f"MH{side}3 {h} wsel0_8 {h}x VSS {N} w=360n l=22n", f"MH{side}4 {h}x {g} VSS VSS {N} w=360n l=22n"]
            assert "\nMPB WBL0 pre_8 " in deck and "\nxg0 MO MOB WD WDB SAE WG WGB " in deck
            deck = deck.replace("\n.ic ", "\n" + "\n".join(hold) + "\n.ic ", 1)
        if "s" in opts and name.startswith("p0_read"):     # port 0 read with 3 sigma between the cell and its amplifier
            import math
            val = int(name[-1])
            sk = 3 / math.sqrt(2)                           # sram_dual_ctl's SKEW: 3 sigma shared by the two
            side = "L" if val == 0 else "R"                 # a 0 discharges WBL through MPGL and MPDL
            a = deck.index(".subckt c10w ")
            b = deck.index(".ends", a)
            blk = deck[a:b].splitlines()
            n_cell = 0
            for i, line in enumerate(blk):
                f = line.split()
                if f and f[0] in (f"MPG{side}", f"MPD{side}"):
                    w = float(re.search(r" w=([\d.]+)n", line).group(1))
                    blk[i] = line + f" delvto={sk / math.sqrt(2) * port22.sigma_vth(w):.5f}"
                    n_cell += 1
            deck = deck[:a] + "\n".join(blk) + "\n" + deck[b:]       # .ends on its own line
            a = deck.index(".subckt grp ")
            b = deck.index(".ends", a)
            blk = deck[a:b].splitlines()
            dev = "MSN" if val == 0 else "MSNB"
            n_sa = 0
            for i, line in enumerate(blk):
                f = line.split()
                if f and f[0] == dev:
                    w = float(re.search(r" w=([\d.]+)n", line).group(1))
                    blk[i] = line + f" delvto={sk * math.sqrt(2) * port22.sigma_vth(w):.5f}"
                    n_sa += 1
            deck = deck[:a] + "\n".join(blk) + "\n" + deck[b:]       # .ends on its own line
            assert n_cell == 2 and n_sa == 1, (n_cell, n_sa)
            print("3sigma:", name, "cell devices", n_cell, "amp", dev, flush=True)
        spice_opts = os.environ.get("SPICE_OPTS", "")
        if os.environ.get("DUMP_DECK"):
            (D.OUT / f"dump_{tag}_{name}.sp").write_text(deck)
            raise RuntimeError("deck dumped")
        if spice_opts:      # solver settings for the bench only
            deck = deck.replace("\n.ic ", f"\n.options {spice_opts}\n.ic ", 1)
            assert f".options {spice_opts}" in deck
        return run(deck, files, timeout)
    D.run = patched
    store = {}
    mac = D.macro

    def macro(*a, **k):
        r = mac(*a, **k)
        store["r"] = r
        return r
    D.macro = macro
    probes = [k for k in PROBES + (["holdL", "holdR"] if "w" in opts else []) if (nbl or not k.startswith("xg0.")) and (strong or k != "wenbl")]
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
