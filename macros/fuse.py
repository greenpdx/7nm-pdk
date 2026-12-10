"""The fuse macro's circuits, simulated around a fuse that is a resistor: 100 ohm whole,
10 kohm or more blown (assumptions.yaml, fuse).

    python3 -m macros.fuse [program] [sense] [shift] [grounded]   -> macros/<node>/efuse.json

The bit cell. The fuse sits between the cell's node F and ground. A thick-oxide PMOS
from the fuse supply VQPS to F programs it: only with VQPS at 1.8 V can any current
that matters reach a fuse. A read reaches F through a thick-oxide NMOS, the cell's
select, whose gate the core's logic drives: when the fuse opens during programming, F
rises to VQPS, and this transistor keeps the core side under the core supply less a
threshold whether it is on or off. No core transistor sees the fuse supply.

Programming. The cell's PMOS is switched from the core's logic through a level shifter
on VQPS (two thick-oxide NMOS pulling against a weak crossed PMOS pair). With VQPS at
ground the shifter's outputs and the PMOS's source are at ground: nothing can turn it on.

Reading. A sense amplifier at the core supply, a latch of two crossed inverters whose
NMOS sources go down two lines: the fuses' (every cell's select hangs on it) and the
reference's (a 1 kohm resistor of the same metal behind the same select, on a line of
the same capacitance). First the latch's outputs are held high and equal while the
selected fuse and the reference each take a current, until the lines have settled.
Then the outputs are let go: the one over less resistance falls first and the latch
ends it, with no current left. The whole fuse's side falls: the bit reads 0. A blown
one's, even badly blown at 2 kohm, stays high: 1.

Checks (macros/<node>/efuse.json), each in every corner:
  program   the current through a whole fuse against the blow current; the core side's
            voltage with F at VQPS; the wire and via area the path needs
  sense     the resistance at which the bit turns over, for SAMPLES sense amplifiers with
            random threshold and capacitance mismatch: it must lie between 100 ohm and
            the weak 2 kohm for every one, with 4 sigma to spare each way; and what a read
            does to a fuse: its current, and how much it can warm the neck
  shift     the level shifter switches the programming PMOS on and off
  grounded  with VQPS at ground, every input combination: the fuse's current
"""
import json
import math
import sys

from macros import bench as B

CONDITIONS = {**{c: (c, None) for c in B.CORNERS}, "ss_n40c": ("ss", -40)}      # and the slow process cold
PROGRAM_FINS = 64          # the programming PMOS
CASCODE_FINS = 96          # the cell's select, a thick-oxide NMOS
LATCH_N, LATCH_P, HOLD_P = 8.0, 4.0, 16.0   # the latch's NMOS and PMOS, and the PMOS that hold it before a read
OUT_FF = 1.0               # fF on each output: a wire and a gate         # the sense amplifier's crossed PMOS
SHIFT = {"n_fins": 8, "p_fins": 1, "p_length_nm": 600}
SAMPLES = 48
CELL_PITCH_UM = 0.5        # along the sense line
SETTLE = 200e-12           # s: a run starts with every node at 0 V and the supplies stepping on; currents are read after this


def a():
    return B.common.assumptions()["fuse"]


def io():
    from models import io_device
    return io_device


def cond(name):
    corner, temp = CONDITIONS[name]
    c = B.condition(corner, temp=temp)
    c["name"] = name
    c["vqps"] = io().corner(B.NODE, corner)["vdd"]
    return c


def geometry():
    f, par = a(), json.loads((B.ROOT / "parasitics" / f"{B.NODE}.json").read_text())["m1"]
    pdk = B.common.assumptions()["pdk"]
    rsq = pdk["resistivity_uohm_cm"][1] * 1e-8 / (par["thickness_nm"] * 1e-9)
    area_cm2 = f["neck_width"] * par["thickness_nm"] * 1e-14
    blow = f["blow_current_density"] * area_cm2
    return {"sheet_ohm": rsq, "intact_ohm": rsq * f["neck_length"] / f["neck_width"], "neck_area_cm2": area_cm2,
            "blow_current_a": blow, "reference_length_um": f["reference_ohm"] / rsq * f["reference_width"] * 1e-3,
            "reference_area_cm2": f["reference_width"] * par["thickness_nm"] * 1e-14}


