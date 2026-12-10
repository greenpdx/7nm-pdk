"""The power-on reset macro: POR_N stays low until the supply has been high enough for
a set time, and falls again when the supply sags.

    python3 -m macros.por [trip] [ramp] [dip] [sequence]   -> macros/<node>/por.json

The level detector. This process has no resistor and no voltage reference, and two
transistors of one kind keep much the same ratio of currents at every supply, so they
give no level. The detector sets two currents that rise differently against each other:
the leakage of LEAK core NMOS that are off, which hardly depends on the supply, and a
thick-oxide PMOS wired as a diode from VDD, whose current rises tenfold for every
60 mV until it conducts fully near 0.3 V. Their node X stays low while the leakage is
the larger and rises towards VDD once the diode's current passes it; two inverters
square that up as OK. There is one crossing: below it the diode's current only falls
away, so nothing reads as good at a low supply. The price is that the level moves with
temperature and process, as both currents do, and that cold, with picoamps to move X,
the detector is slow.

The hold. OK starts a ring oscillator (RO_REF's ring) and frees a ripple counter;
POR_N rises 2^(HOLD_BITS - 1) periods later and the ring stops. OK falling clears the
counter at once, so a sag gives a whole new reset, and an OK that wavers near the level
only makes the hold start again.

Checks (macros/<node>/por.json): the level rising and falling, by a 20 ms ramp each way,
in every process corner at -40, 25 and 125 C, against the least supply a design may see;
a 1 us ramp; how long a sag to 0.2 V must last to be seen; and the detector through power-up
and a sag with the hold logic (a short counter) on its output: POR_N never high before its time.
"""
import json
import sys

from macros import bench as B
from macros import ring

LEAK = 64              # off NMOS, in units of the sheet width
FINS = 1               # the thick-oxide diode's fins
HOLD_BITS = 22         # POR_N is the counter's last bit: 2^(HOLD_BITS - 1) periods of the ring, 2 ms typical,
                       # so that a supply still rising when the level is passed (10 ms from 0) is near its value at release
TEMPS = (-40, 25, 125)
V_KEEPS = 0.30         # V: under this nothing in the chip is relied on to work
CHATTER = 0.005        # V
RELEASE_MARGIN = 0.05  # of the lowest supply (ss's): the level must be this far under it


def io_models(corner):
    return B.ROOT / "models" / (f"bsimcmg_{B.NODE}_io.lib" if corner == "tt" else f"bsimcmg_{B.NODE}_io_{corner}.lib")


