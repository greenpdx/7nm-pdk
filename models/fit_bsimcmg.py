"""Stage 3: fit BSIM-CMG (double gate, one fin per sheet) to the NEGF I-V of one node.

The intrinsic device only: source/drain resistance and the outer fringe and overlap
capacitances come from Stage 2 and go in the cell netlists, so they are zero here.
The fit runs ngspice with the OSDI build over the NEGF bias grid and minimizes
log-current error (subthreshold) plus relative error (above threshold).
If Ion, Ioff or SS is off by more than 10 %, the node gets a table model instead.

Usage: python3 -m models.fit_bsimcmg [node] [temperature]
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
import numpy as np  # noqa: E402
from scipy.optimize import least_squares  # noqa: E402

from models.metrics import metrics  # noqa: E402

HERE = Path(__file__).resolve().parent
OSDI = HERE / "osdi" / "bsimcmg.osdi"
LIMIT = 0.10

# name: (start, low, high, log scale)
FREE = {
    "PHIG":   (4.40, 3.8, 5.4, False),
    "CDSC":   (7e-3, 1e-5, 1.0, True),
    "CDSCD":  (7e-3, 1e-6, 1.0, True),
    "ETA0":   (0.1, 1e-4, 5.0, True),
    "DVT0":   (0.1, 1e-4, 10.0, True),
    "DVT1":   (0.6, 0.05, 5.0, True),
    "DVT1SS": (0.6, 0.05, 5.0, True),
    "DSUB":   (1.06, 0.05, 5.0, True),
    "CIT":    (1e-5, 1e-8, 0.1, True),
    "U0":     (0.03, 1e-3, 1.0, True),
    "UA":     (0.3, 1e-4, 5.0, True),
    "VSAT":   (8.5e4, 1e4, 1e6, True),
    "KSATIV": (1.0, 0.1, 5.0, True),
    "MEXP":   (4.0, 1.0, 12.0, True),
    "PTWG":   (1e-3, 1e-6, 50.0, True),
    "PCLM":   (0.013, 1e-4, 1.0, True),
}
SECOND = {"DVT1SS", "DSUB", "CIT"}     # freed only in the second pass


def fixed(nd, kind):
    dev = nd["device"]
    return {
        "TYPE": 1 if kind == "nmos" else -1, "GEOMOD": 0, "RDSMOD": 0, "CGEOMOD": 0,
        "IGCMOD": 0, "IGBMOD": 0, "GIDLMOD": 0, "IIMOD": 0, "SHMOD": 0, "NQSMOD": 0,
        "L": nd["gate_length"] * 1e-9, "TFIN": nd["sheet_thickness"] * 1e-9,
        "HFIN": nd["sheet_width"] * 1e-9, "FPITCH": (nd["sheet_thickness"] + 20) * 1e-9,
        "EOT": nd["eot"] * 1e-9, "TOXP": nd["eot"] * 1e-9, "EPSROX": dev["eps_ox"],
        "EPSRSUB": dev["eps_si"], "NBODY": 1e21, "NSD": dev["source_drain_doping"] * 1e6,
        "RDSW": 0, "RSW": 0, "RDW": 0, "RSHS": 0, "RSHD": 0,
        "CFS": 0, "CFD": 0, "CGSO": 0, "CGDO": 0, "CGSL": 0, "CGDL": 0,
        "TNOM": 25, "NGATE": 0,
    }


def card(name, params):
    body = " ".join(f"{k}={v:.6g}" if isinstance(v, float) else f"{k}={v}" for k, v in params.items()
                    if k not in ("L", "NFIN"))
    return f".model {name} bsimcmg_va {body}"     # the Verilog-A module's name


def simulate(params, nd, kind, vgs, vds, temp):
    """Id[vds, vgs] (magnitudes) from ngspice."""
    s = 1 if kind == "nmos" else -1
    step_g, step_d = vgs[1] - vgs[0], vds[1] - vds[0]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "id.txt"
        net = f"""* fit
