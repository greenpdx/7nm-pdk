"""Timing and power of a banked memory (sram/banked.py) for its Liberty: the bank's own characterization
(sram/native.py char, build/sram/native/char_128x128_<corner>.json) and what banking adds to it, each part
simulated in ngspice on this node's transistors, in the corner SRAM_CORNER names (tt by default):

    python3 -m sram.char_banked measure [banks ...]   the banked layout's wires (any corner): build/sram/native/banked_wires_<banks>.json
    python3 -m sram.char_banked idle [JOBS=n]         an idle bank's energy a clock: build/sram/native/idle_bank_<corner>.json
    python3 -m sram.char_banked blocks [banks ...] [JOBS=n]   the bank control and the output mux: blocks_banked_<banks>_<corner>.json
    python3 -m sram.char_banked compose [banks ...]   all of it into build/sram/native/char_banked_<banks>_<corner>.json
    python3 -m sram.char_banked all [banks ...] [JOBS=n]       each step whose file is not there yet, then compose

(2 and 4 banks by default.) What banking adds, and how each is had:

- Wires. The banked layout is built, checked and extracted (sram/banked.py, check), its nets named by the
  comparison with its netlist, and the wires of the nets banking adds measured as sram/check.py measures
  any (Extracted.wires): each bank's data outputs to the muxes (B<b>_DOUT<p>_<g>, M6 over the banks), the
  select lines (S<p>_<b>), the bank enables (E<p>_<b>), the macro's outputs, and the inputs every bank shares.
  An input's capacitance is the banks' (the bank's characterization) and the wire the banks do not have
  alone (the shared net's, less the banks' own, measured on one bank by its pins' labels).
- The blocks (sram/bank.py: bankctl, outmux) as extracted from their own layouts, transistors and wires.
- Clock to output: the bank's clock to output at the load its data line puts on it (the line and the mux's
  input, as the charge a ramp at the line's bank end draws), then the line and the mux to the macro's pin
  at each load; the bank's ramp its own output transition at that load. The select line's path (the clock,
  the bank control's flip-flop, its decode and driver, the select line loaded by its 32 muxes, the mux) is
  simulated as well, and an output is ready at the later of the two. The data line of the bank farthest
  from the muxes is the one taken.
- The bank bits' and enable's setup and hold: the later of two paths. Through the bank enable (the pin's
  NAND and inverter, the enable line, the bank's enable): the bank's own setup and hold at the enable line's
  transition, the line's delay added (setup) or taken off (hold, its shortest). And the bank control's
  flip-flop, found by bisection: the latest change before the clock the flip-flop still takes, its select
  line out no more than 10 % later than with the input long settled (setup); the earliest after the clock
  that leaves the select line as it was, no crossing of half the supply (hold).
- Every input that reaches the banks: the bank's setup with the shared wire's delay (Elmore, from the pin to
  the farthest bank) added; its hold with the clock wire's added. The clock wire's delay is added to the
  output's as well.
- Power: the bank's energy of an access, the bank control's of a clock (both ports: the accessing one's with
  its select changing, the other's enable low), the output muxes' (half the data bits changing, the data lines
  charged once in two), and every other bank's of an idle clock. An idle bank's energy of a clock (the
  clock's inverters and the columns' CK and CKB, nothing enabled) comes from the extracted netlist of the
  bank at 16 and at 32 columns, all of it simulated, taken on in a line to 128 columns, its leakage taken off.
  Leakage: the banks' and the blocks' (the blocks' simulated, at rest).
"""
import json
import os
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sram import check_macro as CM  # noqa: E402  (sets this node's transistors up)
from sram import cell as C  # noqa: E402
from sram import check as K  # noqa: E402
from sram import bank as BK  # noqa: E402
from sram import macro as M  # noqa: E402

S, R, CORNER = CM.S, CM.R, CM.CORNER
SLOWER = CM.port22.SLOWER
VDD = R.CORNERS[CORNER]["vdd"]
GROUP = M.GROUP
FIX = lambda n: re.sub(r"[^A-Za-z0-9_]", "_", n)       # noqa: E731
JOBS = next((int(a[5:]) for a in sys.argv if a.startswith("JOBS=")), 4)
PUSHOUT = 1.10          # a flip-flop's output this much later than with its input long settled: still taken


def out(name):
    return C.OUT / name


# -- the wires ---------------------------------------------------------------------------------------------