def head(c, ramp=False):
    """ramp: the core supply rises over 100 ps, for the runs that start with every node at 0 V."""
    io_lib = B.ROOT / "models" / ("bsimcmg_7nm_io.lib" if c["corner"] == "tt" else f"bsimcmg_7nm_io_{c['corner']}.lib")
    return B.head(c, supply=False) + [f".include {io_lib}", f"VDD vdd 0 PWL(0 0 100p {c['vdd']})" if ramp else f"VDD vdd 0 {c['vdd']}"]


def core(name, pins, build):
    from cells import netlist
    nd, par = B.common.node(B.NODE), json.loads((B.ROOT / "parasitics" / f"{B.NODE}.json").read_text())
    c = netlist.Gen(name, pins, nd, par)
    build(c)
    return c.text()


def sigma(kind, w_um, l_um):
    return a()["mismatch_avt_mv_um"][kind] * 1e-3 / math.sqrt(w_um * l_um)


def weff(width):
    nd = B.common.node(B.NODE)
    return nd["sheets"] * 2 * (nd["sheet_width"] + nd["sheet_thickness"]) * width * 1e-3     # um


def bus_capacitance():
    """One sense line: the other cells' select transistors' drains and the wire."""
    par = json.loads((B.ROOT / "parasitics" / f"{B.NODE}.json").read_text())
    bits = a()["bits"]
    per_um = par["gate_contact"]["c_gate_drain"] / weff(1.0)        # a drain's, per um of gate width: the core's value
    select_um = CASCODE_FINS * io().width_um(io().io())
    return (bits - 1) * per_um * select_um + bits * CELL_PITCH_UM * par["m1"]["c_per_um"]


# ---- the sense amplifier


def sense_deck(c, r_fuse, dv=None, dcap=0.0, sel=True):
    """The sense amplifier with one cell selected. dv: threshold shifts (V) of
    [latch PMOS a, b, latch NMOS a, b, select a, b]. Select rises at 225 ps, the latch is let go at 400 ps."""
    f, vdd = a(), c["vdd"]
    dv = dv or [0.0] * 6
    cap = bus_capacitance()

    def amp(k):
        k.device("pmos", "A", "PCB", "VDD", HOLD_P)
        k.device("pmos", "B", "PCB", "VDD", HOLD_P)
        k.device("pmos", "A", "PCB", "B", HOLD_P / 2)
        k.device("pmos", "A", "GPA", "VDD", LATCH_P)
        k.device("pmos", "B", "GPB", "VDD", LATCH_P)
        k.device("nmos", "A", "GNA", "SA", LATCH_N)
        k.device("nmos", "B", "GNB", "SB", LATCH_N)
    lines = head(c, ramp=True) + [core("AMP", ["A", "B", "GPA", "GPB", "GNA", "GNB", "PCB", "SA", "SB", "VDD", "VSS"], amp),
                       "X1 a b gpa gpb gna gnb pcb sa sb vdd 0 AMP",
                       f"VPA gpa b {dv[0]}", f"VPB gpb a {dv[1]}", f"VNA gna b {dv[2]}", f"VNB gnb a {dv[3]}",
                       f"VSEL sel 0 PWL(0 0 220p 0 225p {vdd if sel else 0})", f"VSA sga sel {dv[4]}", f"VSB sgb sel {dv[5]}",
                       f"VPC pcb 0 PWL(0 0 400p 0 405p {vdd})",
                       f"XCA sa sga f 0 nfet_io_7 nfin={CASCODE_FINS}", f"XCB sb sgb fr 0 nfet_io_7 nfin={CASCODE_FINS}",
                       f"VIF f fx 0", f"RF fx 0 {r_fuse}", f"RR fr 0 {f['reference_ohm']}",
                       f"CSA sa 0 {cap:.4g}", f"CSB sb 0 {cap * (1 + dcap):.4g}",
                       f"CA a 0 {OUT_FF * 1e-15:.4g}", f"CB b 0 {OUT_FF * (1 - dcap) * 1e-15:.4g}"]
    return lines


