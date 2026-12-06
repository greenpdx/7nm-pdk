"""Stage 7: one node packaged as a PDK folder that Yosys, OpenSTA and OpenROAD read,
in open_pdks' layout:

    pdk_<node>/libs.ref/sub10_<node>_sc/
        techlef/sub10_<node>_sc.tlef   site, routing layers, vias, R and C
        lef/sub10_<node>_sc.lef        the cells' abstracts (cells/layout.py)
        gds/sub10_<node>_sc.gds        the cells' rectangle layouts
        lib/<library>.lib              Liberty (char/characterize.py)
        spice/sub10_<node>_sc.spice    netlists with extracted RC (cells/netlist.py)
        cells.json                     each cell's pins, kind and function
    pdk_<node>/libs.tech/ngspice/bsimcmg_<node>.lib   the models (load bsimcmg.osdi first)
    pdk_<node>/libs.tech/klayout/sub10_<node>.map     LEF layers to GDS numbers

Usage: python3 -m pdk.package [node]
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

UM = 1e-3          # nm -> um


def stack(node_name):
    """The routing layers: (name, direction, pitch nm, width nm, factor) from assumptions.yaml."""
    nd = common.node(node_name)
    pdk = common.assumptions()["pdk"]
    m1 = nd["parasitics"]["metal_pitch"][node_name]
    out = []
    for name, direction, pitch, width in pdk["layers"]:
        p = nd["gate_pitch"] if pitch == "cpp" else m1 * pitch
        factor = 1 if pitch in ("cpp", 1) else pitch
        out.append((name, direction, p, p * width, factor))
    return out


def techlef(node_name):
    nd = common.node(node_name)
    pdk = common.assumptions()["pdk"]
    par = json.loads((common.ROOT / "parasitics" / f"{node_name}.json").read_text())
    dbu = pdk["database_microns"]
    grid = 1 / dbu
    c_per_um = par["m1"]["c_per_um"] * 1e12                          # pF / um
    layers = stack(node_name)
    out = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "",
           "UNITS", f"  DATABASE MICRONS {dbu} ;", "END UNITS", "", f"MANUFACTURINGGRID {grid:g} ;", "",
           f"SITE site_{node_name}", "  CLASS CORE ;", "  SYMMETRY Y ;",
           f"  SIZE {nd['gate_pitch'] * UM:g} BY {par['cell_height_nm'] * UM:g} ;", f"END site_{node_name}", ""]
    for i, (name, direction, pitch, width, factor) in enumerate(layers):
        rho = pdk["resistivity_uohm_cm"][factor] * 1e-8                # ohm m
        thick = 2 * width * 1e-9
        out += [f"LAYER {name}", "  TYPE ROUTING ;", f"  DIRECTION {direction} ;",
                # horizontal tracks on the rails and pins (multiples of the M1 pitch); vertical
                # ones down the middle of each gate pitch, where the pins are
                f"  PITCH {pitch * UM:g} ;", f"  OFFSET {0 if direction == 'HORIZONTAL' else pitch * UM / 2:g} ;",
                f"  WIDTH {width * UM:g} ;",
                f"  MINWIDTH {width * UM:g} ;", f"  SPACING {(pitch - width) * UM:g} ;",
                f"  THICKNESS {thick * 1e6:g} ;",
                f"  RESISTANCE RPERSQ {rho / thick:.4g} ;",
                f"  CAPACITANCE CPERSQDIST {c_per_um / (width * UM):.4g} ;",
                f"  EDGECAPACITANCE 0 ;", f"END {name}", ""]
        if i + 1 < len(layers):
            cut = min(width, layers[i + 1][3])
            out += [f"LAYER V{i + 1}", "  TYPE CUT ;", f"  WIDTH {cut * UM:g} ;",
                    f"  SPACING {(pitch - cut) * UM:g} ;",
                    f"  RESISTANCE {pdk['via_resistance_ohm'][factor]:g} ;", f"END V{i + 1}", ""]
    def pad(metal, c):
        """A metal's landing on a cut of half-width c: its own width across, 2c along its direction."""
        w = metal[3] / 2 * UM
        return (f"    RECT {-2 * c:g} {-w:g} {2 * c:g} {w:g} ;" if metal[1] == "HORIZONTAL" else
                f"    RECT {-w:g} {-2 * c:g} {w:g} {2 * c:g} ;")
    for i in range(len(layers) - 1):
        lo, hi = layers[i], layers[i + 1]
        c = min(lo[3], hi[3]) / 2 * UM
        out += [f"VIA V{i + 1}_default DEFAULT", f"  LAYER {lo[0]} ;", pad(lo, c),
                f"  LAYER V{i + 1} ;", f"    RECT {-c:g} {-c:g} {c:g} {c:g} ;",
                f"  LAYER {hi[0]} ;", pad(hi, c), f"END V{i + 1}_default", ""]
    out.append("END LIBRARY")
    return "\n".join(out) + "\n"