def pin_paths(ex, m, net_obj, net):
    """A net that the banks share, from each of the macro's pins of it to each bank's pin of it, through its
    extracted wires (check.py, Extracted.network: every shape a resistor, every cut a via's), solved as a
    network, so that a branch or a second way is as it is drawn. For each of the macro's pins (the source):
      r_ohm[k]      the resistance from the source to the bank pin k
      r_cross[j][k] the voltage at bank pin j with a unit current into k, the source held at 0: the
                    resistance pins j and k share on their ways from the source
      wire_ps[k]    the wires' own Elmore time constant at k: each node's capacitance (half of each wire
                    piece's beside it) times its r_cross with k. The banks' own wires are left out (their
                    capacitance is in the bank's own input capacitance, which compose puts on its pins).
    compose: the delay at k = 0.69 (wire_ps[k] + sum over j of r_cross[j][k] x the bank's pin capacitance).
    None if the macro has no pin of the net or no bank has one."""
    rc = K.wire_rc()
    nodes, res, _, _ = ex.network(net_obj)
    n = len(nodes)
    lay = np.array([nd[0] for nd in nodes])
    xy = np.array([(nd[1], nd[2]) for nd in nodes])           # um
    bx_l, by_b, bx_r, by_t = (v / 1000 for v in m.b_out)
    inside = np.zeros(n, bool)
    for b in range(m.banks):
        x0 = m.X[b] / 1000
        inside |= (xy[:, 0] > x0 + bx_l) & (xy[:, 0] < x0 + bx_r) & (xy[:, 1] > by_b) & (xy[:, 1] < by_t)
    cap = np.zeros(n)                                            # fF
    for a, b, ohm in res:
        if lay[a] != lay[b] or lay[a] not in rc:
            continue                                             # a via
        d = abs(xy[b, 0] - xy[a, 0]) + abs(xy[b, 1] - xy[a, 1])
        if d <= 0:
            continue
        k = rc[lay[a]]
        wide = max(1.0, (k["rsq"] * d / ohm) / (k["w"] * 1e-3))
        c = d * (k["c_couple"] + (k["c"] - k["c_couple"]) * wide) * 1e15
        for i in (a, b):
            cap[i] += 0.0 if inside[i] else c / 2

    def at(layer, rect):
        """The node of the layer nearest the middle of a rect (nm)."""
        cx, cy = (rect[0] + rect[2]) / 2000, (rect[1] + rect[3]) / 2000
        on = np.flatnonzero(lay == layer)
        assert on.size, (net, layer)
        i = on[np.argmin(np.hypot(xy[on, 0] - cx, xy[on, 1] - cy))]
        assert np.hypot(xy[i, 0] - cx, xy[i, 1] - cy) < 1.0, f"{net}: no node of its {layer} within 1 um of a pin at {cx:.3f}, {cy:.3f}"
        return int(i)

    sources = [at(layer, r) for layer, r in m.pins.get(net, [])]
    sinks, where = [], []
    for b in range(m.banks):
        for name, shapes in m.bk.pins.items():
            if m.bank_net(b, name) != net:
                continue
            for layer, (x0, y0, x1, y1) in shapes:
                sinks.append(at(layer, (x0 + m.X[b], y0, x1 + m.X[b], y1)))
                where.append(b)
    if not sources or not sinks:
        return None
    out = {"bank": where, "source_um": [[round(float(v), 3) for v in xy[s]] for s in sources],
           "sink_um": [[round(float(v), 3) for v in xy[k]] for k in sinks], "by_source": []}
    for s in sources:
        r, cross, wire = [], [], []
        for k in sinks:
            v = ex.solve(n, res, {k: 1.0}, [s])
            assert v[k] > 0, f"{net}: a bank's pin not on the source's wires"
            r.append(round(float(v[k]), 1))
            cross.append([round(float(v[j]), 1) for j in sinks])
            wire.append(round(float(cap @ v) * 1e-3, 4))          # fF x ohm = 1e-3 ps
        out["by_source"].append({"r_ohm": r, "r_cross": [list(c) for c in zip(*cross)], "wire_ps": wire})
    return out


def path_delay(w, net, pin_ff):
    """ps: the latest a bank's pin of the net sees its macro pin's change (pin_paths), each bank's pin
    loaded with pin_ff; the worst of the macro's pins of it."""
    p = w["paths"][net]
    nk = len(p["bank"])
    worst = 0.0
    for src in p["by_source"]:
        for k in range(nk):
            worst = max(worst, src["wire_ps"][k] + sum(src["r_cross"][j][k] for j in range(nk)) * pin_ff * 1e-3)
    return 0.69 * worst


def measure(banks):
    """The banked layout's wires that banking adds, and the bank's own of the shared nets. Cached."""
    path = out(f"banked_wires_{banks}.json")
    if path.exists():
        return json.loads(path.read_text())
    from sram import banked as BD
    t = time.time()
    m = BD.Banked(banks).build()
    bad, lines, ex = BD.check(m)
    print("\n".join(lines), flush=True)
    if bad:
        raise SystemExit("the banked memory is not clean: its wires are not worth measuring")
    data = m.bits // GROUP
    shared = ["CLK", "WE0", "EN0", "EN1"] + [f"WM0_{k}" for k in range(4)] + [f"DIN0_{g}" for g in range(data)]
    want = set(shared)
    for p in (0, 1):
        want |= {f"A{p}_{i}" for i in range(m.na + m.nb)} | {f"DOUT{p}_{g}" for g in range(data)}
        want |= {f"S{p}_{b}" for b in range(banks)} | {f"E{p}_{b}" for b in range(banks)}
        want |= {f"B{b}_DOUT{p}_{g}" for b in range(banks) for g in range(data)}
    named = {}
    xref = ex.lvs.xref()
    for cp in xref.each_circuit_pair():
        for np_ in xref.each_net_pair(cp):
            a, b = np_.first(), np_.second()
            if a is not None and b is not None and b.name:
                named[a.name] = b.name.upper()
    pick = {}
    for net in ex.top.each_net():
        ref = named.get(net.name, net.name.upper())
        if ref in want:
            pick[ref] = net
    measured = ex.wires(only=list(pick.values()))
    top = {ref: measured[net.name] for ref, net in pick.items() if net.name in measured}
    missing = sorted(want - set(top))
    if missing:
        raise SystemExit(f"nets not found in the extraction: {missing[:12]}")
    paths = {net: pin_paths(ex, m, pick[net], net) for net in sorted(shared + [f"A{p}_{i}" for p in (0, 1) for i in range(m.na)])}
    # One bank alone: its share of the nets it has pins on, by the pins' labels.
    bgds = out(f"{m.bk.name}.gds")
    if not bgds.exists():
        m.bk.gds()
    bx = K.Extracted(bgds, top=m.bk.name)
    own_want = {"CLK", "WE0", "EN0", "EN1"} | {f"WM0_{k}" for k in range(4)} | {f"DIN0_{g}" for g in range(data)}
    own_want |= {f"A{p}_{i}" for p in (0, 1) for i in range(m.na)} | {f"DOUT{p}_{g}" for p in (0, 1) for g in range(data)}
    own_nets = [n for n in bx.top.each_net() if n.name.upper() in own_want]
    own = {k.upper(): v for k, v in bx.wires(only=own_nets).items()}
    res = {"banks": banks, "name": m.name, "na": m.na, "nb": m.nb, "data_bits": data, "top": top, "own": own,
           "paths": {k: v for k, v in paths.items() if v}, "seconds": round(time.time() - t)}
    path.write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")
    print(f"{m.name}: {len(top)} nets measured, {len(own)} of the bank's own, {res['seconds']} s -> {path.relative_to(C.ROOT)}", flush=True)
    return res


# -- the simulations ---------------------------------------------------------------------------------------