def decide(job):
    """True if the bit reads 1 (blown): the fuse's line stays high."""
    name, r_fuse, dv, dcap = job
    c = cond(name)
    m, log = B.run(sense_deck(c, r_fuse, dv, dcap), ["tran 0.2p 800p uic", "meas tran va find v(a) at=790p",
                                                     "meas tran vb find v(b) at=790p"])
    if "va" not in m:
        raise RuntimeError(log[-1500:])
    return m["va"] > m["vb"], abs(m["va"] - m["vb"]) / c["vdd"]


def turnover(job):
    """The fuse resistance at which this sense amplifier's bit turns over, by bisection
    (on a log scale) between 20 ohm and 20 kohm."""
    name, dv, dcap = job
    lo, hi = math.log10(20), math.log10(20000)
    if decide((name, 10 ** lo, dv, dcap))[0] or not decide((name, 10 ** hi, dv, dcap))[0]:
        return None
    for _ in range(9):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if decide((name, 10 ** mid, dv, dcap))[0] else (mid, hi)
    return 10 ** ((lo + hi) / 2)


def read_current(name):
    """The current a read puts through a whole fuse: its peak, and its charge."""
    import numpy as np
    c = cond(name)
    w, _ = B.wave(sense_deck(c, geometry()["intact_ohm"]), ["tran 0.1p 800p uic"], ["i(vif)", "v(a)", "v(b)"])
    w = w[w[:, 0] > SETTLE]
    t, i = w[:, 0], np.abs(w[:, 1])
    g, f = geometry(), a()
    peak = float(i.max())
    i2t = float(np.trapezoid(i ** 2, t))
    # the neck's warming in one read if no heat left it: integral of J2 rho dt over the heat capacity
    rho = B.common.assumptions()["pdk"]["resistivity_uohm_cm"][1] * 1e-8
    warming = i2t * rho / ((g["neck_area_cm2"] * 1e-4) ** 2 * f["heat_capacity"])
    return {"condition": name, "peak_ua": peak * 1e6, "peak_of_blow_density": peak / g["blow_current_a"],
            "charge_fc": float(np.trapezoid(i, t) * 1e15), "after_ua": float(i[-1] * 1e6), "warming_k": warming,
            "heat_of_a_program_pulse": i2t / (g["blow_current_a"] ** 2 * f["program_pulse"])}