.option temp={temp}
{card('dev', params)}
vd d 0 0
vg g 0 0
N1 d g 0 0 dev L={params['L']:.6g} NFIN={nd['sheets']}
.control
pre_osdi {OSDI}
dc vg 0 {s * vgs[-1]:.6g} {s * step_g:.6g} vd 0 {s * vds[-1]:.6g} {s * step_d:.6g}
wrdata {out} i(vd)
quit
.endc
.end
"""
        cir = Path(tmp) / "fit.cir"
        cir.write_text(net)
        subprocess.run(["ngspice", "-b", str(cir)], capture_output=True, text=True, timeout=120)
        if not out.exists():
            return None
        vals = [float(l.split()[1]) for l in out.read_text().splitlines() if l.strip()]
    vals = np.abs(np.array(vals))
    if vals.size != vgs.size * vds.size:
        return None
    return vals.reshape(len(vds), len(vgs))


def to_params(x, base):
    p = dict(base)
    for (k, (start, lo, hi, log)), v in zip(FREE.items(), x):
        p[k] = float(10 ** v) if log else float(v)
    return p


def fit(node_name="7nm", temp=25):
    nd = common.node(node_name)
    results = {}
    for kind in ("nmos", "pmos"):
        data = np.load(common.ROOT / "physics" / "cache" / f"{node_name}_{kind}_{temp}C.npz")
        vgs, vds, target = data["vgs"], data["vds"], data["id"]
        w = float(data["w_eff_um"])
        base = fixed(nd, kind)
        x0 = np.array([np.log10(s) if log else s for s, lo, hi, log in FREE.values()])
        lo = np.array([np.log10(l) if log else l for s, l, h, log in FREE.values()])
        hi = np.array([np.log10(h) if log else h for s, l, h, log in FREE.values()])
        on = vds > 0                                   # Vds = 0 carries no current
        t = target[on]
        floor = 1e-3 * t.max()
        evals = [0]
        goal = metrics(vgs, vds, target, w, nd["vdd"])
        # the spec judges the fit on Ion, Ioff and SS, so they get their own weighted terms
        weight = {"ion": 10.0, "ioff": 10.0, "ss": 10.0}

        def residual(x, keys=True):
            evals[0] += 1
            full = simulate(to_params(x, base), nd, kind, vgs, vds, temp)
            if full is None:
                return np.full(2 * t.size + (len(weight) if keys else 0), 10.0)
            m = full[on]
            r_log = np.log10(np.maximum(m, 1e-30)) - np.log10(t)
            r_lin = (m - t) / np.maximum(t, floor)
            parts = [r_log.ravel(), 2 * r_lin.ravel()]
            if keys:
                got = metrics(vgs, vds, full, w, nd["vdd"])
                parts.append([weight[k] * np.log(max(got[k], 1e-30) / goal[k]) for k in weight])
            return np.concatenate(parts)

        def solve(x_start, free, keys):
            """least_squares over the parameters in `free`, the rest held at x_start."""
            sel = np.array([k in free for k in FREE])

            def r(y):
                x = x_start.copy()
                x[sel] = y
                return residual(x, keys)
            res = least_squares(r, x_start[sel], bounds=(lo[sel], hi[sel]), x_scale="jac",
                                max_nfev=400, diff_step=1e-3)
            x = x_start.copy()
            x[sel] = res.x
            return x

        with common.timed("fitting", node_name, f"bsimcmg_{kind}_{temp}C") as note:
            # a coarse PHIG scan first: the threshold is most of the misfit
            x0[0] = min(np.arange(4.0, 5.2, 0.05),
                        key=lambda ph: np.sum(residual(np.r_[ph, x0[1:]], False) ** 2))
            # pass 1: the core parameters against the whole grid; pass 2: everything,
            # with Ion, Ioff and SS weighted, from there
            x1 = solve(x0, set(FREE) - SECOND, keys=False)
            x2 = solve(x1, set(FREE), keys=True)
            params = to_params(x2, base)
            model = simulate(params, nd, kind, vgs, vds, temp)
            m_neg = metrics(vgs, vds, target, w, nd["vdd"])
            m_mod = metrics(vgs, vds, model, w, nd["vdd"])
            err = {k: (m_mod[k] - m_neg[k]) / abs(m_neg[k]) for k in ("ion", "ioff", "ss")}
            err["dibl_mv_v"] = m_mod["dibl"] - m_neg["dibl"]
            rms_log = float(np.sqrt(np.mean((np.log10(np.maximum(model[on], 1e-30)) - np.log10(target[on])) ** 2)))
            ok = all(abs(err[k]) <= LIMIT for k in ("ion", "ioff", "ss"))
            note["note"] = f"{evals[0]} ngspice runs; ok={ok}; ion {err['ion']:+.1%} ioff {err['ioff']:+.1%} ss {err['ss']:+.1%}"
        results[kind] = {
            "params": {k: params[k] for k in FREE}, "fixed": base, "negf": m_neg, "model": m_mod,
            "error": err, "rms_log10": rms_log, "within_10_percent": ok, "ngspice_runs": evals[0],
        }
        print(kind, json.dumps({"error": err, "ok": ok, "rms_log10": rms_log}), flush=True)
        write_card(node_name, kind, params)
        np.savez_compressed(HERE / f"fit_{node_name}_{kind}_{temp}C.npz", vgs=vgs, vds=vds, negf=target, model=model)
    (HERE / f"fit_{node_name}_{temp}C.json").write_text(json.dumps(results, indent=1, default=float))
    return results


def write_card(node_name, kind, params):
    """The typical model, and each corner's: the same card with the threshold shifted
    (DVTSHIFT, added to both devices' threshold magnitude) and the mobility scaled.
    Every file has the same model and device names, so a netlist takes a corner by
    the file it includes: bsimcmg_<node>.lib is tt, bsimcmg_<node>_ss.lib is ss."""
    out = HERE / f"bsimcmg_{node_name}.lib"
    cards = json.loads(out.with_suffix(".json").read_text()) if out.with_suffix(".json").exists() else {}
    cards[kind] = dict(params)              # L stays here for the wrapper; card() leaves it off the model
    out.with_suffix(".json").write_text(json.dumps(cards, indent=1))
    tag = node_name.replace("nm", "")
    for name in common.corners():
        c = common.corner(node_name, name)
        lines = [f"* BSIM-CMG 111 fit to ballistic NEGF, {node_name}, {name}. Exploration only, not a real process.",
                 "* Intrinsic devices: add source/drain resistance and fringe capacitance from the cell netlists."]
        if name != "tt":
            lines.append(f"* {name}: thresholds {c['dvth'] * 1e3:+.0f} mV, mobility x {c['mobility']:g}; "
                         f"for {c['vdd']:g} V and {c['temp']} C (assumptions.yaml).")
        for k, p in cards.items():
            q = dict(p)
            if name != "tt":
                q.update(DVTSHIFT=c["dvth"], U0=p["U0"] * c["mobility"])
            lines.append(card(f"{k}_{tag}", q))
        # Cells use these wrappers (X instances), which tools that don't know the OSDI
        # 'N' element (lctime's netlist reader) can still read.
        for k in cards:
            f = "nfet" if k == "nmos" else "pfet"
            lines += [f".subckt {f}_{tag} d g s b nfin=1 l={cards[k]['L']:.4g}",
                      f"N1 d g s b {k}_{tag} L={{l}} NFIN={{nfin}}", ".ends"]
        path = out if name == "tt" else out.with_name(f"bsimcmg_{node_name}_{name}.lib")
        path.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    fit(*(sys.argv[1:2] or ["7nm"]), *(int(a) for a in sys.argv[2:3]))
