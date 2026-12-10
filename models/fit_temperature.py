"""The model's temperature dependence, fitted to the NEGF device hotter and colder.

fit_bsimcmg.py fits the model at the baseline temperature (TNOM). Away from it,
BSIM-CMG's default temperature coefficients are a silicon FinFET's with
scattering: for this ballistic device they cut the on current five-fold at
100 C, where the NEGF current rises a little. Here every temperature
coefficient is set to zero and the few that the device needs are fitted to the
NEGF currents at the corners' temperatures, with the gate's work function as
tuned at the baseline (physics/run_iv.py --gate-from):

    KT1      threshold against temperature
    TSS      subthreshold swing against temperature, beyond kT/q
    UTE, UA1 mobility and its field dependence
    AT       saturation velocity

The baseline's currents do not change: at TNOM the coefficients have no effect.

Usage: python3 -m models.fit_temperature [node] [temperatures ...]   (default 7nm -40 100)
"""
import json
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

from models import fit_bsimcmg as F  # noqa: E402

HERE = Path(__file__).resolve().parent
# every temperature coefficient of the model, off unless fitted
OFF = ["UTE", "UTL", "AT", "KT1", "KT1L", "UA1", "UD1", "PTWGT", "TMEXP", "KSATIVT", "TSS", "PRT", "EMOBT", "ATCV",
       "TGIDL", "IIT", "UC1", "ETAMOBT", "TETA0", "TETA0R", "AT1", "AT2", "TMEXP2", "UCSTE"]
FREE = {"KT1": 0.1, "TSS": 1e-3, "UTE": 1.0, "UA1": 1e-2, "AT": 1e-3}      # name: the size of a step


def error(model, negf):
    """log10 of model over NEGF, every point with a drain voltage."""
    return (np.log10(model[1:] + 1e-15) - np.log10(negf[1:] + 1e-15)).ravel()


def fit(node_name="7nm", temps=(-40, 100)):
    nd = common.node(node_name)
    cards = json.loads((HERE / f"bsimcmg_{node_name}.json").read_text())
    results = {}
    for kind in ("nmos", "pmos"):
        data = {t: np.load(common.ROOT / "physics" / "cache" / f"{node_name}_{kind}_{t}C.npz") for t in temps}
        base = {**cards[kind], **{k: 0.0 for k in OFF}}

        def residual(x):
            p = {**base, **{k: float(v * s) for (k, s), v in zip(FREE.items(), x)}}
            out = []
            for t, d in data.items():
                m = F.simulate(p, nd, kind, d["vgs"], d["vds"], t)
                out.append(error(m, d["id"]) if m is not None else np.full(d["id"][1:].size, 3.0))
            return np.concatenate(out)

        with common.timed("fitting", node_name, f"temperature_{kind}") as note:
            start = residual(np.zeros(len(FREE)))
            sol = least_squares(residual, np.zeros(len(FREE)), diff_step=0.05, x_scale=1.0, max_nfev=200)
            params = {**base, **{k: float(v * s) for (k, s), v in zip(FREE.items(), sol.x)}}
            rows = {}
            for t, d in data.items():
                m = F.simulate(params, nd, kind, d["vgs"], d["vds"], t)
                rows[str(t)] = {"rms_log10": float(np.sqrt(np.mean(error(m, d["id"]) ** 2))),
                                "ion_ua": [float(m[-1, -1] * 1e6), float(d["id"][-1, -1] * 1e6)],
                                "ioff_na": [float(m[-1, 0] * 1e9), float(d["id"][-1, 0] * 1e9)]}
            note["note"] = (f"rms log10 error {np.sqrt(np.mean(start ** 2)):.3f} with no coefficients, "
                            f"{np.sqrt(np.mean(sol.fun ** 2)):.3f} fitted")
        results[kind] = {"coefficients": {k: params[k] for k in FREE}, "model_then_negf": rows,
                         "rms_log10_before": float(np.sqrt(np.mean(start ** 2))), "rms_log10": float(np.sqrt(np.mean(sol.fun ** 2)))}
        print(kind, json.dumps(results[kind], indent=1), flush=True)
        F.write_card(node_name, kind, params)
    (HERE / f"fit_{node_name}_temperature.json").write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    fit(*(sys.argv[1:2] or ["7nm"]), *([tuple(int(a) for a in sys.argv[2:])] if len(sys.argv) > 2 else []))