def detector():
    """The detector's netlist: DETECT X OK VDD VSS."""
    from cells import netlist
    nd, par = B.common.node(B.NODE), json.loads((B.ROOT / "parasitics" / f"{B.NODE}.json").read_text())
    c = netlist.Gen("DETECT", ["X", "OK", "VDD", "VSS"], nd, par)
    # the off NMOS, without the contact resistances the cells' devices have: ohms against gigohms, and the
    # nodes between them stop ngspice when the logic beside the detector switches
    for k in range(-(-LEAK // 4)):
        c.lines.append(f"XL{k} X VSS VSS VSS nfet_{c.tag} nfin={nd['sheets'] * min(4.0, LEAK - 4 * k):g}")
    c.lines.append(f"XIO X X VDD VDD pfet_io_{c.tag} nfin={FINS}")
    c.inv("X", "okn")
    c.inv("okn", "OK")
    return c.text()


def por(net, out="por_n", bits=HOLD_BITS, p="p"):
    """The macro: the detector (an X line) and the hold, of library cells."""
    net.lines.append(f"XDET {p}x {p}ok {net.supply} 0 DETECT")
    net.add("AND2_X1", A=f"{p}ok", B=f"{p}qn{bits}", X=f"{p}run")
    net.add("NAND2_X1", A=f"{p}run", B=f"{p}fb", Y=f"{p}0")
    for i, cell in enumerate(ring.REF_RING):
        net.add(cell, A=f"{p}{i}", X=f"{p}fb" if i == len(ring.REF_RING) - 1 else f"{p}{i + 1}")
    q = ring.divider(net, f"{p}fb", f"{p}ok", bits, p)
    net.add("BUF_X2", A=q, X=out)
    return net


def head(cond):
    return B.head(cond, supply=False) + [f".include {io_models(cond['corner'])}", detector()]


def spans(v, good):
    out, start = [], None
    for a, g in zip(v, good):
        if g and start is None:
            start = float(a)
        if not g and start is not None:
            out.append((start, float(a)))
            start = None
    if start is not None:
        out.append((start, float(v[-1])))
    return out


def trip(job):
    """The level by a slow ramp up and down (20 ms each way to TOP), and the current at the supply."""
    import numpy as np
    corner, temp = job
    cond = B.condition(corner, temp=temp)
    top, half = 0.8, 20e-3
    w, _ = B.wave(head(cond) + [f"VDD vdd 0 PWL(0 0 {half} {top} {2 * half} 0)", "X1 x ok vdd 0 DETECT"],
                  [f"tran {half / 2000:.4g} {2 * half} uic"], ["v(vdd)", "v(ok)", "v(x)", "i(vdd)"])
    t, v, ok, x, i = w.T
    up, down = (t <= half) & (v >= 0.05), (t > half) & (v >= 0.05)
    good_up = spans(v[up], ok[up] > v[up] / 2)
    good_down = spans(v[down][::-1], (ok[down] > v[down] / 2)[::-1])
    j = int(np.argmin(np.abs(v - cond["vdd"]) + 10 * (t > half)))
    return {"corner": corner, "temp": temp, "rising_v": good_up[-1][0] if good_up else None,
            "falling_v": good_down[-1][0] if good_down else None, "good_spans_rising": good_up,
            # one crossing: good from the level to the top, and nothing good more than CHATTER under the
            # level (with a ramp this slow and no hysteresis OK may waver within a millivolt of it)
            "one_crossing": bool(good_up and good_down and abs(good_up[-1][1] - top) < 0.01
                                 and all(s[0] > good_up[-1][0] - CHATTER for s in good_up)
                                 and all(s[0] > good_down[-1][0] - CHATTER for s in good_down)),
            "supply_v": cond["vdd"], "current_na": float(-i[j] * 1e9), "x_v": float(x[j])}


def run_trip():
    jobs = [(c, t) for c in B.CORNERS for t in TEMPS]
    rows = B.each(trip, jobs)
    lowest = min(B.condition(c)["vdd"] for c in B.CORNERS)
    rising = [r["rising_v"] for r in rows]
    out = {"rows": rows, "rising_v": [min(rising), max(rising)], "falling_v": [min(r["falling_v"] for r in rows),
                                                                               max(r["falling_v"] for r in rows)],
           "lowest_supply_v": lowest, "keeps_v": V_KEEPS,
           "ok": bool(all(r["one_crossing"] for r in rows) and max(rising) <= lowest * (1 - RELEASE_MARGIN)
                      and min(r["falling_v"] for r in rows) >= V_KEEPS)}
    for r in rows:
        print(f"level {r['corner']} {r['temp']:4d} C: rising {r['rising_v']:.3f} V, falling {r['falling_v']:.3f} V, "
              f"{r['current_na']:.1f} nA at {r['supply_v']} V", "" if r["one_crossing"] else "MORE THAN ONE CROSSING")
    print(f"rising level {min(rising):.3f} to {max(rising):.3f} V; lowest supply {lowest} V", "OK" if out["ok"] else "FAILED")
    return update("level", out)


def ramp(job):
    """A 1 us ramp to the supply: when OK rises, counted from the ramp's start, and whether OK
    was ever high with the supply under V_KEEPS (and over 0.2 V, where a gate can act at all)."""
    import numpy as np
    name = job
    cond = B.condition(name)
    vdd, rise = cond["vdd"], 1e-6
    stop = 2e-3 if cond["temp"] < 0 else 2e-5
    w, _ = B.wave(head(cond) + [f"VDD vdd 0 PWL(0 0 {rise} {vdd})", "X1 x ok vdd 0 DETECT"],
                  [f"tran {rise / 500:.4g} {stop} uic"], ["v(vdd)", "v(ok)"])
    t, v, ok = w.T
    high = ok > v / 2
    early = bool(np.any(high & (v > 0.2) & (v < V_KEEPS)))
    k = np.nonzero(~high)[0]
    released = float(t[k[-1] + 1]) if len(k) and k[-1] + 1 < len(t) else None
    return {"condition": name, "temp": cond["temp"], "supply_v": vdd, "ok_after_us": None if released is None else released * 1e6,
            "ok_below_keeps": early}


def run_ramp():
    rows = B.each(ramp, list(B.CONDITIONS))
    ok = all(r["ok_after_us"] is not None and not r["ok_below_keeps"] for r in rows)
    for r in rows:
        print(f"1 us ramp, {r['condition']}: OK after {r['ok_after_us']:.2f} us", "" if not r["ok_below_keeps"] else "EARLY")
    return update("ramp_1us", {"rows": rows, "ok": bool(ok)})


DIPS = (1e-8, 1e-7, 1e-6, 1e-5, 1e-4, 1e-3, 1e-2)


def dip(job):
    """The supply, settled at its value, falls to 0.2 V for a time and returns: does OK fall?"""
    import numpy as np
    name, width = job
    cond = B.condition(name)
    vdd, edge = cond["vdd"], min(width / 10, 1e-7)
    a = max(4 * edge, 1e-9)
    b = a + edge + width
    stop = b + edge + width
    w, _ = B.wave(head(cond) + [f"VDD vdd 0 PWL(0 {vdd} {a} {vdd} {a + edge} 0.2 {b} 0.2 {b + edge} {vdd})",
                                "X1 x ok vdd 0 DETECT"],
                  [f"tran {width / 50:.4g} {stop}"], ["v(vdd)", "v(ok)"])
    t, v, ok = w.T
    before = bool(np.all((ok > v / 2)[t < a]))
    seen = bool(np.any((ok < v / 2)[t > a + edge]))
    return {"condition": name, "width_s": width, "ok_before": before, "seen": seen}


def run_dip():
    jobs = [(name, w) for name in B.CONDITIONS for w in DIPS]
    got = B.each(dip, jobs)
    rows, ok = [], True
    for name in B.CONDITIONS:
        mine = [g for g in got if g["condition"] == name]
        seen = [g["width_s"] for g in mine if g["seen"]]
        row = {"condition": name, "temp": B.condition(name)["temp"], "shortest_seen_s": min(seen) if seen else None,
               "settled_before": all(g["ok_before"] for g in mine)}
        ok &= bool(seen) and row["settled_before"]
        rows.append(row)
        print(f"sag to 0.2 V, {name}: seen from {row['shortest_seen_s']:.0e} s" if seen else f"sag, {name}: never seen")
    return update("sag", {"to_v": 0.2, "widths_s": list(DIPS), "rows": rows, "ok": bool(ok)})


QUIET = 20e-9          # s: in the logic's run, the most between two of OK's edges


def run_sequence():
    """Power-up, then a sag to 0.2 V for 30 us, then back, typical, in two runs.

    First the detector alone over the supply's waveform: when OK rises and falls. Then the ring
    and the counter (cut to 3 bits, a hold of 4 periods) at the supply's value, with OK's edges
    as a source, in the order the detector gave them but no more than QUIET apart: static logic
    does not know how long it waited, and a run of 40 us with a ring of 1 GHz in it stops ngspice.
    POR_N must rise 4 periods after each rise of OK, fall at once when OK falls, stay low until
    then, and the ring must stop after each release.

    Not shown: the logic while the supply is under the level. There OK is low and holds every
    flip-flop in reset; ngspice cannot run a ring of these cells on a supply rising from 0 (it
    stops near 0.27 V, on the nodes between a device and its contact resistance)."""
    import numpy as np
    cond = B.condition("tt")
    vdd, bits = cond["vdd"], 3
    a, b = 3e-6, 33e-6
    supply = f"VDD vdd 0 PWL(0 0 1e-6 {vdd} {a} {vdd} {a + 1e-7} 0.2 {b} 0.2 {b + 1e-7} {vdd})"
    d, _ = B.wave(head(cond) + [supply, "XDET px pok vdd 0 DETECT"], ["tran 2n 40u uic"], ["v(vdd)", "v(pok)"])
    good = (d[:, 2] > d[:, 1] / 2) & (d[:, 1] > 0.05)       # OK as the logic reads it: against half the supply of the moment
    events = [(float(d[i + 1, 0]), bool(good[i + 1])) for i in np.nonzero(good[1:] != good[:-1])[0]]
    points, at, last = ["0 0"], 0.0, 0.0
    for when, level in events:
        at, last = at + min(when - last, QUIET), when
        points += [f"{at:.9g} {0 if level else vdd}", f"{at + 1e-11:.9g} {vdd if level else 0}"]
    stop = at + QUIET
    net = por(B.Net(), bits=bits)
    logic = [l for l in net.lines if not l.startswith("XDET")]
    w, _ = B.wave(head(cond) + [f"VDD vdd 0 PWL(0 0 100p {vdd})", f"VOK pok 0 PWL({' '.join(points)})"] + logic,
                  [f"tran 1p {stop:.4g} uic"], ["v(por_n)", "v(pok)", "v(pfb)"])
    t, por_n, ok, fb = w.T
    high = por_n > vdd / 2
    rises, falls = t[1:][~high[:-1] & high[1:]], t[1:][high[:-1] & ~high[1:]]
    ok_rises, ok_falls = B.crossings(t, ok, vdd / 2), B.crossings(t, ok, vdd / 2, rising=False)
    ring_edges = B.crossings(t, fb, vdd / 2)
    gaps = np.diff(ring_edges)
    period = float(np.median(gaps[gaps < 5 * np.median(gaps)])) if len(ring_edges) > 2 else float("nan")
    hold = [float(r - o) / period for r, o in zip(rises, ok_rises)]
    sag = (t > ok_falls[0] + 2e-10) & (t < ok_rises[1]) if len(ok_falls) == 1 and len(ok_rises) == 2 else None
    out = {"counter_bits": bits, "ok_events_us": [[e[0] * 1e6, e[1]] for e in events], "period_ns": period * 1e9,
           "ring_edges": len(ring_edges), "hold_periods": hold,
           "fall_after_ok_ps": float(falls[0] - ok_falls[0]) * 1e12 if len(falls) and len(ok_falls) else None,
           "por_n_while_ok_low_v": float(por_n[sag].max()) if sag is not None else None,
           # the run starts with every node at 0 V and the supply on in 100 ps: POR_N's bump in that first
           # nanosecond is the start's, not the circuit's; it must stay under half the supply all the same
           "por_n_at_start_v": float(por_n[t < 1e-9].max()),
           "por_n_before_first_release_v": float(por_n[(t > 1e-9) & (t < rises[0] - 5e-11)].max()) if len(rises) else None}
    out["ok"] = bool([e[1] for e in events] == [True, False, True] and len(rises) == 2 and len(falls) == 1
                     and all(2 ** (bits - 1) - 0.6 < h < 2 ** (bits - 1) + 1.6 for h in hold)
                     and 0 <= out["fall_after_ok_ps"] < 100 and out["por_n_while_ok_low_v"] < 0.05
                     and out["por_n_before_first_release_v"] < 0.05 and out["por_n_at_start_v"] < vdd / 2 and len(ring_edges) <= 2 * (2 ** (bits - 1) + 2))
    print("sequence:", {k: ([round(x, 3) if isinstance(x, float) else x for x in v] if isinstance(v, list) else v) for k, v in out.items()},
          "OK" if out["ok"] else "FAILED")
    return update("sequence", out)


def update(key, value):
    path = B.OUT / "por.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    data[key] = value
    full = por(B.Net())
    ref = B.load("ro_ref")["conditions"]
    data.update(leak_units=LEAK, diode_fins=FINS, hold_bits=HOLD_BITS, cells=full.cells, devices=full.devices() + LEAK // 4 + 5,
                cell_area_um2=full.area(),
                hold_us={k: 2 ** (HOLD_BITS - 1) / v["ring_mhz"] for k, v in ref.items()})
    if data.get("level"):
        # a supply that takes 10 ms from 0 to its value: where it is when POR_N rises (the highest level, that corner's hold)
        data["supply_at_release_10ms_ramp"] = {
            c: min(1.0, (max(r["rising_v"] for r in data["level"]["rows"] if r["corner"] == c) / B.condition(c)["vdd"]
                         + data["hold_us"][c] * 1e-6 / 10e-3)) for c in B.CORNERS}
    data["ok"] = bool(all(data.get(k, {}).get("ok") for k in ("level", "ramp_1us", "sag", "sequence")))
    B.save("por", data)
    return value["ok"]


RUNS = {"trip": run_trip, "ramp": run_ramp, "dip": run_dip, "sequence": run_sequence}

if __name__ == "__main__":
    names = sys.argv[1:] or list(RUNS)
    sys.exit(0 if all([RUNS[n]() for n in names]) else 1)
