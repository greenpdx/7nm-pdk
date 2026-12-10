"""The 1.8 V I/O transistor: its model, and the checks of it.

    python3 -m models.io_device [node]   -> models/bsimcmg_<node>_io[_ss|_ff].lib, models/io_<node>.json

A long gate (150 nm) on a thick oxide (3 nm), a fin with the gate on three sides
(assumptions.yaml, io_device). Its model is BSIM-CMG with its own long-channel
parameters; two are set here, by bisection on ngspice runs: the gate work function, for
the off current, and the low-field mobility, for the on current. Both targets are per um
of gated width, 2 x height + width per fin. The corners move its threshold and mobility
as they move the core's; its supply is 1.8 V, 10 % less in ss and more in ff.

Devices: nfet_io_<n> and pfet_io_<n> (d g s b, nfin=...), each with its contact
resistance on source and drain.

Checks: on and off current, slope and threshold in each corner; the oxide's field at the
highest supply against the limit; an inverter's transfer curve and a five-stage ring
oscillator at 1.8 V.
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

from char import spice  # noqa: E402
from models.fit_bsimcmg import card  # noqa: E402
from models.fit_temperature import OFF  # noqa: E402

HERE = Path(__file__).resolve().parent
FINS = 4            # the checks' device
RING = 5


def io():
    return common.assumptions()["io_device"]


def width_um(a):
    return (2 * a["fin_height"] + a["fin_width"]) * 1e-3


def corner(node_name, name):
    a, c = io(), common.corner(node_name, name)
    scale = common.assumptions()["corners"][name]["vdd_scale"]
    return {**c, "vdd": round(a["vdd"] * (1 + (scale - 1) / 0.1 * a["vdd_tolerance"]), 4)}


def base(node_name, kind):
    a, dev = io(), common.node(node_name)["device"]
    return {"TYPE": 1 if kind == "nmos" else -1, "GEOMOD": 1, "RDSMOD": 0, "CGEOMOD": 0, "IGCMOD": 0, "IGBMOD": 0,
            "GIDLMOD": 0, "IIMOD": 0, "SHMOD": 0, "NQSMOD": 0, "TFIN": a["fin_width"] * 1e-9, "HFIN": a["fin_height"] * 1e-9,
            "FPITCH": a["fin_pitch"] * 1e-9, "EOT": a["eot"] * 1e-9, "TOXP": a["eot"] * 1e-9, "EPSROX": dev["eps_ox"],
            "EPSRSUB": dev["eps_si"], "NBODY": 1e21, "NSD": dev["source_drain_doping"] * 1e6, "RDSW": 0, "RSW": 0, "RDW": 0,
            "TNOM": 25, "NGATE": 0, "L": a["gate_length"] * 1e-9,
            # temperature: every coefficient of the model off (its defaults cut the current many
            # times over when hot, as they did the core device's), but the two a long silicon
            # channel has: mobility as a power of T, and the threshold falling with T
            **{k: 0.0 for k in OFF}, "UTE": a["mobility_exponent"], "KT1": a["threshold_per_kelvin"] * (25 + 273.15)}


def library(node_name, cards, corner_name="tt"):
    """The model file's text: the two models and their devices with contact resistance."""
    a, tag = io(), node_name.replace("nm", "")
    c = common.corner(node_name, corner_name)
    lines = [f"* The 1.8 V I/O transistor of sub10 {node_name}, {corner_name}: BSIM-CMG's long-channel physics set to typical",
             "* published targets, not a fit to data (models/io_device.py). Load bsimcmg.osdi first."]
    for kind, p in cards.items():
        q = dict(p)
        if corner_name != "tt":
            q.update(DVTSHIFT=c["dvth"], U0=p["U0"] * c["mobility"])
        lines.append(card(f"{kind}_io_{tag}", q))
    for kind, p in cards.items():
        f = "nfet" if kind == "nmos" else "pfet"
        lines += [f".subckt {f}_io_{tag} d g s b nfin=1 l={p['L']:.4g}",
                  f"N1 di g si b {kind}_io_{tag} L={{l}} NFIN={{nfin}}",
                  f"Rd d di {{{a['contact_resistance']} / nfin}}", f"Rs s si {{{a['contact_resistance']} / nfin}}", ".ends"]
    return "\n".join(lines) + "\n"