def sim(lines, probes, t_end, step=0.5):
    """A deck of this node's transistors (the 22 nm devices, rewritten); {probe: values}, t in ps."""
    deck = [ln for ln in S.head(CORNER) if not ln.startswith("vdda")] + lines + [
        ".control", "option rshunt=1e12", f"tran {step}p {t_end:.0f}p", "wrdata @DIR@/m.txt " + " ".join(probes), ".endc", ".end"]
    d = CM.ngspice("\n".join(deck))
    return d[:, 0] * 1e12, {p: d[:, 2 * k + 1] for k, p in enumerate(probes)}


def ramp(edges, v0, slew):
    """A PWL source's points: v0 (0 or 1), then each (t50, level) a linear ramp of 20-80 % time `slew`."""
    full = slew / 0.6
    pts, last = [(0, VDD * v0)], v0
    for t50, v in edges:
        if v != last:
            pts += [(round(t50 - full / 2, 3), VDD * last), (round(t50 + full / 2, 3), VDD * v)]
            last = v
    return S.pwl(pts)


def cross(t, v, frac, rising, after):
    c = S.crossing(t, v, frac * VDD, rising, after)
    return None if c is None else float(c)


def transition(t, v, rising, after):
    a, b = cross(t, v, 0.2 if rising else 0.8, rising, after), cross(t, v, 0.8 if rising else 0.2, rising, after)
    return None if a is None or b is None else b - a


def charge(t, i, t0, t1):
    """fC a source delivered between t0 and t1 (ps)."""
    m = (t >= t0) & (t <= t1)
    return float(-np.trapezoid(i[m], t[m])) * 1e-12 * 1e15


def energy(t, i, t0, t1, v=None):
    """fJ a supply delivered between t0 and t1 (ps)."""
    return charge(t, i, t0, t1) * (VDD if v is None else v)


def mean_current(t, i, t0, t1):
    m = (t >= t0) & (t <= t1)
    return float(-np.mean(i[m]))


_blocks = {}


def block(kind, banks):
    """(subcircuit text, its pins, its wires) of sram/bank.py's block, extracted from its layout."""
    key = (kind, banks)
    if key not in _blocks:
        b = BK.bankctl(banks) if kind == "bankctl" else BK.outmux(banks)
        gds = b.gds()
        join = tuple(n for n in b.pins if len(b.runs.get(n, [])) > 1)
        ex = K.Extracted(gds, join=join)
        w = ex.wires()
        text, pins = ex.spice(f"x{kind}{banks}", w)
        _blocks[key] = (text, pins, {k.upper(): v for k, v in w.items()})
    return _blocks[key]


def inst(name, kind, banks, nets):
    text, pins, _ = block(kind, banks)
    return f"{name} " + " ".join(nets.get(p, f"{name}_{p}") for p in pins) + f" x{kind}{banks}"


def pi(name, a, b, wire, extra_far=0.0):
    """A wire as a pi: half its capacitance at each end, its resistance between."""
    c = wire["c_ff"]
    return [f"r{name} {a} {b} {max(wire['r_ohm'], 0.01):.4g}", f"c{name}a {a} VSS {c / 2:.5g}f", f"c{name}b {b} VSS {c / 2 + extra_far:.5g}f"]


# -- the output mux ----------------------------------------------------------------------------------------

def mux_data(banks, d_wire, y_wire, slew, load, rising):
    """The far bank's data line, a ramp at its bank end, through the mux to the macro's pin loaded by `load`
    fF: (delay ps from the ramp's half to the pin's, the pin's transition, the line's charge fC, the mux's
    energy fJ)."""
    sel = banks - 1
    nets = {f"D{k}": ("D" if k == sel else "VSS") for k in range(banks)}
    nets.update({f"S{k}": ("VDD" if k == sel else "VSS") for k in range(banks)}, Y="Y", VDD="VDDM", VSS="VSS")
    t0 = 100 * SLOWER
    v0 = 0 if rising else 1
    lines = [block("outmux", banks)[0], "vddm VDDM 0 " + f"{VDD}", f"vd DS 0 {ramp([(t0, 1 - v0)], v0, slew)}",
             inst("xm", "outmux", banks, nets)] + pi("d", "DS", "D", d_wire) + [f"cy Y VSS {y_wire['c_ff'] + load:.5g}f"]
    t_end = t0 + 300 * SLOWER
    t, v = sim(lines, ["v(DS)", "v(Y)", "i(vd)", "i(vddm)"], t_end)
    a = cross(t, v["v(DS)"], 0.5, rising, 0)
    y = cross(t, v["v(Y)"], 0.5, rising, 0)
    if a is None or y is None:
        raise RuntimeError(f"the mux's output did not follow its data ({'rise' if rising else 'fall'}, {slew} ps, {load} fF)")
    q = abs(charge(t, v["i(vd)"], 0, t_end))
    return y - a, transition(t, v["v(Y)"], rising, a), q, energy(t, v["i(vddm)"], 0, t_end)


def mux_select(banks, y_wire, s_slew, load, rising):
    """A change of bank: the new bank's select line rises as the old's falls, their data the opposite of
    each other: (delay from the select lines' half to the pin's, the pin's transition)."""
    new, old = banks - 1, 0
    nets = {f"D{k}": ("VDD" if (k == new) == rising else "VSS") for k in range(banks)}
    nets.update({f"S{k}": {new: "SN", old: "SO"}.get(k, "VSS") for k in range(banks)}, Y="Y", VDD="VDDM", VSS="VSS")
    t0 = 100 * SLOWER
    lines = [block("outmux", banks)[0], f"vddm VDDM 0 {VDD}", f"vsn SN 0 {ramp([(t0, 1)], 0, s_slew)}",
             f"vso SO 0 {ramp([(t0, 0)], 1, s_slew)}", inst("xm", "outmux", banks, nets), f"cy Y VSS {y_wire['c_ff'] + load:.5g}f"]
    t, v = sim(lines, ["v(SN)", "v(Y)"], t0 + 300 * SLOWER)
    y = cross(t, v["v(Y)"], 0.5, rising, t0 - s_slew)
    if y is None:
        raise RuntimeError("the mux's output did not follow its select lines")
    return y - t0, transition(t, v["v(Y)"], rising, t0 - s_slew)