def run_sense():
    import numpy as np
    f, g = a(), geometry()
    rng = np.random.default_rng(7)
    lg = B.common.node(B.NODE)["gate_length"] * 1e-3
    s_p, s_n = sigma("core", weff(LATCH_P), lg), sigma("core", weff(LATCH_N), lg)
    s_cas = sigma("io", CASCODE_FINS * io().width_um(io().io()), io().io()["gate_length"] * 1e-3)
    draws = [([*rng.normal(0, s_p, 2), *rng.normal(0, s_n, 2), *rng.normal(0, s_cas, 2)],
              float(rng.normal(0, f["bus_capacitance_spread"]))) for _ in range(SAMPLES)]
    names = list(CONDITIONS)
    jobs = [(n, [0.0] * 6, 0.0) for n in names] + [(n, [float(v) for v in dv], dc) for n in names for dv, dc in draws]
    got = B.each(turnover, jobs)
    out = {"sigma_mv": {"latch_pmos": s_p * 1e3, "latch_nmos": s_n * 1e3, "select": s_cas * 1e3}, "samples": SAMPLES,
           "bus_capacitance_ff": bus_capacitance() * 1e15, "conditions": {}}
    ok = True
    for k, n in enumerate(names):
        mine = got[len(names) + k * SAMPLES: len(names) + (k + 1) * SAMPLES]
        bad = sum(1 for r in mine if r is None or not g["intact_ohm"] < r < f["weak_ohm"])
        r = np.array([x if x else 0.0 for x in mine])
        row = {"turnover_ohm": got[k], "lowest_ohm": float(r.min()), "highest_ohm": float(r.max()),
               "median_ohm": float(np.median(r)), "sigma_ohm": float(r.std(ddof=1)), "wrong": bad,
               "sigmas_above_intact": float((np.median(r) - g["intact_ohm"]) / r.std(ddof=1)),
               "sigmas_below_weak": float((f["weak_ohm"] - np.median(r)) / r.std(ddof=1))}
        ok &= bad == 0 and min(row["sigmas_above_intact"], row["sigmas_below_weak"]) > 4
        out["conditions"][n] = row
        print(f"sense {n}: turns over at {row['turnover_ohm']:.0f} ohm; with mismatch {row['lowest_ohm']:.0f} to "
              f"{row['highest_ohm']:.0f} ohm; {row['sigmas_above_intact']:.1f} sigma above a whole fuse, "
              f"{row['sigmas_below_weak']:.1f} below a weak one; {bad} wrong")
    out["read"] = B.each(read_current, names)
    for r in out["read"]:
        print(f"read {r['condition']}: peak {r['peak_ua']:.0f} uA ({100 * r['peak_of_blow_density']:.0f} % of the blow density), "
              f"{r['charge_fc']:.1f} fC, warms the neck {r['warming_k']:.0f} K at most, {r['after_ua']:.2f} uA after")
    ok &= all(r["heat_of_a_program_pulse"] < 1e-3 and r["after_ua"] < 5 and r["warming_k"] < f["read_warming_limit"] for r in out["read"])
    full = [decide((n, r, None, 0.0)) for n in names for r in (g["intact_ohm"], f["weak_ohm"], f["blown_ohm"])]
    out["full_swing"] = min(d for _, d in full)        # the outputs' difference at the end, of the supply
    ok &= out["full_swing"] > 0.9
    out["ok"] = bool(ok)
    return update("sense", out)


# ---- programming


def shifter():
    s = SHIFT
    return "\n".join([".subckt SHIFT in inb out outb vq",
                      f"XN1 outb in 0 0 nfet_io_7 nfin={s['n_fins']}", f"XN2 out inb 0 0 nfet_io_7 nfin={s['n_fins']}",
                      f"XP1 outb out vq vq pfet_io_7 nfin={s['p_fins']} l={s['p_length_nm']}e-9",
                      f"XP2 out outb vq vq pfet_io_7 nfin={s['p_fins']} l={s['p_length_nm']}e-9", ".ends",
                      ".subckt IOINV a y vq", "XP y a vq vq pfet_io_7 nfin=8", "XN y a 0 0 nfet_io_7 nfin=4", ".ends"])


def cell(r_fuse):
    """One bit cell: PGB switches the programming PMOS; CA is the read side."""
    return [f"XPG f pgb vqps vqps pfet_io_7 nfin={PROGRAM_FINS}", "VIF f fx 0", f"RF fx 0 {r_fuse}",
            f"XCA ca vdd f 0 nfet_io_7 nfin={CASCODE_FINS}"]       # select on: the most its core side can reach


