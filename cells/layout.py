"""Stage 4: simple rectangle layouts. Area, height in tracks, pins, wire lengths, LEF.

Gates run vertically on the contacted gate pitch (CPP); a cell is a whole number of
CPPs wide with half a dummy gate at each edge (diffusion break). M1 runs
horizontally on its pitch, with no pin on the track next to a rail; the cell is `cell_tracks` M1 pitches tall with VDD on
top and VSS at the bottom. PMOS sheets sit in the upper half, NMOS in the lower.

Usage: python3 -m cells.layout [node]   -> cells/<node>/cells.lef, cells/<node>/layout.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

HERE = Path(__file__).resolve().parent

# name: width in CPP, pins (name, direction, M1 track from the bottom, first and last CPP column),
# internal nets with their M1 length as (CPPs across, fraction of the cell height up/down)
PLAN = {
    "INV_X1": {"cpp": 2, "pins": [("A", "INPUT", 2, 0, 1), ("Y", "OUTPUT", 3, 1, 2)], "nets": {}},
    # gates in order A B C D from the output end; one CPP per input plus the edge breaks
    "NAND4_X1": {"cpp": 5, "pins": [("A", "INPUT", 2, 0, 1), ("B", "INPUT", 3, 1, 2), ("C", "INPUT", 2, 2, 3),
                                    ("D", "INPUT", 3, 3, 4), ("Y", "OUTPUT", 4, 0, 4)], "nets": {}},
    # 24 devices: 7 inverters (1 CPP each) and 4 transmission gates (n and p gates differ: 2 CPP each),
    # plus 3 breaks. The clocks run along most of the cell.
    "DFF_X1": {"cpp": 18, "pins": [("CLK", "INPUT", 2, 0, 1), ("D", "INPUT", 3, 2, 3), ("Q", "OUTPUT", 3, 16, 17)],
               "nets": {"ckb": (14, 0.5), "cki": (12, 0.5), "m1": (4, 0.5), "m2": (5, 0.5), "m3": (2, 0.5),
                        "s1": (5, 0.5), "s2": (2, 0.5), "s3": (2, 0.5)}},
}


def columns(spec, devices):
    """A library cell's width in CPP: one gate column per NMOS/PMOS pair on the same
    gate net (and one per device left over), one more per transmission gate (its
    NMOS and PMOS gates differ and cross), and diffusion breaks: one at the edges and
    one more every five stages. This rule gives the spec cells' hand plans above
    (INV_X1 2, NAND4_X1 5; DFF_X1 18 with its 4 transmission gates drawn at 2 CPP)."""
    if spec.cpp:
        return spec.cpp
    nets = {g for _, g in devices.gates}
    pairs = sum(max(devices.gates.get(("nmos", g), 0), devices.gates.get(("pmos", g), 0)) for g in nets)
    return pairs + devices.tgates + 1 + max(0, devices.stages - 1) // 5


def generic(spec, devices, nd, par):
    """Layout of a library cell from its devices (cells/library.py)."""
    cpp, pitch = nd["gate_pitch"], par["m1"]["pitch_nm"]
    w_m1 = par["m1"]["width_nm"]
    n = columns(spec, devices)
    width, height = n * cpp, par["cell_height_nm"]
    tracks = nd["parasitics"]["cell_tracks"]
    rects = [("M1", 0, -w_m1 / 2, width, w_m1 / 2, "VSS"), ("M1", 0, height - w_m1 / 2, width, height + w_m1 / 2, "VDD")]
    for i in range(n + 1):
        x = i * cpp
        rects.append(("GATE", x - nd["gate_length"] / 2, 0, x + nd["gate_length"] / 2, height, "gate"))
    for kind, centre in (("nmos", 0.25), ("pmos", 0.75)):
        active = nd["sheet_width"] * devices.widest[kind]
        if active > height / 2 - pitch:
            raise ValueError(f"{spec.name}: {kind} sheets {active:.0f} nm wide don't fit half the cell")
        if active:
            rects.append(("ACTIVE", cpp / 2, height * centre - active / 2, width - cpp / 2,
                          height * centre + active / 2, kind))
    pins, wires = {}, {}
    # Inputs spread along the cell, one column each, on tracks 2 and 3; outputs along it
    # on 4 and 3 (a cell with two outputs keeps its inputs on 2). No pin on the track
    # next to a rail: M2 over neighbouring M1 tracks is closer than M2's spacing, so a
    # pin there could not be reached where the power grid's via stack lands on the rail.
    k = len(spec.inputs)
    free = tracks - 3 - len(spec.outputs)              # the tracks from 2 up to the outputs'
    if free < 1:
        raise ValueError(f"{spec.name}: {len(spec.outputs)} outputs leave its inputs no track")
    for i, pin in enumerate(spec.inputs):
        col = round(i * (n - 1) / (k - 1)) if k > 1 else 0
        y = (2 + i % min(2, free)) * pitch
        x0, x1 = col * cpp + cpp / 4, (col + 1) * cpp - cpp / 4
        pins[pin] = {"direction": "INPUT", "rect": [x0, y - w_m1 / 2, x1, y + w_m1 / 2]}
        wires[pin] = x1 - x0
    for i, pin in enumerate(spec.outputs):
        y = (tracks - 2 - i) * pitch
        x0, x1 = cpp / 4, width - cpp / 4
        pins[pin] = {"direction": "OUTPUT", "rect": [x0, y - w_m1 / 2, x1, y + w_m1 / 2]}
        wires[pin] = x1 - x0 + height * 0.5       # and the strap joining the PMOS and NMOS drains
    for pin, p in pins.items():
        rects.append(("M1", *p["rect"], pin))
    for net in devices.wired():
        wires[net] = 2 * cpp + 0.5 * height
    return {"name": spec.name, "width_nm": width, "height_nm": height, "cpp": n, "tracks": tracks,
            "area_um2": width * height * 1e-6, "pins": pins, "wires": wires, "rects": rects,
            "kind": spec.kind}


def cell(name, nd, par, sizing=None, spec=None, devices=None):
    if name not in PLAN:
        return generic(spec, devices, nd, par)
    plan = PLAN[name]
    cpp, pitch = nd["gate_pitch"], par["m1"]["pitch_nm"]
    w_m1 = par["m1"]["width_nm"]
    width = plan["cpp"] * cpp
    height = par["cell_height_nm"]
    rects = [
        ("M1", 0, -w_m1 / 2, width, w_m1 / 2, "VSS"),
        ("M1", 0, height - w_m1 / 2, width, height + w_m1 / 2, "VDD"),
    ]
    for i in range(plan["cpp"] + 1):                     # gate lines; the edge ones are half dummies
        x = i * cpp
        rects.append(("GATE", x - nd["gate_length"] / 2, 0, x + nd["gate_length"] / 2, height, "dummy"))
    active = nd["sheet_width"]
    wide = (sizing or {}).get("nand4_nmos_width", 1.0) if name == "NAND4_X1" else 1.0
    if active * wide > height / 2 - par["m1"]["pitch_nm"]:
        raise ValueError(f"{name}: NMOS sheets {active * wide:.0f} nm wide don't fit half the cell")
    rects.append(("ACTIVE", 0, height * 0.25 - active * wide / 2, width, height * 0.25 + active * wide / 2, "nmos"))
    rects.append(("ACTIVE", 0, height * 0.75 - active / 2, width, height * 0.75 + active / 2, "pmos"))
    pins, wires = {}, {}
    for pin, direction, track, c0, c1 in plan["pins"]:
        y = track * pitch
        x0, x1 = c0 * cpp + cpp / 4, c1 * cpp - cpp / 4 if c1 > c0 else c0 * cpp + cpp * 0.75
        rects.append(("M1", x0, y - w_m1 / 2, x1, y + w_m1 / 2, pin))
        pins[pin] = {"direction": direction, "rect": [x0, y - w_m1 / 2, x1, y + w_m1 / 2]}
        wires[pin] = x1 - x0
    # the output joins the PMOS and NMOS drains: a vertical strap across half the cell
    for pin, direction, *_ in plan["pins"]:
        if direction == "OUTPUT":
            wires[pin] += height * 0.5
    for net, (across, up) in plan["nets"].items():
        wires[net] = across * cpp + up * height
    return {"name": name, "width_nm": width, "height_nm": height, "cpp": plan["cpp"],
            "tracks": nd["parasitics"]["cell_tracks"], "area_um2": width * height * 1e-6,
            "pins": pins, "wires": wires, "rects": rects}


def apart(c, par):
    """No two pins of a cell touch or come closer than M1's spacing: two that did
    would be one net in the layout (HA_X1's and FA_X1's B once lay on SUM)."""
    spacing = par["m1"]["pitch_nm"] - par["m1"]["width_nm"]
    pins = list(c["pins"].items())
    for i, (p, a) in enumerate(pins):
        for q, b in pins[i + 1:]:
            (ax0, ay0, ax1, ay1), (bx0, by0, bx1, by1) = a["rect"], b["rect"]
            dx, dy = max(ax0 - bx1, bx0 - ax1, 0), max(ay0 - by1, by0 - ay1, 0)
            if (dx * dx + dy * dy) ** 0.5 < spacing - 1e-6:
                raise ValueError(f"{c['name']}: pins {p} and {q} are closer than M1's spacing")


def lef(cells, nd, par):
    u = 1e-3                                              # nm -> um
    out = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', ""]
    site = f"site_{nd['name']}"
    for c in cells:
        name, kind = c["name"], c.get("kind", "comb")
        cls = ("CORE WELLTAP" if name.startswith("TAP") else "CORE SPACER" if name.startswith(("FILL", "DECAP"))
               else "CORE ANTENNACELL" if name.startswith("ANTENNA") else "CORE TIEHIGH" if name.startswith("TIEHI")
               else "CORE TIELOW" if name.startswith("TIELO") else "CORE")
        out += [f"MACRO {c['name']}", f"  CLASS {cls} ;", "  ORIGIN 0 0 ;",
                f"  SIZE {c['width_nm'] * u:.4f} BY {c['height_nm'] * u:.4f} ;",
                "  SYMMETRY X Y ;", f"  SITE {site} ;"]
        for pin, p in c["pins"].items():
            x0, y0, x1, y1 = (v * u for v in p["rect"])
            out += [f"  PIN {pin}", f"    DIRECTION {p['direction']} ;", "    USE SIGNAL ;"]
            if name.startswith("ANTENNA"):
                out.append("    ANTENNADIFFAREA 0.0005 ;")
            out += ["    PORT",
                    "      LAYER M1 ;", f"        RECT {x0:.4f} {y0:.4f} {x1:.4f} {y1:.4f} ;", "    END", f"  END {pin}"]
        w = par["m1"]["width_nm"] * u
        for pin, use, y in (("VDD", "POWER", c["height_nm"] * u), ("VSS", "GROUND", 0.0)):
            out += [f"  PIN {pin}", "    DIRECTION INOUT ;", f"    USE {use} ;", "    PORT", "      LAYER M1 ;",
                    f"        RECT 0 {y - w / 2:.4f} {c['width_nm'] * u:.4f} {y + w / 2:.4f} ;",
                    "    END", f"  END {pin}"]
        out += [f"END {c['name']}", ""]
    out.append("END LIBRARY")
    return "\n".join(out) + "\n"


def build(node_name, names=None):
    from cells import library, netlist             # netlist imports this module
    nd = common.node(node_name)
    par = json.loads((common.ROOT / "parasitics" / f"{node_name}.json").read_text())
    sizing = netlist.sizing_of(node_name)
    specs = {s.name: s for s in library.specs()}
    cells = []
    for n in names or specs:
        _, geo = netlist.make(specs[n], nd, par, sizing)
        geo["kind"] = specs[n].kind
        apart(geo, par)
        cells.append(geo)
    out = HERE / node_name
    out.mkdir(exist_ok=True)
    (out / "cells.lef").write_text(lef(cells, nd, par))
    (out / "layout.json").write_text(json.dumps({c["name"]: c for c in cells}, indent=1))
    return cells


if __name__ == "__main__":
    for c in build(sys.argv[1] if len(sys.argv) > 1 else "7nm"):
        print(c["name"], f"{c['width_nm']:.0f} x {c['height_nm']:.0f} nm = {c['area_um2']:.5f} um2")