# -- the bank control --------------------------------------------------------------------------------------

def bankctl_bench(banks, p, w, e_cap, slew, muxes=True):
    """The bank control in five clocks, every input a ramp of `slew`: (see the code) its select lines loaded
    by their wires and (muxes) their 32 muxes, its enables by their wires and a bank's enable pin (e_cap fF)."""
    data, nb = w["data_bits"], w["nb"]
    top = w["top"]
    P, SU = 400 * SLOWER, 150 * SLOWER
    last = banks - 1
    nets = {"CLK": "CLK", "EN": "EN", "VDD": "VDD", "VSS": "VSS"}
    nets.update({f"B{i}": f"B{i}" for i in range(nb)})
    nets.update({f"S{b}": f"SX{b}" for b in range(banks)}, **{f"E{b}": f"EX{b}" for b in range(banks)})
    lines = [block("bankctl", banks)[0], inst("xc", "bankctl", banks, nets)]
    for b in range(banks):
        lines += pi(f"s{b}", f"SX{b}", f"SY{b}", top[f"S{p}_{b}"]) + pi(f"e{b}", f"EX{b}", f"EY{b}", top[f"E{p}_{b}"], e_cap)
    if muxes:
        lines += [block("outmux", banks)[0], f"vddm VDDM 0 {VDD}"]
        for g in range(data):
            mn = {f"D{k}": "VSS" for k in range(banks)}
            mn.update({f"S{k}": f"SY{k}" for k in range(banks)}, Y=f"YM{g}", VDD="VDDM", VSS="VSS")
            lines.append(inst(f"xm{g}", "outmux", banks, mn))
    clk = [(k * P, 1) if h == 0 else (k * P + P / 2, 0) for k in range(1, 6) for h in (0, 1)]
    t_b, t_en0, t_en1 = 3 * P - SU, 4 * P - SU, 4 * P + 0.9 * P      # EN up again after the quiet (leakage) window
    lines += [f"vclk CLK 0 {ramp(clk, 0, slew)}", f"ven EN 0 {ramp([(t_en0, 0), (t_en1, 1)], 1, slew)}"]
    lines += [f"vb{i} B{i} 0 {ramp([(t_b, 1)], 0, slew)}" for i in range(nb)]
    probes = ["v(CLK)", "v(EN)", "v(B0)", f"v(SY0)", f"v(SY{last})", "v(EY0)", f"v(EY{last})", "i(vdd)", "i(vb0)", "i(ven)", "i(vclk)"]
    if muxes:
        probes.append("i(vddm)")
    t_end = 5 * P + P / 2
    t, v = sim(lines, probes, t_end)
    r = {}
    # B: every bank bit up, bank 0 to the last: the last's enable rises, bank 0's falls (EN high)
    r["b_to_e_rise"] = cross(t, v[f"v(EY{last})"], 0.5, True, t_b - slew) - t_b
    r["b_to_e_fall"] = cross(t, v["v(EY0)"], 0.5, False, t_b - slew) - t_b
    r["e_tr_rise"] = transition(t, v[f"v(EY{last})"], True, t_b - slew)
    r["e_tr_fall"] = transition(t, v["v(EY0)"], False, t_b - slew)
    # the clock after: the last bank's select line rises, bank 0's falls
    e3 = 3 * P
    r["clk_to_s_rise"] = cross(t, v[f"v(SY{last})"], 0.5, True, e3 - slew) - e3
    r["clk_to_s_fall"] = cross(t, v["v(SY0)"], 0.5, False, e3 - slew) - e3
    r["s_tr_rise"] = transition(t, v[f"v(SY{last})"], True, e3 - slew)
    r["s_tr_fall"] = transition(t, v["v(SY0)"], False, e3 - slew)
    # EN down: the last bank's enable falls; the clock with EN low must leave the select lines alone; EN up again
    r["en_to_e_fall"] = cross(t, v[f"v(EY{last})"], 0.5, False, t_en0 - slew) - t_en0
    r["en_to_e_rise"] = cross(t, v[f"v(EY{last})"], 0.5, True, t_en1 - slew) - t_en1
    r["e_tr_en_fall"] = transition(t, v[f"v(EY{last})"], False, t_en0 - slew)
    r["e_tr_en_rise"] = transition(t, v[f"v(EY{last})"], True, t_en1 - slew)
    at = lambda n, ps: float(np.interp(ps, t, v[n]))      # noqa: E731
    ok = {"bank 0 picked after the first clock": at("v(SY0)", 3 * P - 2 * SU) > 0.9 * VDD > at(f"v(SY{last})", 3 * P - 2 * SU) + 0.8 * VDD,
          "the last bank picked after the third": at(f"v(SY{last})", 4 * P - SU / 2) > 0.9 * VDD,
          "the select lines kept with EN low": max(v["v(SY0)"][(t > 4 * P) & (t < t_en1)]) < 0.1 * VDD
          and min(v[f"v(SY{last})"][(t > 4 * P) & (t < t_en1)]) > 0.9 * VDD}
    bad = [k for k, x in ok.items() if not x]
    if bad or any(x is None for x in r.values()):
        raise RuntimeError(f"the bank control does not work ({slew} ps): {bad or [k for k, x in r.items() if x is None]}")
    # charges of the pins (their capacitance), energies and leakage
    r["c_b_ff"] = charge(t, v["i(vb0)"], t_b - slew, t_b + 150 * SLOWER) / VDD
    r["c_en_ff"] = charge(t, v["i(ven)"], t_en1 - slew, t_en1 + 150 * SLOWER) / VDD
    r["c_clk_ff"] = charge(t, v["i(vclk)"], 2 * P - slew, 2 * P + 100 * SLOWER) / VDD
    q0, q1 = 4 * P + 0.7 * P, 4 * P + 0.85 * P
    r["leak_nw"] = mean_current(t, v["i(vdd)"], q0, q1) * VDD * 1e9
    lk = r["leak_nw"] * 1e-9 * 1e15 * 1e-12        # fJ a ps
    w0 = 20 * SLOWER
    r["e_same_fj"] = energy(t, v["i(vdd)"], 2 * P - SU - w0, 3 * P - SU - w0) - lk * P
    r["e_switch_fj"] = energy(t, v["i(vdd)"], 3 * P - SU - w0, 4 * P - SU - w0) - lk * P
    r["e_idle_fj"] = energy(t, v["i(vdd)"], 4 * P - SU - w0, t_en1 - w0) - lk * (t_en1 - 4 * P + SU)
    if muxes:
        r["mux_leak_nw"] = mean_current(t, v["i(vddm)"], q0, q1) * VDD * 1e9 / data
    return r