def program(name):
    c, g, f = cond(name), geometry(), a()
    out = {"condition": name, "vqps": c["vqps"], "temp": c["temp"]}
    for key, r in (("intact", g["intact_ohm"]), ("blown", f["blown_ohm"])):
        m, log = B.run(head(c) + [f"VQ vqps 0 PWL(0 0 1n {c['vqps']})", "VPG pgb 0 0", "RCA ca 0 1e9"] + cell(r),
                       ["tran 10p 20n uic", "meas tran ifuse find i(vif) at=19n", "meas tran vf find v(f) at=19n",
                        "meas tran vca find v(ca) at=19n"])
        out[key] = {"current_ma": m["ifuse"] * 1e3, "f_v": m["vf"], "core_side_v": m["vca"]}
    out["of_blow_current"] = out["intact"]["current_ma"] * 1e-3 / g["blow_current_a"]
    out["core_side_limit_v"] = c["vdd"] * 1.1
    return out


def run_program():
    g, f = geometry(), a()
    rows = B.each(program, list(CONDITIONS))
    most = max(r["intact"]["current_ma"] for r in rows) * 1e-3
    pdk = B.common.assumptions()["pdk"]
    par = json.loads((B.ROOT / "parasitics" / f"{B.NODE}.json").read_text())["m1"]
    need_cm2 = most / (f["path_limit"] * f["blow_current_density"])
    cut_nm2 = par["width_nm"] ** 2
    out = {"geometry": g, "rows": rows, "largest_current_ma": most * 1e3,
           "path_area_nm2": need_cm2 * 1e14, "first_cuts": math.ceil(need_cm2 * 1e14 / cut_nm2),
           "m1_width_nm": need_cm2 * 1e14 / par["thickness_nm"],
           "m5_width_nm": need_cm2 * 1e14 / (4 * par["width_nm"])}     # M5 is 4 x M1's width thick
    ok = True
    for r in rows:
        good = r["of_blow_current"] >= f["program_margin"] and r["blown"]["core_side_v"] < r["core_side_limit_v"]
        ok &= good
        print(f"program {r['condition']}: {r['intact']['current_ma']:.2f} mA at {r['vqps']} V = {r['of_blow_current']:.2f} x the blow "
              f"current; core side {r['blown']['core_side_v']:.3f} V with the fuse open (F at {r['blown']['f_v']:.2f} V)",
              "" if good else "FAILED")
    out["ok"] = bool(ok)
    return update("program", out)


def shift(name):
    """The level shifter from a core inverter, through two thick-oxide inverters, onto as many
    programming PMOS gates as a row line carries; IN high must bring PGB low and back."""
    import numpy as np
    c = cond(name)
    vdd, vq = c["vdd"], c["vqps"]
    lines = head(c) + [shifter(), f"VQ vqps 0 {vq}", f"VIN in0 0 PWL(0 0 2n 0 2.01n {vdd} 12n {vdd} 12.01n 0)",
                       "X0 in0 inb vdd 0 INV_X1", "X1 inb in vdd 0 INV_X1",
                       "XS in inb o ob vqps SHIFT", "XB1 o b1 vqps IOINV", "XB2 b1 pg vqps IOINV", "XB3 pg pgb vqps IOINV"]
    lines += [f"XL{k} fl{k} pgb vqps vqps pfet_io_7 nfin={PROGRAM_FINS}" for k in range(2)] + ["RL0 fl0 0 100", "RL1 fl1 0 1e6"]
    w, _ = B.wave(lines, ["tran 5p 22n"], ["v(pgb)", "v(o)", "i(vq)"])
    t, pgb = w[:, 0], w[:, 1]
    fall = t[(t > 2e-9) & (pgb < 0.1 * vq)]
    rise = t[(t > 12e-9) & (pgb > 0.9 * vq)]
    return {"condition": name, "vdd": vdd, "vqps": vq, "temp": c["temp"],
            "on_ns": float(fall[0] * 1e9 - 2) if len(fall) else None, "off_ns": float(rise[0] * 1e9 - 12) if len(rise) else None,
            "idle_high_v": float(pgb[t < 2e-9][-1]), "idle_current_ua": float(-w[t < 2e-9, 3][-1] * 1e6)}