def path(node_name, corner_name="tt"):
    return HERE / (f"bsimcmg_{node_name}_io.lib" if corner_name == "tt" else f"bsimcmg_{node_name}_io_{corner_name}.lib")


def curve(node_name, kind, text, vdd, temp, vd=None, fins=FINS):
    """Drain current magnitude (A) against gate voltage 0..vdd in 10 mV steps, drain at vd."""
    import tempfile

    import numpy as np
    s = 1 if kind == "nmos" else -1
    f, tag = ("nfet" if kind == "nmos" else "pfet"), node_name.replace("nm", "")
    vd = vdd if vd is None else vd
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "io.lib").write_text(text)
        out = Path(tmp) / "iv.txt"
        m, log = spice.run("\n".join([f".option temp={temp}", f".include {tmp}/io.lib", f"VD d 0 {s * vd}", "VG g 0 0",
                                      f"X1 d g 0 0 {f}_io_{tag} nfin={fins}"]),
                           f"dc VG 0 {s * vdd} {s * 0.01}\nwrdata {out} i(vd)")
        if not out.exists():
            raise RuntimeError(log[-1500:])
        return np.abs(np.loadtxt(out)[:, 1])


def figures(i, vdd, w_um):
    """On and off current (A/um), the subthreshold slope (mV per decade) and the gate voltage
    at 100 nA x W / L, the usual constant-current threshold."""
    import numpy as np
    vg = np.arange(len(i)) * 0.01
    per = i / w_um
    lg = np.log10(np.maximum(per, 1e-30))
    slope = 1e3 * 0.01 / float(np.median(np.diff(lg)[5:20]))       # from 50 to 200 mV on the gate
    level = 100e-9 / (io()["gate_length"] * 1e-3)           # A/um of width
    vth = float(np.interp(math.log10(level), lg, vg))
    return {"ion_a_um": float(per[-1]), "ioff_a_um": float(per[0]), "slope_mv_dec": float(slope), "vth_v": vth}


def fit(node_name="7nm"):
    """PHIG for the off current and U0 for the on current, each by bisection, twice over."""
    a = io()
    w = FINS * width_um(a)
    cards = {}
    for kind in ("nmos", "pmos"):
        p = {**base(node_name, kind), "PHIG": 4.6, "U0": 0.03}

        def get(p):
            return figures(curve(node_name, kind, library(node_name, {kind: p}), a["vdd"], 25), a["vdd"], w)
        for _ in range(2):
            lo, hi = 4.0, 5.2                      # a higher work function: less NMOS current, more PMOS
            for _ in range(22):
                p["PHIG"] = (lo + hi) / 2
                more = get(p)["ioff_a_um"] > a["ioff_target"]
                lo, hi = (p["PHIG"], hi) if more == (kind == "nmos") else (lo, p["PHIG"])
            lo, hi = math.log10(1e-3), math.log10(0.3)
            for _ in range(22):
                p["U0"] = 10 ** ((lo + hi) / 2)
                lo, hi = (lo, math.log10(p["U0"])) if get(p)["ion_a_um"] > a["ion_target"][kind] else (math.log10(p["U0"]), hi)
        cards[kind] = p
    for name in common.corners():
        path(node_name, name).write_text(library(node_name, cards, name))
    return cards