def ff_case(banks, p, w, e_cap, case, c_slew, d_slew, delta):
    """One run of the bank control's flip-flop: the case's pin changes at the second clock + delta ps.
    Returns the last bank's select line: (its level at the end, when it crossed half after the clock, or None,
    whether it crossed half at all after the clock)."""
    nb = w["nb"]
    top = w["top"]
    P = 400 * SLOWER
    last = banks - 1
    nets = {"CLK": "CLK", "EN": "EN", "VDD": "VDD", "VSS": "VSS"}
    nets.update({f"B{i}": f"B{i}" for i in range(nb)})
    nets.update({f"S{b}": f"SX{b}" for b in range(banks)}, **{f"E{b}": f"EX{b}" for b in range(banks)})
    lines = [block("bankctl", banks)[0], inst("xc", "bankctl", banks, nets)]
    for b in range(banks):
        lines += pi(f"s{b}", f"SX{b}", f"SY{b}", top[f"S{p}_{b}"]) + pi(f"e{b}", f"EX{b}", f"EY{b}", top[f"E{p}_{b}"], e_cap)
    e1, e2 = P, 2 * P
    tc = e2 + delta
    pin, rising = case
    # the first clock sets the flip-flops (EN high); then the case's pins
    if pin == "B":
        b_wave, en_wave = ([(tc, 1)], 0) if rising else ([(tc, 0)], 1), ([], 1)
    elif rising:            # EN rises with B already 1, the flip-flops at 0
        b_wave, en_wave = ([(e1 + P / 2, 1)], 0), ([(e1 + P / 4, 0), (tc, 1)], 1)
    else:                   # EN falls with B already 1, the flip-flops at 0: they must keep 0
        b_wave, en_wave = ([(e1 + P / 2, 1)], 0), ([(tc, 0)], 1)
    clk = [(e1, 1), (e1 + P / 2, 0), (e2, 1), (e2 + P / 2, 0)]
    lines += [f"vclk CLK 0 {ramp(clk, 0, c_slew)}", f"ven EN 0 {ramp(en_wave[0], en_wave[1], d_slew)}"]
    lines += [f"vb{i} B{i} 0 {ramp(b_wave[0], b_wave[1], d_slew)}" for i in range(nb)]
    t, v = sim(lines, [f"v(SY{last})"], e2 + P / 2 + 50 * SLOWER)
    s = v[f"v(SY{last})"]
    level = int(s[-1] > VDD / 2)
    start = int(float(np.interp(e2, t, s)) > VDD / 2)
    c = cross(t, s, 0.5, not start, e2)
    return level, (None if c is None else c - e2), c is not None


FF_CASES = [("B", True), ("B", False), ("EN", True), ("EN", False)]


def ff_constraints(banks, p, w, e_cap, case, c_slew, d_slew):
    """(setup, hold) ps of the bank control's flip-flop for the case at the clock's and the pin's slews."""
    lo, hi = -160 * SLOWER, 120 * SLOWER
    new = ff_case(banks, p, w, e_cap, case, c_slew, d_slew, lo)        # the pin long changed before the clock
    old = ff_case(banks, p, w, e_cap, case, c_slew, d_slew, hi)        # changed long after
    if new[0] == old[0]:
        raise RuntimeError(f"the case {case} does not tell the flip-flop's input apart")

    def takes(res, ref):
        level, at, crossed = res
        if level != ref[0]:
            return False
        if ref[1] is None:              # the select line was to stay: it must not cross half
            return not crossed
        return at is not None and at <= ref[1] * PUSHOUT

    def boundary(ref, ok_at):
        a, b = (lo, hi) if ok_at == lo else (hi, lo)        # a: where the reference holds, b: where it does not
        for _ in range(9):
            mid = (a + b) / 2
            if takes(ff_case(banks, p, w, e_cap, case, c_slew, d_slew, mid), ref):
                a = mid
            else:
                b = mid
        return a

    setup = -boundary(new, lo)
    hold = boundary(old, hi)
    return round(setup, 1), round(hold, 1)