def run_shift():
    rows = B.each(shift, list(CONDITIONS))
    ok = True
    for r in rows:
        good = r["on_ns"] is not None and r["off_ns"] is not None and r["idle_high_v"] > 0.98 * r["vqps"]
        ok &= good
        print(f"shifter {r['condition']}: on in {r['on_ns']} ns, off in {r['off_ns']} ns, idle {r['idle_high_v']:.3f} V",
              "" if good else "FAILED")
    return update("shift", {"sizes": SHIFT, "rows": rows, "ok": bool(ok)})


def grounded(job):
    """VQPS at ground: the fuse's current for a programming input and a read select, each 0 or 1."""
    name, prog, sel = job
    c = cond(name)
    vdd = c["vdd"]
    lines = sense_deck(c, geometry()["intact_ohm"], sel=bool(sel))
    lines = [x for x in lines if not x.startswith(("VIF", "RF "))]
    lines += [shifter(), "VQ vqps 0 0", f"VIN in 0 {vdd * prog}", "X9 in inb vdd 0 INV_X1",
              "XS in inb o ob vqps SHIFT", "XB1 o b1 vqps IOINV", "XB2 b1 pg vqps IOINV", "XB3 pg pgb vqps IOINV",
              f"XPG f pgb vqps vqps pfet_io_7 nfin={PROGRAM_FINS}", "VIF f fx 0", f"RF fx 0 {geometry()['intact_ohm']}"]
    import numpy as np
    w, _ = B.wave(lines, ["tran 0.2p 2n uic"], ["i(vif)", "i(vq)"])
    w = w[w[:, 0] > SETTLE]
    return {"condition": name, "prog": prog, "select": sel, "peak_fuse_ua": float(np.abs(w[:, 1]).max() * 1e6),
            "end_fuse_ua": float(abs(w[-1, 1]) * 1e6), "peak_from_vqps_ua": float(np.abs(w[:, 2]).max() * 1e6)}


def run_grounded():
    jobs = [(n, p, s) for n in CONDITIONS for p in (0, 1) for s in (0, 1)]
    rows = B.each(grounded, jobs)
    g = geometry()
    worst = max(r["peak_fuse_ua"] for r in rows)
    idle = max(r["peak_fuse_ua"] for r in rows if not r["select"])
    out = {"rows": rows, "largest_fuse_current_ua": worst, "largest_without_a_read_ua": idle,
           "of_blow_current": worst * 1e-6 / g["blow_current_a"]}
    reads = {r["condition"]: r["peak_fuse_ua"] for r in rows if r["select"] and not r["prog"]}
    # PROG makes no difference: a read's current is the same with it, and nothing flows without a read
    same = all(abs(r["peak_fuse_ua"] - reads[r["condition"]]) < 0.02 * reads[r["condition"]] for r in rows if r["select"])
    out["ok"] = bool(idle < 1.0 and same)
    print(f"VQPS grounded: fuse current at most {worst:.1f} uA (a read's), {idle:.3f} uA without a read", "OK" if out["ok"] else "FAILED")
    return update("grounded", out)


def update(key, value):
    path = B.OUT / "efuse.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    data[key] = value
    data.update(bits=a()["bits"], program_fins=PROGRAM_FINS, cascode_fins=CASCODE_FINS, conditions=list(CONDITIONS))
    data["ok"] = bool(all(data.get(k, {}).get("ok") for k in ("program", "sense", "shift", "grounded")))
    B.save("efuse", data)
    return value["ok"]


RUNS = {"program": run_program, "shift": run_shift, "grounded": run_grounded, "sense": run_sense}

if __name__ == "__main__":
    names = sys.argv[1:] or list(RUNS)
    sys.exit(0 if all([RUNS[n]() for n in names]) else 1)