def check(node_name="7nm"):
    import numpy as np
    a, tag = io(), node_name.replace("nm", "")
    cards = fit(node_name)
    w = FINS * width_um(a)
    out = {"gate_length_nm": a["gate_length"], "eot_nm": a["eot"], "width_per_fin_um": width_um(a),
           "cards": cards, "corners": {}, "ok": True}
    for name in common.corners():
        c = corner(node_name, name)
        text = path(node_name, name).read_text()
        row = {"vdd": c["vdd"], "temp": c["temp"]}
        for kind in ("nmos", "pmos"):
            row[kind] = figures(curve(node_name, kind, text, c["vdd"], c["temp"]), c["vdd"], w)
            # at the core's supply on the gate, the drain at 0.1 V: what a core signal can switch
            core = common.corner(node_name, name)["vdd"]
            i = curve(node_name, kind, text, c["vdd"], c["temp"], vd=0.1)
            row[kind]["ohm_um_at_core_gate"] = float(0.1 / (i[round(core / 0.01)] / w))
        # an inverter: where its output crosses its input, and the gain there
        lines = [f".option temp={c['temp']}", f".include {path(node_name, name)}", f"VDD vdd 0 {c['vdd']}", "VIN a 0 0",
                 f"XP y a vdd vdd pfet_io_{tag} nfin={FINS}", f"XN y a 0 0 nfet_io_{tag} nfin={FINS}"]
        wv, _ = wave(lines, [f"dc VIN 0 {c['vdd']} 0.005"], ["v(y)"])
        k = int(np.argmin(np.abs(wv[:, 1] - wv[:, 0])))
        row["inverter"] = {"threshold_v": float(wv[k, 0]), "gain": float(-np.gradient(wv[:, 1], wv[:, 0])[k]),
                           "high_v": float(wv[0, 1]), "low_v": float(wv[-1, 1])}
        # a ring of five inverters
        ring = [f".option temp={c['temp']}", f".include {path(node_name, name)}", f"VDD vdd 0 {c['vdd']}"]
        for s in range(RING):
            ring += [f"XP{s} r{(s + 1) % RING} r{s} vdd vdd pfet_io_{tag} nfin={FINS}",
                     f"XN{s} r{(s + 1) % RING} r{s} 0 0 nfet_io_{tag} nfin={FINS}"]
        half = c["vdd"] / 2
        m, log = spice.run("\n".join(ring + [f".ic v(r0)={c['vdd']}"]),
                           f"tran 1p 8n uic\nmeas tran t1 when v(r0)={half} rise=2\nmeas tran t2 when v(r0)={half} rise=3")
        if "t2" not in m:
            raise RuntimeError(f"ring, {name}:\n{log[-1500:]}")
        row["ring"] = {"stages": RING, "ghz": 1e-9 / (m["t2"] - m["t1"]), "stage_ps": (m["t2"] - m["t1"]) / (2 * RING) * 1e12}
        out["corners"][name] = row
        print(name, f"{c['vdd']} V {c['temp']} C:", "  ".join(
            f"{k} Ion {row[k]['ion_a_um'] * 1e6:.0f} uA/um Ioff {row[k]['ioff_a_um'] * 1e12:.2f} pA/um "
            f"SS {row[k]['slope_mv_dec']:.1f} Vth {row[k]['vth_v']:.3f}" for k in ("nmos", "pmos")),
            f"| inverter threshold {row['inverter']['threshold_v']:.3f} V gain {row['inverter']['gain']:.0f} "
            f"| ring {row['ring']['ghz']:.2f} GHz", flush=True)
    top = max(corner(node_name, n)["vdd"] for n in common.corners())
    out["oxide_field_mv_cm"] = top / (a["eot"] * 1e-7) * 1e-6
    out["oxide_field_limit_mv_cm"] = a["oxide_field_limit"]
    tt = out["corners"]["tt"]
    out["ok"] = bool(out["oxide_field_mv_cm"] < a["oxide_field_limit"]
                     and all(abs(tt[k]["ion_a_um"] / a["ion_target"][k] - 1) < 0.02 for k in ("nmos", "pmos"))
                     and all(abs(tt[k]["ioff_a_um"] / a["ioff_target"] - 1) < 0.05 for k in ("nmos", "pmos"))
                     and all(55 < tt[k]["slope_mv_dec"] < 75 for k in ("nmos", "pmos"))
                     and all(r["inverter"]["gain"] > 5 for r in out["corners"].values()))
    print(f"oxide field at {top} V: {out['oxide_field_mv_cm']:.2f} MV/cm (limit {a['oxide_field_limit']})",
          "IO DEVICE OK" if out["ok"] else "IO DEVICE FAILED")
    (HERE / f"io_{node_name}.json").write_text(json.dumps(out, indent=1) + "\n")
    return out["ok"]


def wave(lines, control, signals):
    from macros import bench
    return bench.wave(lines, control, signals)


if __name__ == "__main__":
    sys.exit(0 if check(*sys.argv[1:2]) else 1)