def blocks(banks):
    """The bank control and the output mux, for both ports: a corner's numbers. Cached."""
    path = out(f"blocks_banked_{banks}_{CORNER}.json")
    if path.exists():
        return json.loads(path.read_text())
    t0 = time.time()
    w = measure(banks)
    bank = json.loads(out(f"char_128x128_{CORNER}.json").read_text())
    slews, loads = bank["slews_ps"], bank["loads_ff"]
    res = {"corner": CORNER, "vdd": VDD, "banks": banks, "slews_ps": slews, "loads_ff": loads, "port": {}}
    for kind, want in (("bankctl", {"CLK", "EN", "VDD", "VSS"} | {f"B{i}" for i in range(w["nb"])} | {f"S{b}" for b in range(banks)}
                        | {f"E{b}" for b in range(banks)}), ("outmux", {"Y", "VDD", "VSS"} | {f"D{b}" for b in range(banks)} | {f"S{b}" for b in range(banks)})):
        lost = want - set(block(kind, banks)[1])          # extracted here, once, before the threads
        if lost:
            raise SystemExit(f"{kind}: pins not found in its extraction: {sorted(lost)}")
    pool = ThreadPoolExecutor(JOBS)
    for p in (0, 1):
        e_cap = bank["cap_pf"][f"A{p}"] * 1000
        top, own = w["top"], w["own"]
        # the bank control: one run a slew
        bc = list(pool.map(lambda s: bankctl_bench(banks, p, w, e_cap, s), slews))
        # the output mux: the farthest bank's data line (the most capacitance), the mux's pin to the macro's
        far = max((top[f"B{b}_DOUT{p}_{g}"]["c_ff"], b, g) for b in range(banks) for g in range(w["data_bits"]))
        _, fb, fg = far
        d_wire = dict(top[f"B{fb}_DOUT{p}_{fg}"])
        d_wire["c_ff"] = max(0.0, d_wire["c_ff"] - own.get(f"DOUT{p}_{fg}", {"c_ff": 0})["c_ff"])
        y_wire = max((top[f"DOUT{p}_{g}"] for g in range(w["data_bits"])), key=lambda x: x["c_ff"])
        dout = bank[f"port{p}"]["dout"]
        mux = {}
        for edge, rising in (("rise", True), ("fall", False)):
            # the line's load on the bank first (its charge with a mid ramp), then the bank's transition at it
            q = mux_data(banks, d_wire, y_wire, slews[1], loads[0], rising)[2]
            l_int = q / VDD
            tr = interp(loads, dout[edge]["transition_ps"][1], l_int)
            data = list(pool.map(lambda ld: mux_data(banks, d_wire, y_wire, tr, ld, rising), loads))
            s_tr = max(b[f"s_tr_{edge}"] for b in bc)
            sel = list(pool.map(lambda ld: mux_select(banks, y_wire, s_tr, ld, rising), loads))
            mux[edge] = {"line_load_ff": round(l_int, 4), "bank_transition_ps": round(tr, 2),
                         "delay_ps": [round(d[0], 2) for d in data], "transition_ps": [round(d[1], 2) for d in data],
                         "energy_fj": round(data[0][3], 3), "line_charge_fc": round(data[0][2], 4),
                         "select_delay_ps": [round(d[0], 2) for d in sel], "select_transition_ps": [round(d[1], 2) for d in sel]}
        # the flip-flop's setup and hold: every case at every pair of slews
        jobs = [(case, cs, ds) for case in FF_CASES for ds in slews for cs in slews]
        got = list(pool.map(lambda j: ff_constraints(banks, p, w, e_cap, *j), jobs))
        ff = {}
        for (case, cs, ds), (su, ho) in zip(jobs, got):
            key = f"{case[0]}_{'rise' if case[1] else 'fall'}"
            ff.setdefault(key, {}).setdefault("setup_ps", {})[f"{ds},{cs}"] = su
            ff[key].setdefault("hold_ps", {})[f"{ds},{cs}"] = ho
        res["port"][str(p)] = {"bankctl": bc, "mux": mux, "ff": ff, "far_line": {"bank": fb, "bit": fg, **d_wire},
                               "out_wire": y_wire}
        print(f"{CORNER} port {p}: bank control, mux and flip-flop done ({time.time() - t0:.0f} s)", flush=True)
    res["seconds"] = round(time.time() - t0)
    path.write_text(json.dumps(res, indent=1) + "\n")
    return res


# -- an idle bank ------------------------------------------------------------------------------------------

def idle_run(rows, bits):
    """The bank at `bits` columns, extracted and simulated whole, four clocks with neither port enabled:
    (energy fJ of a clock, its leakage nW)."""
    m = M.Macro(rows, bits).build()
    bad, lines, ex = M.check(m)
    if bad:
        raise SystemExit("\n".join(lines) + "\nthe macro is not clean")
    text, pins = ex.spice("mac", ex.wires())
    db = ex.db
    q_of = {}
    for layer, x, y, name in C.array_seeds(rows, bits, pairs=True):
        if name.endswith((".Q", ".QB")):
            net = ex.lvs.probe_net(ex.layers[layer], db.Point(C.nm(x), C.nm(y)))
            q_of[name] = FIX(net.name)
    P = CM.PERIOD
    clk = [(0, 0)]
    for k in range(1, 5):
        e = k * P
        clk += [(e, 0), (e + 10, VDD), (e + P / 2, VDD), (e + P / 2 + 10, 0)]
    lines = [ln for ln in S.head(CORNER) if not ln.startswith("vdda")] + [text, "xm " + " ".join(pins) + " mac", f"vclk CLK 0 {S.pwl(clk)}"]
    lines += [f"v{p} {p} 0 0" for p in pins if re.fullmatch(r"A[01]_\d+|EN[01]|WE0|WM0_\d+|DIN0_\d+", p)]
    lines += [f"cl{p} {p} VSS 2f" for p in pins if p.startswith("DOUT")]
    lines += [".ic " + f"v(xm.{net})={0 if name.endswith('.Q') else VDD}" for name, net in q_of.items()]
    t_end = 5 * P
    lines += [".control", "option rshunt=1e12", "option klu", f"tran 1p {t_end:.0f}p uic", "wrdata @DIR@/m.txt v(CLK) i(vdd)", ".endc", ".end"]
    d = CM.ngspice("\n".join(lines))
    t, i = d[:, 0] * 1e12, d[:, 3]
    leak = float(np.mean([mean_current(t, i, k * P + 0.85 * P, k * P + 0.95 * P) for k in (2, 3)]))
    e = float(np.mean([energy(t, i, k * P - 50, (k + 1) * P - 50) for k in (2, 3)]))
    return e - leak * VDD * P * 1e-12 * 1e15, leak * VDD * 1e9, len(ex.devices())


def idle():
    """An idle bank's energy a clock, at 128 columns from 16 and 32. Cached."""
    path = out(f"idle_bank_{CORNER}.json")
    if path.exists():
        return json.loads(path.read_text())
    t0 = time.time()
    with ProcessPoolExecutor(2) as pool:          # klayout's extraction is not for threads
        (e16, l16, n16), (e32, l32, n32) = pool.map(idle_run, (128, 128), (16, 32))
    e128 = e16 + (e32 - e16) * (128 - 16) / 16
    res = {"corner": CORNER, "vdd": VDD, "period_ps": CM.PERIOD, "energy_fj": {"16": round(e16, 2), "32": round(e32, 2), "128": round(e128, 2)},
           "leakage_nw": {"16": round(l16, 1), "32": round(l32, 1)}, "transistors": {"16": n16, "32": n32},
           "seconds": round(time.time() - t0)}
    path.write_text(json.dumps(res, indent=1) + "\n")
    print(f"{CORNER}: an idle bank's clock {e128:.1f} fJ (16 columns {e16:.1f}, 32 {e32:.1f}), {res['seconds']} s", flush=True)
    return res


