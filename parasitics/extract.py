"""Stage 2: parasitics of one node, written to parasitics/<node>.json.

- Gate to source/drain contact capacitance: 2D cut along the channel through one
  contacted gate pitch (gate in the middle, half a contact each side, spacer between),
  times the sheet width. The devices are underlapped, so there is no gate over
  doped source/drain; the overlap capacitance is zero by construction and this
  fringe is the whole outer coupling.
- Series resistance per device side: contact resistivity over the contact
  footprint, plus the epi from the contact down to the middle of the sheet stack.
- M1 wire capacitance per um: a line between two neighbours, with the metal layers
  above and below taken as planes.

Usage: python3 -m parasitics.extract [node]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
import numpy as np  # noqa: E402

from parasitics.field2d import capacitance  # noqa: E402

HERE = Path(__file__).resolve().parent
H = 0.25          # nm grid


def box(nx, nz, x0, x1, z0, z1):
    x = (np.arange(nx) + 0.5) * H
    z = (np.arange(nz) + 0.5) * H
    return ((x >= x0) & (x < x1))[:, None] & ((z >= z0) & (z < z1))[None, :]


def gate_contact(nd):
    pa = nd["parasitics"]
    pitch, lg, sp = nd["gate_pitch"], nd["gate_length"], nd["underlap"]
    stack = nd["sheets"] * (nd["sheet_thickness"] + pa["sheet_gap"][nd["name"]])
    top = stack + max(pa["gate_above_stack"], pa["contact_above_stack"]) + 20
    nx, nz = int(round(pitch / H)), int(round(top / H))
    eps = np.full((nx, nz), pa["spacer_eps"])
    eps[:, int((stack + max(pa["gate_above_stack"], pa["contact_above_stack"])) / H):] = pa["ild_eps"]
    mid = pitch / 2
    gate = box(nx, nz, mid - lg / 2, mid + lg / 2, 0, stack + pa["gate_above_stack"])
    src = box(nx, nz, 0, mid - lg / 2 - sp, 0, stack + pa["contact_above_stack"])
    drn = box(nx, nz, mid + lg / 2 + sp, pitch, 0, stack + pa["contact_above_stack"])
    c = capacitance(eps, [gate, src, drn])          # F/m
    width = nd["sheet_width"] * 1e-9
    return {
        "c_gate_source": float(-c[1, 0] * width), "c_gate_drain": float(-c[2, 0] * width),
        "c_source_drain": float(-c[2, 1] * width), "c_gate_overlap": 0.0,
        "contact_length_nm": pitch - lg - 2 * sp, "stack_height_nm": stack,
        "c_gate_contact_per_um": float(-c[1, 0] * 1e-6),
    }


def series_resistance(nd, geo):
    pa = nd["parasitics"]
    area = geo["contact_length_nm"] * nd["sheet_width"]                    # nm2
    r_contact = nd["contact_resistivity"] * 1e14 / area                    # ohm cm2 -> ohm nm2
    out = {}
    for kind in ("nmos", "pmos"):
        r_epi = pa["epi_resistivity"][kind] * 1e7 * (geo["stack_height_nm"] / 2) / area   # ohm cm -> ohm nm
        out[kind] = {"contact": r_contact, "epi": r_epi, "total": r_contact + r_epi}
    return out


def wire(nd):
    pa = nd["parasitics"]
    p = pa["metal_pitch"][nd["name"]]
    w = p / 2
    t = pa["metal_aspect"] * w
    lines = 4
    nx, nz = int(round(lines * p / H)), int(round(3 * t / H))
    eps = np.full((nx, nz), pa["ild_eps"])
    conductors = [box(nx, nz, i * p + (p - w) / 2, i * p + (p + w) / 2, t, 2 * t) for i in range(lines)]
    below = box(nx, nz, 0, lines * p, 0, H)
    above = box(nx, nz, 0, lines * p, 3 * t - H, 3 * t)
    c = capacitance(eps, conductors + [below | above], periodic_x=True)
    return {"pitch_nm": p, "width_nm": w, "thickness_nm": t, "c_per_um": float(c[0, 0] * 1e-6),
            "c_coupling_per_um": float(-c[1, 0] * 1e-6)}


def extract(node_name):
    nd = common.node(node_name)
    with common.timed("extraction", node_name, "field_solver_and_resistance") as note:
        geo = gate_contact(nd)
        res = series_resistance(nd, geo)
        m1 = wire(nd)
        height = nd["parasitics"]["cell_tracks"] * m1["pitch_nm"]
        out = {"node": node_name, "gate_contact": geo, "series_resistance_ohm": res, "m1": m1,
               "cell_height_nm": height}
        note["note"] = (f"Cgs fringe {geo['c_gate_source'] * 1e18:.1f} aF/device, "
                        f"Rs n {res['nmos']['total']:.0f} ohm p {res['pmos']['total']:.0f} ohm, "
                        f"M1 {m1['c_per_um'] * 1e15:.3f} fF/um")
    (HERE / f"{node_name}.json").write_text(json.dumps(out, indent=1))
    print(note["note"])
    return out


if __name__ == "__main__":
    extract(sys.argv[1] if len(sys.argv) > 1 else "7nm")