def gds(node_name, layout, path):
    import klayout.db as db
    pdk = common.assumptions()["pdk"]
    numbers = pdk["gds"]
    ly = db.Layout()
    ly.dbu = 1 / pdk["database_microns"]
    layer = {}

    def li(name, datatype=0):
        key = (name, datatype)
        if key not in layer:
            layer[key] = ly.layer(numbers[name], datatype)
        return layer[key]
    for name, c in layout.items():
        cell = ly.create_cell(name)
        for kind, x0, y0, x1, y1, net in c["rects"]:
            box = db.DBox(x0 * UM, y0 * UM, x1 * UM, y1 * UM)
            cell.shapes(li(kind)).insert(box)
            if kind == "M1" and net not in ("dummy", "gate", "nmos", "pmos"):
                cell.shapes(li(kind, 2)).insert(box)
                cell.shapes(li(kind, 1)).insert(db.DText(net, db.DTrans(box.center().x, box.center().y)))
        cell.shapes(li("BOUNDARY")).insert(db.DBox(0, 0, c["width_nm"] * UM, c["height_nm"] * UM))
    ly.write(str(path))


def layer_map(node_name):
    numbers = common.assumptions()["pdk"]["gds"]
    lines = [f"# LEF/DEF layer, purpose, GDS layer, datatype: sub10 {node_name}"]
    for name, n in numbers.items():
        if name.startswith("M"):
            lines += [f"{name} NET,SPNET,VIA {n} 0", f"{name} PIN,LEFPIN {n} 2", f"NAME {name}/PIN {n} 1"]
        elif name.startswith("V"):
            lines.append(f"{name} VIA {n} 0")
    lines.append(f"DIEAREA ALL {numbers['BOUNDARY']} 0")
    return "\n".join(lines) + "\n"


def package(node_name):
    lib = f"sub10_{node_name}_sc"
    root = common.ROOT / f"pdk_{node_name}"
    ref, tech = root / "libs.ref" / lib, root / "libs.tech"
    for d in ("techlef", "lef", "gds", "lib", "spice"):
        (ref / d).mkdir(parents=True, exist_ok=True)
    for d in ("ngspice", "klayout"):
        (tech / d).mkdir(parents=True, exist_ok=True)
    cells = common.ROOT / "cells" / node_name
    layout = json.loads((cells / "layout.json").read_text())
    (ref / "techlef" / f"{lib}.tlef").write_text(techlef(node_name))
    shutil.copy(cells / "cells.lef", ref / "lef" / f"{lib}.lef")
    shutil.copy(cells / "cells.spice", ref / "spice" / f"{lib}.spice")
    shutil.copy(cells / "cells.json", ref / "cells.json")
    gds(node_name, layout, ref / "gds" / f"{lib}.gds")
    for old in (ref / "lib").glob("*.lib"):
        old.unlink()
    for liberty in (common.ROOT / "char" / "liberty").glob(f"sub10_{node_name}_*.lib"):
        shutil.copy(liberty, ref / "lib" / liberty.name)
    shutil.copy(common.ROOT / "models" / f"bsimcmg_{node_name}.lib", tech / "ngspice" / f"bsimcmg_{node_name}.lib")
    (tech / "klayout" / f"sub10_{node_name}.map").write_text(layer_map(node_name))
    return root


if __name__ == "__main__":
    print(package(sys.argv[1] if len(sys.argv) > 1 else "7nm"))