# -- composing -----------------------------------------------------------------------------------------------

def interp(xs, ys, x):
    """Linear in x, carried on past the ends."""
    xs, ys = list(xs), list(ys)
    if x <= xs[0]:
        k = 0
    elif x >= xs[-1]:
        k = len(xs) - 2
    else:
        k = max(j for j in range(len(xs) - 1) if xs[j] <= x)
    return ys[k] + (ys[k + 1] - ys[k]) * (x - xs[k]) / (xs[k + 1] - xs[k])


def elmore(wire, c_far_ff):
    """ps: a wire's delay, its resistance end to end driving half its own capacitance and c_far."""
    return 0.69 * wire["r_ohm"] * (wire["c_ff"] / 2 + c_far_ff) * 1e-3


def compose(banks):
    w = measure(banks)
    bank = json.loads(out(f"char_128x128_{CORNER}.json").read_text())
    bl = blocks(banks)
    idle_b = idle()
    slews, loads = bank["slews_ps"], bank["loads_ff"]
    top, own = w["top"], w["own"]
    n = len(slews)
    cap = bank["cap_pf"]
    if "paths" not in w:
        raise SystemExit(f"banked_wires_{banks}.json is from before the pin-to-bank paths: measure again")
    # the clock to the latest of the banks' clock pins (one each, in port 0's strip; the bank's CLK capacitance,
    # both ports' clock inside it, all on it)
    d_clk = path_delay(w, "CLK", cap["CLK"] * 1000)

    def shared_cap(net, bank_pf):
        return banks * bank_pf + max(0.0, top[net]["c_ff"] - banks * own.get(net, {"c_ff": 0})["c_ff"]) / 1000

    def shared_delay(net, bank_pf):
        return path_delay(w, net, bank_pf * 1000)

    def plus(tab, add_setup, add_hold):
        return {k: [[round(v + (add_setup if k.startswith("setup") else add_hold), 1) for v in row] for row in tab[k]] for k in tab}

    def worst(*tabs):
        return {k: [[max(t[k][i][j] for t in tabs) for j in range(n)] for i in range(n)] for k in tabs[0]}

    ch = {"corner": CORNER, "vdd": bank["vdd"], "slews_ps": slews, "loads_ff": loads, "banks": banks, "words": 512 * banks,
          "clk_min_high_ps": bank["clk_min_high_ps"], "clk_min_low_ps": bank["clk_min_low_ps"],
          "min_period_ps": bank["min_period_ps"]}
    parts = {"clock_wire_ps": round(d_clk, 2)}
    for p in (0, 1):
        bp, b = bank[f"port{p}"], bl["port"][str(p)]
        bc, mux, ff = b["bankctl"], b["mux"], b["ff"]
        # the lower address bits (and port 0's WE, WM, DIN): the bank's, the shared wire's delay added to the setup,
        # the clock wire's to the hold
        low = []
        for i in range(w["na"]):
            low.append(plus(bp["addr"], shared_delay(f"A{p}_{i}", cap[f"A{p}"]), d_clk))
        addr_low = worst(*low)
        # through the bank enable: at the enable line's transition, its delay from the pin
        def via_enable(kind):
            out_ = {}
            for edge in ("rise", "fall"):
                for c in ("setup", "hold"):
                    tab = []
                    for i in range(n):
                        bci = bc[i]
                        d_max = max(bci[f"{kind}_to_e_rise"], bci[f"{kind}_to_e_fall"])
                        d_min = min(bci[f"{kind}_to_e_rise"], bci[f"{kind}_to_e_fall"])
                        tr = bci["e_tr_rise" if kind == "b" else "e_tr_en_rise"], bci["e_tr_fall" if kind == "b" else "e_tr_en_fall"]
                        row = []
                        for j in range(n):
                            base = max(interp(slews, [bp["addr"][f"{c}_{e}_ps"][k][j] for k in range(n)], x)
                                       for e, x in zip(("rise", "fall"), tr))
                            row.append(round(base + d_max if c == "setup" else base - d_min + d_clk, 1))
                        tab.append(row)
                    out_[f"{c}_{edge}_ps"] = tab
            return out_

        def flop(kind):
            return {f"{c}_{edge}_ps": [[ff[f"{kind}_{edge}"][f"{c}_ps"][f"{slews[i]},{slews[j]}"] for j in range(n)] for i in range(n)]
                    for c in ("setup", "hold") for edge in ("rise", "fall")}

        addr_high = worst(via_enable("b"), flop("B"))
        en = worst(via_enable("en"), flop("EN"))
        q = {"addr": worst(addr_low, addr_high), "addr_low": addr_low, "addr_high": addr_high, "en": en}
        if p == 0:
            q["we"] = plus(bp["addr"], shared_delay("WE0", cap["A0"]), d_clk)
            q["wm"] = worst(*(plus(bp["addr"], shared_delay(f"WM0_{k}", cap["WM0"]), d_clk) for k in range(4)))
            q["din"] = worst(*(plus(bp["din"], shared_delay(f"DIN0_{g}", cap["DIN0"]), d_clk) for g in range(w["data_bits"])))
        # clock to output: the bank's at its data line's load, then the line and the mux; or the select path
        dout = {}
        for edge in ("rise", "fall"):
            mx = mux[edge]
            l_int = mx["line_load_ff"]
            delay, trans = [], []
            for i in range(n):
                bank_d = interp(loads, bp["dout"][edge]["delay_ps"][i], l_int)
                s_d = max(bc[i]["clk_to_s_rise"], bc[i]["clk_to_s_fall"])
                delay.append([round(d_clk + max(bank_d + mx["delay_ps"][j], s_d + mx["select_delay_ps"][j]), 1) for j in range(n)])
                trans.append([round(max(mx["transition_ps"][j], mx["select_transition_ps"][j]
                                        if s_d + mx["select_delay_ps"][j] > bank_d + mx["delay_ps"][j] else 0), 1) for j in range(n)])
            dout[edge] = {"delay_ps": delay, "transition_ps": trans}
        q["dout"] = dout
        ch[f"port{p}"] = q
        parts[f"port{p}"] = {"select_ps": [round(max(x["clk_to_s_rise"], x["clk_to_s_fall"]), 1) for x in bc],
                             "enable_ps": [round(max(x["b_to_e_rise"], x["b_to_e_fall"], x["en_to_e_rise"], x["en_to_e_fall"]), 1) for x in bc],
                             "line_load_ff": {e: mux[e]["line_load_ff"] for e in mux}, "mux_ps": {e: mux[e]["delay_ps"] for e in mux}}
    # capacitance, pF
    b0, b1 = bl["port"]["0"]["bankctl"][1], bl["port"]["1"]["bankctl"][1]
    ch["cap_pf"] = {"CLK": round(shared_cap("CLK", cap["CLK"]) + (b0["c_clk_ff"] + b1["c_clk_ff"]) / 1000, 6),
                    "A0": round(max(max(shared_cap(f"A0_{i}", cap["A0"]) for i in range(w["na"])),
                                    max(b0["c_b_ff"] / 1000 + top[f"A0_{w['na'] + i}"]["c_ff"] / 1000 for i in range(w["nb"]))), 6),
                    "A1": round(max(max(shared_cap(f"A1_{i}", cap["A1"]) for i in range(w["na"])),
                                    max(b1["c_b_ff"] / 1000 + top[f"A1_{w['na'] + i}"]["c_ff"] / 1000 for i in range(w["nb"]))), 6),
                    "EN0": round(b0["c_en_ff"] / 1000 + top["EN0"]["c_ff"] / 1000, 6),
                    "EN1": round(b1["c_en_ff"] / 1000 + top["EN1"]["c_ff"] / 1000, 6),
                    "WE0": round(shared_cap("WE0", cap["A0"]), 6),
                    "WM0": round(max(shared_cap(f"WM0_{k}", cap["WM0"]) for k in range(4)), 6),
                    "DIN0": round(max(shared_cap(f"DIN0_{g}", cap["DIN0"]) for g in range(w["data_bits"])), 6)}
    # energy, fJ
    e_idle = idle_b["energy_fj"]["128"]
    e_bc = {p: bl["port"][str(p)]["bankctl"][1] for p in (0, 1)}
    data = w["data_bits"]

    def mux_e(p):
        mx = bl["port"][str(p)]["mux"]
        rise = mx["rise"]["energy_fj"] + mx["rise"]["line_charge_fc"] * VDD - loads[0] * VDD * VDD
        fall = mx["fall"]["energy_fj"]
        return data * 0.5 * (rise + fall) / 2

    e = bank["energy_fj"]
    ch["energy_fj"] = {
        "write0": round(e["write0"] + (banks - 1) * e_idle + e_bc[0]["e_switch_fj"] + e_bc[1]["e_idle_fj"], 2),
        "read0": round(e["read0"] + (banks - 1) * e_idle + e_bc[0]["e_switch_fj"] + e_bc[1]["e_idle_fj"] + mux_e(0), 2),
        "read1": round(e["read1"] + (banks - 1) * e_idle + e_bc[1]["e_switch_fj"] + e_bc[0]["e_idle_fj"] + mux_e(1), 2),
        "write0_read1": round(e["write0"] + e["read1"] + (banks - 2) * e_idle + e_bc[0]["e_switch_fj"] + e_bc[1]["e_switch_fj"] + mux_e(1), 2),
        "read0_read1": round(e["read0"] + e["read1"] + (banks - 2) * e_idle + e_bc[0]["e_switch_fj"] + e_bc[1]["e_switch_fj"] + mux_e(0) + mux_e(1), 2),
        "idle": round(banks * e_idle + e_bc[0]["e_idle_fj"] + e_bc[1]["e_idle_fj"], 2)}
    parts["energy_fj"] = {"idle_bank": e_idle, "bankctl_switch": [round(e_bc[p]["e_switch_fj"], 2) for p in (0, 1)],
                          "bankctl_idle": [round(e_bc[p]["e_idle_fj"], 2) for p in (0, 1)], "muxes": [round(mux_e(p), 2) for p in (0, 1)]}
    # leakage, nW
    lk_bc = sum(bl["port"][str(p)]["bankctl"][1]["leak_nw"] for p in (0, 1))
    lk_mux = sum(bl["port"][str(p)]["bankctl"][1]["mux_leak_nw"] for p in (0, 1)) * data
    ch["leakage_nw"] = round(banks * bank["leakage_nw"] + lk_bc + lk_mux, 1)
    ch["leakage_parts_nw"] = {"banks": round(banks * bank["leakage_nw"], 1), "bank_control": round(lk_bc, 1), "output_muxes": round(lk_mux, 1)}
    ch["parts"] = parts
    path = out(f"char_banked_{banks}_{CORNER}.json")
    path.write_text(json.dumps(ch, indent=1) + "\n")
    print(f"{CORNER} {banks} banks: clock to DOUT0 {ch['port0']['dout']['rise']['delay_ps'][1][1]} / DOUT1 "
          f"{ch['port1']['dout']['rise']['delay_ps'][1][1]} ps (the bank's {bank['port0']['dout']['rise']['delay_ps'][1][1]} / "
          f"{bank['port1']['dout']['rise']['delay_ps'][1][1]}), read0 {ch['energy_fj']['read0']} fJ, idle {ch['energy_fj']['idle']} fJ, "
          f"leakage {ch['leakage_nw']} nW -> {path.relative_to(C.ROOT)}", flush=True)
    return ch


def main():
    args = [a for a in sys.argv[1:] if "=" not in a]
    what = args[0] if args else "all"
    banks = [int(a) for a in args[1:]] or [2, 4]
    t = time.time()
    if what == "measure":
        for b in banks:
            measure(b)
    elif what == "idle":
        idle()
    elif what == "blocks":
        for b in banks:
            blocks(b)
    elif what in ("compose", "all"):
        for b in banks:
            compose(b)
    else:
        raise SystemExit(__doc__)
    print(f"{what} in the {CORNER} corner: {time.time() - t:.0f} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
