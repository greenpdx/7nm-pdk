"""Stage 7: one node packaged as a PDK folder that Yosys, OpenSTA and OpenROAD read,
in open_pdks' layout:

    pdk_<node>/libs.ref/sub10_<node>_sc/
        techlef/sub10_<node>_sc__nom.tlef   site, routing layers, vias, R and C
        lef/sub10_<node>_sc.lef        the cells' abstracts (cells/layout.py)
        gds/sub10_<node>_sc.gds        the cells' rectangle layouts
        lib/<library>.lib              Liberty (char/characterize.py)
        spice/sub10_<node>_sc.spice    netlists with extracted RC (cells/netlist.py)
        cells.json                     each cell's pins, kind and function
    pdk_<node>/libs.tech/ngspice/bsimcmg_<node>.lib   the models (load bsimcmg.osdi first)
    pdk_<node>/libs.tech/klayout/sub10_<node>.map     LEF layers to GDS numbers
    pdk_<node>/libs.tech/klayout/sub10_<node>.lyp, .lyt  KLayout's layers and technology
    pdk_<node>/libs.tech/creda/sub10_<node>.stack     CReda's 3D stack
    pdk_<node>/libs.tech/librelane/                   LibreLane's config, tracks, meta.json
    pdk_<node>/libs.tech/magic/sub10_<node>.tech, .magicrc, .tcl   Magic's tech and setup
    pdk_<node>/libs.tech/netgen/sub10_<node>_setup.tcl             Netgen's LVS setup
    pdk_<node>/libs.tech/openrcx/stack.json           the metals, for OpenRCX's rules (`make rcx`)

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
        """A metal's landing on a cut of half-width c: its own width across, 2c along its
        direction; on M1 only the cut's own length, since the cells' M1 pins sit a gate pitch
        apart and a longer landing comes closer than the spacing to the next pin."""
        w = metal[3] / 2 * UM
        along = c if metal[0] == "M1" else 2 * c
        return (f"    RECT {-along:g} {-w:g} {along:g} {w:g} ;" if metal[1] == "HORIZONTAL" else
                f"    RECT {-w:g} {-along:g} {w:g} {along:g} ;")
    for i in range(len(layers) - 1):
        lo, hi = layers[i], layers[i + 1]
        c = min(lo[3], hi[3]) / 2 * UM
        out += [f"VIA V{i + 1}_default DEFAULT", f"  LAYER {lo[0]} ;", pad(lo, c),
                f"  LAYER V{i + 1} ;", f"    RECT {-c:g} {-c:g} {c:g} {c:g} ;",
                f"  LAYER {hi[0]} ;", pad(hi, c), f"END V{i + 1}_default", ""]
    # Arrays of cuts sized to fit, for the power grid (its M1 rails are one wire wide).
    for i in range(len(layers) - 1):
        lo, hi = layers[i], layers[i + 1]
        cut = min(lo[3], hi[3])
        c = cut / 2 * UM
        space = lo[2] - cut
        out += [f"VIARULE V{i + 1}_GEN GENERATE", f"  LAYER {lo[0]} ;", "    ENCLOSURE 0 0 ;",
                f"  LAYER {hi[0]} ;", "    ENCLOSURE 0 0 ;", f"  LAYER V{i + 1} ;",
                f"    RECT {-c:g} {-c:g} {c:g} {c:g} ;",
                f"    SPACING {(cut + space) * UM:g} BY {(cut + space) * UM:g} ;",
                f"    RESISTANCE {pdk['via_resistance_ohm'][lo[4]]:g} ;", f"END V{i + 1}_GEN", ""]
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
    """A pin is metal: drawn on the layer itself and again on its pin datatype, with its name as
    text (as Magic writes them, so that the two stream-outs agree)."""
    numbers = common.assumptions()["pdk"]["gds"]
    lines = [f"# LEF/DEF layer, purpose, GDS layer, datatype: sub10 {node_name}"]
    for name, n in numbers.items():
        if name.startswith("M"):
            lines += [f"{name} NET,SPNET,PIN,LEFPIN,VIA {n} 0", f"{name} PIN,LEFPIN {n} 2", f"NAME {name}/PIN {n} 1"]
        elif name.startswith("V"):
            lines.append(f"{name} VIA {n} 0")
    lines.append(f"DIEAREA ALL {numbers['BOUNDARY']} 0")
    return "\n".join(lines) + "\n"


COLOURS = {"TKOX": "#cc9900", "ACTIVE": "#00cc66", "GATE": "#ff0000", "M1": "#0000ff", "V1": "#3333cc", "M2": "#ff00ff",
           "V2": "#993399", "M3": "#00cccc", "V3": "#339999", "M4": "#ffcc00", "V4": "#cc9900",
           "M5": "#9966ff", "V5": "#6633cc", "M6": "#ff6600", "V6": "#cc3300", "M7": "#66cc00",
           "BOUNDARY": "#999999"}


def lyp(node_name):
    """KLayout's layer properties (and CReda's colours): drawing, pin and label of each layer."""
    numbers = common.assumptions()["pdk"]["gds"]
    out = ['<?xml version="1.0" encoding="utf-8"?>', "<layer-properties>"]
    for name, n in numbers.items():
        purposes = [("drawing", 0)] + ([("pin", 2), ("label", 1)] if name.startswith("M") else [])
        for purpose, dt in purposes:
            out += [" <properties>", f"  <frame-color>{COLOURS[name]}</frame-color>",
                    f"  <fill-color>{COLOURS[name]}</fill-color>", "  <frame-brightness>0</frame-brightness>",
                    "  <fill-brightness>0</fill-brightness>",
                    f"  <dither-pattern>{'I1' if purpose != 'drawing' or name == 'BOUNDARY' else 'I5'}</dither-pattern>",
                    "  <line-style/>", "  <valid>true</valid>", f"  <visible>{'false' if purpose == 'label' else 'true'}</visible>",
                    "  <transparent>false</transparent>", "  <width>1</width>", "  <marked>false</marked>",
                    "  <xfill>false</xfill>", "  <animation>0</animation>",
                    f"  <name>{name}.{purpose} - {n}/{dt}</name>", f"  <source>{n}/{dt}@1</source>", " </properties>"]
    out.append("</layer-properties>")
    return "\n".join(out) + "\n"


def lyt(node_name):
    pdk = common.assumptions()["pdk"]
    return "\n".join(['<?xml version="1.0" encoding="utf-8"?>', "<technology>", f" <name>sub10_{node_name}</name>",
                      f" <dbu>{1 / pdk['database_microns']:g}</dbu>",
                      f" <layer-properties_file>sub10_{node_name}.lyp</layer-properties_file>",
                      " <add-other-layers>true</add-other-layers>", "</technology>"]) + "\n"


def layer_stack(node_name):
    """CReda's 3D stack: each layer's bottom and thickness (um). The metals are as thick as the
    tech LEF has them (twice their width); each via as tall as the metal under it is thick."""
    numbers = common.assumptions()["pdk"]["gds"]
    lines = [f"# sub10 {node_name}: where each layer sits, in microns above the substrate.",
             f"cell-area {numbers['BOUNDARY']}/0", "",
             f"{numbers['ACTIVE']}/0 0 0.02 # ACTIVE", f"{numbers['GATE']}/0 0.02 0.03 # GATE"]
    z = 0.06
    layers = stack(node_name)
    for i, (name, _, _, width, _) in enumerate(layers):
        t = 2 * width * UM
        lines.append(f"{numbers[name]}/0 {z:.4f} {t:.4f} # {name}")
        z += t
        if i + 1 < len(layers):
            lines.append(f"{numbers[f'V{i + 1}']}/0 {z:.4f} {t:.4f} # V{i + 1}")
            z += t
    return "\n".join(lines) + "\n"


def rcx_stack(node_name):
    """The metals as pdk/rcx_reference.py reads them, for OpenRCX's rules: each one's bottom,
    thickness and width (nm) and sheet resistance, placed as layer_stack places them."""
    pdk = common.assumptions()["pdk"]
    z, layers = 60.0, {}
    for name, _, _, width, factor in stack(node_name):
        t = 2 * width
        rho = pdk["resistivity_uohm_cm"][factor] * 1e-8
        layers[name] = {"z": z, "t": t, "w": width, "rsq": float(f"{rho / (t * 1e-9):.4g}")}
        z += 2 * t
    eps = common.node(node_name)["parasitics"]["ild_eps"]
    return json.dumps({"eps": eps, "layers": layers}, indent=1) + "\n"


def magic(node_name):
    """Magic's tech file, .magicrc and setup, and Netgen's setup, for LibreLane's Magic steps
    (stream-out, the design's LEF, extraction for LVS) and Netgen's LVS.

    Each GDS layer is a type of its own; the metals join through their vias, each a contact type
    exactly as big as its cut, so a GDS read in and written out is unchanged. The cells' ACTIVE
    and GATE are kept but not made into devices: LVS of a design is cell by cell. One lambda is
    0.5 nm (every width and pitch is a whole number of them); Magic's grid is half of that, the
    database unit."""
    nm_per_lambda = 0.5
    pdk = common.assumptions()["pdk"]
    numbers = pdk["gds"]
    layers = stack(node_name)
    metals = [name for name, *_ in layers]
    n = len(metals)
    base = [b for b in numbers if not b[0] in "MV" and b != "BOUNDARY"]
    via = {f"V{i + 1}": (metals[i], metals[i + 1]) for i in range(n - 1)}
    drawing, pin, label = 0, 2, 1
    tech = f"sub10_{node_name}"

    def lam(nm):
        value = nm / nm_per_lambda
        assert abs(value - round(value)) < 1e-6, f"{nm} nm is not a whole number of lambda"
        return round(value)

    def t(name):
        return name.lower()

    out = [f"# {tech}'s Magic tech: a predictive nanosheet process, which no fab makes.",
           f"# Made by pdk/package.py. Lengths in lambda: {nm_per_lambda} nm.",
           "tech", "  format 35", f"  {tech}", "end", "",
           "version", "  version 1", f'  description "{tech}: for LibreLane (stream-out, LEF, LVS extraction)"', "end", "",
           "planes", *(f"  {t(b)}" for b in base), *(f"  metal{i + 1}" for i in range(n)), "  comment", "end", "",
           "types", *(f"  {t(b)} {t(b)}" for b in base)]
    for i, m in enumerate(metals):
        out.append(f"  metal{i + 1} {t(m)},metal{i + 1}")
        if f"V{i + 1}" in via:
            out.append(f"  metal{i + 1} v{i + 1}")
        out.append(f" -metal{i + 1} obs{t(m)}")
    out += ["  comment boundary", "end", "", "contact"]
    out += [f"  {t(v)} {t(lo)} {t(hi)}" for v, (lo, hi) in via.items()]
    out += ["  stackable", "end", "", "aliases"]
    out += [f"  all{t(m)} *{t(m)}" for m in metals]
    out += ["end", "", "styles", "  styletype mos"]
    out += [f"  {t(b)} {k + 2}" for k, b in enumerate(base)]
    for i, m in enumerate(metals):
        out += [f"  {t(m)} {20 + i % 8}", f"  obs{t(m)} {20 + i % 8}"]
        if f"V{i + 1}" in via:
            out.append(f"  v{i + 1} {20 + i % 8} 32")
    out += ["  boundary 33", "end", "", "compose"]
    # An obstruction painted over metal leaves the metal: else a pin under one would be lost.
    for i, m in enumerate(metals):
        for have in [t(m)] + [f"v{k}" for k in (i, i + 1) if f"V{k}" in via]:
            out.append(f"  paint {have} obs{t(m)} {have}")
    out += ["end", "", "connect"]
    out += [f"  {t(b)} {t(b)}" for b in base]
    out += [f"  all{t(m)} all{t(m)}" for m in metals]
    out += ["end", ""]
    scale = f" scalefactor {round(nm_per_lambda * 10)} angstroms"
    out += ["cifoutput", "style gdsii", scale, " options calma-permissive-labels", ""]
    for b in base:
        out += [f" layer {b} {t(b)}", f"  calma {numbers[b]} {drawing}"]
    for m in metals:
        g = numbers[m]
        out += [f" layer {m} all{t(m)}", f"  calma {g} {drawing}", f" layer {m}PIN", f"  labels all{t(m)} port",
                f"  calma {g} {pin}", f" layer {m}TXT", f"  labels all{t(m)}", f"  calma {g} {label}"]
    for v in via:
        out += [f" layer {v} {t(v)}", f"  calma {numbers[v]} {drawing}"]
    # The outline: drawn, or a cell's fixed box (the design's die area).
    out += [" templayer CELLBOUND", "  boundary", " layer BOUNDARY boundary", "  or CELLBOUND",
            f"  calma {numbers['BOUNDARY']} {drawing}", "end", ""]
    out += ["cifinput", "style gdsii", scale, " options ignore-unknown-layer-labels", ""]
    for b in base:
        out += [f" layer {t(b)} {b}", f" calma {b} {numbers[b]} {drawing}"]
    for m in metals:
        g = numbers[m]
        out += [f" layer {t(m)} {m},{m}PIN,{m}TXT", f"  labels {m}", f"  labels {m}PIN port", f"  labels {m}TXT text",
                f" calma {m} {g} {drawing}", f" calma {m}PIN {g} {pin}", f" calma {m}TXT {g} {label}"]
    for v in via:                                       # the cuts last: a contact over its metals
        out += [f" layer {t(v)} {v}", f" calma {v} {numbers[v]} {drawing}"]
    out += [" layer boundary BOUNDARY", f" calma BOUNDARY {numbers['BOUNDARY']} {drawing}", "end", ""]
    # Width and spacing of the metals and cuts, for Magic's own checks of a DEF (not in the flow:
    # see `librelane`). Before `lef`, which takes a wire's width from here.
    out += ["drc", " style drc variants (fast),(full)", ""]
    for i, (name, _, pitch, width, _) in enumerate(layers):
        out += [f' width all{t(name)} {lam(width)} "{name}.W: {name} width < {width:g} nm"',
                f' spacing all{t(name)} all{t(name)} {lam(pitch - width)} touching_ok '
                f'"{name}.S: {name} spacing < {pitch - width:g} nm"']
        if i + 1 < n:
            cut = min(width, layers[i + 1][3])
            out += [f' width v{i + 1} {lam(cut)} "V{i + 1}.W: V{i + 1} width < {cut:g} nm"',
                    f' spacing v{i + 1} v{i + 1} {lam(pitch - cut)} touching_ok '
                    f'"V{i + 1}.S: V{i + 1} spacing < {pitch - cut:g} nm"']
    out += ["end", "", "lef"]
    out += [f"  routing {t(m)} {m}" for m in metals]
    out += [f"  cut {t(v)} {v}" for v in via]
    out += [f"  obs obs{t(m)} {m}" for m in metals]
    out += [f"  obs obs{t(lo)} {v}" for v, (lo, _) in via.items()]   # a via in an OBS: metal under it
    out += ["end", ""]
    # Extraction: nets only (no devices), each metal's sheet resistance in milliohms.
    out += ["extract", " style ngspice", " cscale 1", f" lambda {nm_per_lambda / 10:g}", " units microns",
            " step 10", " sidehalo 1", ""]
    out += [f" planeorder {t(b)} {k}" for k, b in enumerate(base)]
    out += [f" planeorder metal{i + 1} {len(base) + i}" for i in range(n)]
    out.append(f" planeorder comment {len(base) + n}")
    for i, (name, _, _, width, factor) in enumerate(layers):
        rho = pdk["resistivity_uohm_cm"][factor] * 1e-8
        out.append(f" resist all{t(name)}/metal{i + 1} {round(rho / (2 * width * 1e-9) * 1000)}")
        if i + 1 < n:
            out.append(f" contact v{i + 1} {pdk['via_resistance_ohm'][factor] * 1000:g}")
    out += ["end", "", "wiring", "end", "", "router", "end", "", "plowing", "end", "", "plot", "end", ""]
    files = {f"magic/{tech}.tech": "\n".join(out)}
    files[f"magic/{tech}.magicrc"] = "\n".join([
        f"# {tech}'s .magicrc: LibreLane's Magic steps start from this. Made by pdk/package.py.",
        "set SUB10_MAGIC [file dirname [file normalize [info script]]]",
        f"tech load $SUB10_MAGIC/{tech}.tech",
        f'if {{[tech name] != "{tech}"}} {{quit -noprompt}}',
        f"source $SUB10_MAGIC/{tech}.tcl",
        "snap internal",
        "ext2spice scale off", ""])
    files[f"magic/{tech}.tcl"] = "\n".join([
        f"# {tech}'s Magic setup (LibreLane's MAGIC_PDK_SETUP), sourced by {tech}.magicrc.",
        "set VDD VDD", "set GND VSS", "set SUB VSS", ""])
    files[f"netgen/{tech}_setup.tcl"] = "\n".join([
        f"# {tech}'s Netgen setup, for LVS. Made by pdk/package.py. The cells' netlists carry",
        "# their transistors as subcircuits (BSIM-CMG through OSDI) with extracted R and C; a",
        "# design is compared cell by cell, its cells black boxes.",
        "permute default", "property default", "property parallel none",
        "set cells1 [cells list -all -circuit1]", "set cells2 [cells list -all -circuit2]", "",
        "# Fills, the tap and decaps only join the rails: not compared.",
        "foreach c {1 2} {",
        "    foreach cell [set cells$c] {",
        "        if {[regexp {^(FILL|TAP|DECAP)_X[0-9]+$} $cell]} {",
        '            ignore class "-circuit$c $cell"',
        "        }", "    }", "}", "",
        "# A cell black-boxed in LVS: its pins matched by name.",
        "if {[model blackbox]} {",
        "    foreach cell $cells1 {",
        '        if {[model "-circuit1 $cell"] == "blackbox" && [lsearch $cells2 $cell] >= 0} {',
        '            equate pins "-circuit1 $cell" "-circuit2 $cell"',
        "        }", "    }", "}", ""])
    return files


def librelane(node_name):
    """LibreLane's PDK config: config.tcl, the library's config.tcl, tracks.info, the cells
    synthesis leaves alone, and meta.json, the flow's steps this PDK has nothing for (most of
    Magic's, a DRC deck): the server puts it in each run's config."""
    lib = f"sub10_{node_name}_sc"
    nd = common.node(node_name)
    par = json.loads((common.ROOT / "parasitics" / f"{node_name}.json").read_text())
    root = "$::env(PDK_ROOT)/$::env(PDK)"
    ref = f"{root}/libs.ref/$::env(STD_CELL_LIBRARY)"
    libs = sorted((common.ROOT / "char" / "liberty").glob(f"sub10_{node_name}_*.lib"))
    tags = [p.stem[len(f"sub10_{node_name}_"):] for p in libs]          # tt_0p65v_25c
    lib_dict = " ".join(f'"*_{t}" "{ref}/lib/sub10_{node_name}_{t}.lib"' for t in tags)
    vdd = nd["vdd"] if "vdd" in nd else float(tags[0].split("_")[1][:-1].replace("p", "."))
    layers = stack(node_name)
    m4, m5 = layers[3], layers[4]
    strap = 4 * m4[3] * UM
    files = {}
    files["config.tcl"] = "\n".join([
        f"# sub10 {node_name}: a predictive nanosheet process, which no fab makes. Made by pdk/package.py.",
        f"set ::env(PROCESS) {node_name[:-2]}",
        f"set ::env(DEF_UNITS_PER_MICRON) {common.assumptions()['pdk']['database_microns']}",
        f"if {{ ![info exist ::env(STD_CELL_LIBRARY)] }} {{ set ::env(STD_CELL_LIBRARY) {lib} }}",
        f"if {{ ![info exist ::env(STD_CELL_LIBRARY_OPT)] }} {{ set ::env(STD_CELL_LIBRARY_OPT) {lib} }}",
        'set ::env(VDD_PIN) "VDD"', 'set ::env(GND_PIN) "VSS"',
        f'set ::env(VDD_PIN_VOLTAGE) "{vdd:.2f}"', 'set ::env(GND_PIN_VOLTAGE) "0.00"',
        'set ::env(SCL_POWER_PINS) "VDD"', 'set ::env(SCL_GROUND_PINS) "VSS"',
        f'set ::env(TECH_LEFS) "nom_* {ref}/techlef/$::env(STD_CELL_LIBRARY)__nom.tlef"',
        f'set ::env(CELL_LEFS) [glob "{ref}/lef/*.lef"]',
        f'set ::env(CELL_GDS) [glob "{ref}/gds/*.gds"]',
        f'set ::env(CELL_SPICE_MODELS) [glob "{ref}/spice/*.spice"]',
        f"set ::env(LIB) [dict create {lib_dict}]",
        f'set ::env(STA_CORNERS) "{" ".join(f"nom_{t}" for t in tags)}"',
        f'set ::env(DEFAULT_CORNER) "nom_{next((t for t in tags if t.startswith("tt_")), tags[0])}"',
        'set ::env(TIMING_VIOLATION_CORNERS) "*"',
        "set ::env(MAX_FANOUT_CONSTRAINT) 10", "set ::env(CLOCK_UNCERTAINTY_CONSTRAINT) 0.004",
        "set ::env(CLOCK_TRANSITION_CONSTRAINT) 0.02", "set ::env(TIME_DERATING_CONSTRAINT) 5",
        "set ::env(IO_DELAY_CONSTRAINT) 20",
        "# Signoff: KLayout's stream-out; Magic's extraction for Netgen's LVS; OpenRCX's",
        "# extraction of the wires for the final timing. No DRC deck yet.",
        f'set ::env(RCX_RULESETS) "nom_* {root}/libs.tech/openrcx/sub10_{node_name}.rules"',
        'set ::env(PRIMARY_GDSII_STREAMOUT_TOOL) "klayout"',
        f'set ::env(KLAYOUT_TECH) "{root}/libs.tech/klayout/sub10_{node_name}.lyt"',
        f'set ::env(KLAYOUT_PROPERTIES) "{root}/libs.tech/klayout/sub10_{node_name}.lyp"',
        f'set ::env(KLAYOUT_DEF_LAYER_MAP) "{root}/libs.tech/klayout/sub10_{node_name}.map"',
        f'set ::env(MAGICRC) "{root}/libs.tech/magic/sub10_{node_name}.magicrc"',
        f'set ::env(MAGIC_TECH) "{root}/libs.tech/magic/sub10_{node_name}.tech"',
        f'set ::env(MAGIC_PDK_SETUP) "{root}/libs.tech/magic/sub10_{node_name}.tcl"',
        f'set ::env(NETGEN_SETUP) "{root}/libs.tech/netgen/sub10_{node_name}_setup.tcl"',
        f'set ::env(TRACKS_INFO_FILE) "{root}/libs.tech/librelane/$::env(STD_CELL_LIBRARY)/tracks.info"',
        "# Power: M1 rails, M4 straps up, M5 across.",
        "set ::env(FP_PDN_RAIL_LAYER) M1", "set ::env(FP_PDN_VERTICAL_LAYER) M4",
        "set ::env(FP_PDN_HORIZONTAL_LAYER) M5", "set ::env(FP_PDN_RAIL_OFFSET) 0",
        f"set ::env(FP_PDN_RAIL_WIDTH) {par['m1']['width_nm'] * UM:g}",
        f"set ::env(FP_PDN_VWIDTH) {strap:g}", f"set ::env(FP_PDN_HWIDTH) {strap:g}",
        f"set ::env(FP_PDN_VSPACING) {strap:g}", f"set ::env(FP_PDN_HSPACING) {strap:g}",
        "set ::env(FP_PDN_VOFFSET) 1", f"set ::env(FP_PDN_VPITCH) {100 * m4[2] * UM:g}",
        "set ::env(FP_PDN_HOFFSET) 1", f"set ::env(FP_PDN_HPITCH) {100 * m5[2] * UM:g}",
        f"set ::env(FP_PDN_CORE_RING_VWIDTH) {strap:g}", f"set ::env(FP_PDN_CORE_RING_HWIDTH) {strap:g}",
        f"set ::env(FP_PDN_CORE_RING_VSPACING) {strap:g}", f"set ::env(FP_PDN_CORE_RING_HSPACING) {strap:g}",
        "set ::env(FP_PDN_CORE_RING_VOFFSET) 0.5", "set ::env(FP_PDN_CORE_RING_HOFFSET) 0.5",
        'set ::env(MACRO_BLOCKAGES_LAYER) "M1 M2 M3 M4"',
        "# Routing: M2 up (M1 is the cells'), pins on M2 and M3, the clock from M4 (a",
        "# quarter of M2's resistance and a seventh of M3's), and timed as such before routing.",
        'set ::env(FP_IO_HLAYER) "M3"', 'set ::env(FP_IO_VLAYER) "M2"',
        'set ::env(RT_MIN_LAYER) "M2"', f'set ::env(RT_MAX_LAYER) "{layers[-1][0]}"',
        'set ::env(RT_CLOCK_MIN_LAYER) "M4"',
        'set ::env(CLOCK_WIRE_RC_LAYERS) "M4 M5"', 'set ::env(SIGNAL_WIRE_RC_LAYERS) "M2 M3"',
        f'set ::env(GRT_LAYER_ADJUSTMENTS) "{",".join(["0.99"] + ["0"] * (len(layers) - 1))}"',
        "set ::env(FP_TAPCELL_DIST) 5", "set ::env(HEURISTIC_ANTENNA_THRESHOLD) 90",
        f'source "{root}/libs.tech/librelane/$::env(STD_CELL_LIBRARY)/config.tcl"']) + "\n"
    physical = ["TAP_X1", "FILL_X1", "FILL_X2", "FILL_X4", "FILL_X8", "DECAP_X4", "DECAP_X8", "ANTENNA_X1"]
    untimed = ["LATCH_X1", "ICG_X1"]                    # no timing in the Liberty
    files[f"{lib}/config.tcl"] = "\n".join([
        f"# {lib}'s LibreLane config. Made by pdk/package.py.",
        f'set ::env(PLACE_SITE) "site_{node_name}"',
        'set ::env(WELLTAP_CELL) "TAP_X1"', 'set ::env(ENDCAP_CELL) "FILL_X2"',
        'set ::env(FILL_CELLS) "FILL_X1 FILL_X2 FILL_X4 FILL_X8"', 'set ::env(DECAP_CELLS) "DECAP_X4 DECAP_X8"',
        'set ::env(DIODE_CELL) "ANTENNA_X1/A"', 'set ::env(SYNTH_DRIVING_CELL) "INV_X2/Y"',
        'set ::env(SYNTH_BUFFER_CELL) "BUF_X1/A/X"', 'set ::env(SYNTH_TIEHI_CELL) "TIEHI_X1/HI"',
        'set ::env(SYNTH_TIELO_CELL) "TIELO_X1/LO"', "set ::env(OUTPUT_CAP_LOAD) 2",
        "set ::env(MAX_TRANSITION_CONSTRAINT) 0.1", "set ::env(MAX_CAPACITANCE_CONSTRAINT) 0.02",
        'set ::env(CTS_ROOT_BUFFER) "CLKBUF_X4"', 'set ::env(CTS_CLK_BUFFERS) "CLKBUF_X4"',
        'set ::env(CELL_PAD_EXCLUDE) "TAP_* DECAP_* FILL_*"',
        "set ::env(GPL_CELL_PADDING) 0", "set ::env(DPL_CELL_PADDING) 0",
        f'set ::env(SYNTH_EXCLUDED_CELL_FILE) "{root}/libs.tech/librelane/{lib}/synth_exclude.cells"',
        f'set ::env(PNR_EXCLUDED_CELL_FILE) "{root}/libs.tech/librelane/{lib}/pnr_exclude.cells"']) + "\n"
    files[f"{lib}/synth_exclude.cells"] = "\n".join(physical + untimed) + "\n"
    files[f"{lib}/pnr_exclude.cells"] = ""
    files[f"{lib}/tracks.info"] = "\n".join(
        f"{name} {axis} {(0 if d == 'HORIZONTAL' else p / 2) * UM:g} {p * UM:g}"
        for name, d, p, _, _ in layers for axis in ("X", "Y")) + "\n"
    # Magic cannot write the 0.25 nm grid (its GDS unit is at least 1 Angstrom), and reads a GDS
    # read-only (the cells', for its stream-out and the design's LEF; the design's, for its DRC)
    # only at 1 nm. So of Magic's steps only extraction runs, from the DEF and LEFs, for LVS: no
    # Magic stream-out (nor XOR against KLayout's), design LEF (nor its antenna check) or DRC.
    # No DRC deck for KLayout yet.
    no_magic = ["Magic.StreamOut", "KLayout.XOR", "Checker.XOR", "Magic.WriteLEF", "Odb.CheckDesignAntennaProperties",
                "Magic.DRC", "Checker.MagicDRC"]
    steps = {s: None for s in no_magic + ["KLayout.DRC", "Checker.KLayoutDRC", "OpenROAD.IRDropReport"]}
    files["meta.json"] = json.dumps({"version": 2, "flow": "Classic", "substituting_steps": steps}, indent=1) + "\n"
    # Design settings sized for these cells, which LibreLane takes only from a design's config:
    # the server puts them in a run's config unless it sets them. Hold is repaired to a margin of
    # about one buffer (BUF_X1 in tt, mid-table, 6 ps), as LibreLane's 0.1 ns is for sky130's; at
    # 0.1 ns repair needs over a hundred buffers for a few flip-flops and stops. The clock tree's
    # leaves are small groups of near flip-flops (8 within 5 um), as ptm22's are, for little skew
    # between neighbours; with that, CLKBUF_X4 alone, the clock on M4 and up, and an uncertainty
    # (4 ps) well under a flip-flop and a gate, hold repair has little to do.
    files["defaults.json"] = json.dumps({"PL_RESIZER_HOLD_SLACK_MARGIN": 0.005,
                                         "GRT_RESIZER_HOLD_SLACK_MARGIN": 0.005,
                                         "CTS_SINK_CLUSTERING_SIZE": 8,
                                         "CTS_SINK_CLUSTERING_MAX_DIAMETER": 5}, indent=1) + "\n"
    return files


def tech_files(node_name, root):
    """The files for LibreLane, KLayout and CReda, in the PDK folder."""
    tech = root / "libs.tech"
    for d in ("klayout", "creda", "librelane"):
        (tech / d).mkdir(parents=True, exist_ok=True)
    (tech / "klayout" / f"sub10_{node_name}.lyp").write_text(lyp(node_name))
    (tech / "klayout" / f"sub10_{node_name}.lyt").write_text(lyt(node_name))
    (tech / "klayout" / f"sub10_{node_name}.map").write_text(layer_map(node_name))
    (tech / "creda" / f"sub10_{node_name}.stack").write_text(layer_stack(node_name))
    files = {f"librelane/{name}": text for name, text in librelane(node_name).items()}
    files.update(magic(node_name))
    files["openrcx/stack.json"] = rcx_stack(node_name)
    for name, text in files.items():
        path = tech / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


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
    (ref / "techlef" / f"{lib}__nom.tlef").write_text(techlef(node_name))
    shutil.copy(cells / "cells.lef", ref / "lef" / f"{lib}.lef")
    shutil.copy(cells / "cells.spice", ref / "spice" / f"{lib}.spice")
    shutil.copy(cells / "cells.json", ref / "cells.json")
    gds(node_name, layout, ref / "gds" / f"{lib}.gds")
    for old in (ref / "lib").glob("*.lib"):
        old.unlink()
    for liberty in (common.ROOT / "char" / "liberty").glob(f"sub10_{node_name}_*.lib"):
        shutil.copy(liberty, ref / "lib" / liberty.name)
    for models in (common.ROOT / "models").glob(f"bsimcmg_{node_name}*.lib"):      # tt, and each corner's
        shutil.copy(models, tech / "ngspice" / models.name)
    tech_files(node_name, root)
    return root


if __name__ == "__main__":
    print(package(sys.argv[1] if len(sys.argv) > 1 else "7nm"))
