"""The macros' views for a flow, from the simulated numbers in macros/<node>/*.json:
a LEF abstract, a GDS abstract, a Verilog model and blackbox, and a Liberty file for
each corner, in pdk_<node>/libs.ref/sub10_<node>_macros.

    python3 -m macros.views [node]

No layout stands behind them. A macro's size is its cells' area (the devices' for the
thick-oxide parts) over FILL, in whole sites; pins are M2 stubs on the bottom edge
(inputs) and the top edge (outputs), supplies are M5 lines. The oscillators and the
reset are made of library cells only, with one thick-oxide transistor in the reset.

Liberty holds what a flow needs: area, pins, capacitances, leakage, and for the fuse
array its flip-flops' setup, hold and clock-to-output times. An oscillator's output has
no timing arc; give its clock to the timer with create_clock (the README has the lines).
"""
import json
import sys

from macros import bench as B
from macros import fuse, por, ring

LIB = f"sub10_{B.NODE}_macros"
OUT = B.ROOT / f"pdk_{B.NODE}" / "libs.ref" / LIB
SITE = (38.0, 162.0)            # nm
M2 = (19.0, 38.0, 19.0)         # offset, pitch, width
PIN_LEN, PIN_EVERY, M5_PITCH = 108.0, 4, 54.0
FILL = 0.5                      # cells' area over the macro's
MIN_ROWS = 8
IO_GATE_PITCH = 258.0           # nm: a thick-oxide gate, 150 nm, and its two contacts
IO_FILL = 0.5


def tag(corner):
    return B.common.corner_tag(B.NODE, corner)


def name(macro):
    return f"sub10_{B.NODE}_{macro}"


def io_area(fins):
    f = B.common.assumptions()["io_device"]
    return fins * f["fin_pitch"] * IO_GATE_PITCH * 1e-6 / IO_FILL


def has(group, key):
    try:
        return group[key] is not None
    except Exception:
        return False


def cells_lib(corner):
    """{cell: {"leakage": nW, "cap": {pin: pF}}} and the flip-flop's times (ns) from the cell library."""
    from liberty.parser import parse_liberty
    from liberty.types import select_cell
    path = B.ROOT / "char" / "liberty" / f"sub10_{B.NODE}_{tag(corner)}.lib"
    lib = parse_liberty(path.read_text())
    out = {}
    for c in lib.get_groups("cell"):
        out[str(c.args[0])] = {"leakage": float(c["cell_leakage_power"]) if has(c, "cell_leakage_power") else float("nan"),
                               "cap": {str(p.args[0]): float(p["capacitance"]) for p in c.get_groups("pin") if has(p, "capacitance")}}
    flop = None
    if "DFF_X1" in out:
        import numpy as np
        c = select_cell(lib, "DFF_X1")
        t = {}
        for p in c.get_groups("pin"):
            for g in p.get_groups("timing"):
                kind = str(g["timing_type"]).strip('"')
                for table in g.groups:
                    if table.group_name in ("rise_constraint", "fall_constraint", "cell_rise", "cell_fall", "rise_transition", "fall_transition"):
                        key = kind if "constraint" in table.group_name else table.group_name.split("_")[1] if "transition" in table.group_name else "delay"
                        t[key] = max(t.get(key, -1.0), float(np.max(table.get_array("values"))))
        if {"setup_rising", "hold_rising", "delay"} <= set(t):
            flop = {"setup": t["setup_rising"], "hold": t["hold_rising"], "delay": t["delay"]}
    return out, flop


# ---- what each macro is


def macros():
    """{macro: {...}} for every macro whose numbers exist."""
    out = {}

    def have(n, key="conditions"):
        p = B.OUT / f"{n}.json"
        d = json.loads(p.read_text()) if p.exists() else {}
        return d if d.get(key) else None

    d = have("ro_ref")
    if d:
        net = ring.ro_ref(B.Net())
        out["ro_ref"] = {"about": f"a ring oscillator and a divider by {d['divide']}: a reference clock near 1 MHz",
                         "net": net, "area": net.area(), "pins": [("EN", "input", 0), ("CLK", "output", 0)],
                         "cap": {"EN": [("NAND2_X1", "A", 1), ("DFFR_X1", "RESET_B", ring.REF_DIV)]},
                         "drive": {"CLK": "BUF_X2"}, "data": d,
                         "note": {c: f"CLK {d['conditions'][c]['out_mhz']:.3f} MHz, {d['conditions'][c]['power_uw']:.1f} uW running" for c in B.CORNERS}}
    d = have("ro_trng")
    if d:
        net = ring.ro_trng(B.Net())
        out["ro_trng"] = {"about": "two ring oscillators that run free of each other, for a sampler to take random bits from",
                          "net": net, "area": net.area(), "pins": [("EN", "input", 0), ("RO0", "output", 0), ("RO1", "output", 0)],
                          "cap": {"EN": [("NAND2_X1", "A", 2)]}, "drive": {"RO0": "BUF_X2", "RO1": "BUF_X2"}, "data": d,
                          "note": {c: "RO0 {:.2f} GHz, RO1 {:.2f} GHz".format(*(r["ghz"] for r in d["conditions"][c])) for c in B.CORNERS}}
    d = have("dco")
    if d:
        net = ring.dco(B.Net())
        out["dco"] = {"about": f"a ring oscillator whose speed CODE sets, and a divider by {d['divide']}",
                      "net": net, "area": net.area(),
                      "pins": [("EN", "input", 0), ("CODE", "input", ring.DCO_BITS), ("CLK", "output", 0)],
                      "cap": {"EN": [("NAND2_X1", "A", 1), ("DFFR_X1", "RESET_B", ring.DCO_DIV + 1 + ring.DCO_BITS)],
                              "CODE": [("DFFR_X1", "D", 1)]},
                      "drive": {"CLK": "BUF_X4"}, "data": d,
                      "note": {c: f"CLK {d['conditions'][c]['min_mhz']:.1f} to {d['conditions'][c]['max_mhz']:.1f} MHz" for c in B.CORNERS}}
    d = have("por", "level")
    if d:
        net = por.por(B.Net())
        leak_area = por.LEAK / 4 * _one("INV_X1").area()       # the off NMOS, four units to an inverter's area
        rows = {r["corner"]: r for r in d["level"]["rows"] if r["temp"] == 25}
        out["por"] = {"about": "power-on reset: POR_N rises once the supply has been above the level for the hold time, and falls when it sags",
                      "net": net, "area": net.area() + leak_area + io_area(por.FINS) * 4,
                      "pins": [("POR_N", "output", 0)], "cap": {}, "drive": {"POR_N": "BUF_X2"}, "data": d,
                      "extra_leak_nw": {c: rows[c]["current_na"] * rows[c]["supply_v"] for c in B.CORNERS},
                      "note": {c: f"level {rows[c]['rising_v']:.3f} V at 25 C, hold {d['hold_us'][c]:.2f} us" for c in B.CORNERS}}
    d = have("efuse", "sense")
    if d:
        bits = d["bits"]
        s = fuse.SHIFT
        per_bit = io_area(fuse.PROGRAM_FINS + fuse.CASCODE_FINS + 2 * s["n_fins"] + 2 * s["p_fins"] * s["p_length_nm"] / 150 + 3 * 12)
        net = fuse_logic(bits)
        out[f"efuse_{bits}"] = {"about": f"{bits} electrical fuses, read one bit at a time, programmed one bit at a time from the VQPS supply",
                                "net": net, "area": net.area() + bits * per_bit + io_area(2 * fuse.CASCODE_FINS),
                                "fill": 0.7, "per_bit_um2": per_bit,
                                "pins": [("CLK", "input", 0), ("ADDR", "input", 7), ("SENSE", "input", 0), ("PROG", "input", 0),
                                         ("BIT", "output", 0), ("VQPS", "supply", 0)],
                                "cap": {"CLK": [("DFF_X1", "CLK", 11)], "ADDR": [("DFF_X1", "D", 1)], "SENSE": [("DFF_X1", "D", 1)],
                                        "PROG": [("DFF_X1", "D", 1)]},
                                "drive": {"BIT": "BUF_X2"}, "data": d, "clocked": True,
                                "note": {c: "a whole fuse reads 0, a blown one 1; the bit turns over at {:.0f} ohm".format(
                                    d["sense"]["conditions"][c]["turnover_ohm"]) for c in B.CORNERS}}
    return out


def _one(cell):
    n = B.Net()
    n.cells[cell] = 1
    return n


def fuse_logic(bits):
    """The fuse array's logic, counted only (for area, leakage and pin capacitance): a flop on every
    input and on BIT, a decoder of two gates a bit, the sense amplifier's clocking."""
    n = B.Net()
    n.cells.update({"DFF_X1": 11, "NAND3_X1": bits, "NOR2_X1": bits, "INV_X1": 3 * 7 + bits, "BUF_X2": 8, "NAND2_X1": 8})
    return n


def size(m):
    import math
    area = m["area"] / m.get("fill", FILL) * 1e6       # nm2
    h = max(MIN_ROWS, round(math.sqrt(area) / SITE[1])) * SITE[1]
    pins = sum(max(1, w) for _, kind, w in m["pins"] if kind == "input")
    w = max(math.ceil(area / h / SITE[0]), PIN_EVERY * (pins + 2)) * SITE[0]
    return w, h


def geometry(m):
    """(w, h), {pin: (layer, rect, direction)}, {supply: rect} in nm."""
    w, h = size(m)
    pins, at = {}, {"input": 0, "output": 0}
    for n, kind, width in m["pins"]:
        if kind == "supply":
            continue
        for i in (range(width) if width else [None]):
            at[kind] += 1
            x = M2[0] + M2[1] * PIN_EVERY * at[kind]
            y0, y1 = (0.0, PIN_LEN) if kind == "input" else (h - PIN_LEN, h)
            pins[n if i is None else f"{n}[{i}]"] = ("M2", [x - M2[2] / 2, y0, x + M2[2] / 2, y1], kind)
    line = lambda y, wide=M5_PITCH: [M5_PITCH, y - wide / 2, w - M5_PITCH, y + wide / 2]
    supplies = {"VSS": line(SITE[1]), "VDD": line(h - SITE[1])}
    if any(kind == "supply" for _, kind, _ in m["pins"]):
        supplies["VQPS"] = line(h / 2, 4 * M5_PITCH)
    return (w, h), pins, supplies


def um(nm):
    return f"{nm / 1000:.5f}".rstrip("0").rstrip(".")


def lef(macro, m):
    (w, h), pins, supplies = geometry(m)
    n = name(macro)
    out = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "", f"MACRO {n}", "  CLASS BLOCK ;",
           f"  FOREIGN {n} 0 0 ;", "  ORIGIN 0 0 ;", f"  SIZE {um(w)} BY {um(h)} ;", "  SYMMETRY X Y ;"]

    def pin(p, layer, rect, direction, use):
        return [f"  PIN {p}", f"    DIRECTION {direction} ;", f"    USE {use} ;", "    PORT", f"      LAYER {layer} ;",
                f"        RECT {' '.join(um(v) for v in rect)} ;", "    END", f"  END {p}"]

    for p, (layer, rect, kind) in pins.items():
        clock = p == "CLK" and kind == "input"
        out += pin(p, layer, rect, kind.upper(), "CLOCK" if clock else "SIGNAL")
    for p, rect in supplies.items():        # VQPS is a wide wire of its own, a signal to the flow
        out += pin(p, "M5", rect, "INPUT" if p == "VQPS" else "INOUT", {"VSS": "GROUND", "VDD": "POWER"}.get(p, "SIGNAL"))
    out.append("  OBS")
    for layer in ("M1", "M2", "M3"):
        out += [f"    LAYER {layer} ;", f"      RECT 0 {um(PIN_LEN + SITE[1] / 2)} {um(w)} {um(h - PIN_LEN - SITE[1] / 2)} ;"]
    return "\n".join(out + ["  END", f"END {n}", "", "END LIBRARY", ""])


def gds(macro, m, path):
    import klayout.db as db
    a = B.common.assumptions()["pdk"]
    num, dbu = a["gds"], 1.0 / a["database_microns"]
    (w, h), pins, supplies = geometry(m)
    ly = db.Layout()
    ly.dbu = dbu
    top = ly.create_cell(name(macro))
    box = lambda r: db.Box(*(round(v / 1000 / dbu) for v in r))
    top.shapes(ly.layer(num["BOUNDARY"], 0)).insert(box([0, 0, w, h]))
    for p, layer, r in [(p, layer, r) for p, (layer, r, _) in pins.items()] + [(p, "M5", r) for p, r in supplies.items()]:
        b = box(r)
        for datatype in (0, 2):
            top.shapes(ly.layer(num[layer], datatype)).insert(b)
        top.shapes(ly.layer(num[layer], 1)).insert(db.Text(p, db.Trans(b.center().x, b.center().y)))
    ly.write(str(path))


# ---- Verilog


def port_list(m, reg=()):
    rows = []
    for p, kind, width in m["pins"]:
        bus = f"[{width - 1}:0] " if width else ""
        rows.append(f"    input {bus}{p}" if kind in ("input", "supply") else f"    output {'reg ' if p in reg else ''}{bus}{p}")
    return "`ifdef USE_POWER_PINS\n    inout VDD,\n    inout VSS,\n`endif\n" + ",\n".join(rows)


def behaviour(macro, m):
    """(parameters, body, registered outputs) of the model."""
    d = m["data"]
    if macro == "ro_ref":
        t = 1e6 / d["conditions"]["tt"]["out_mhz"]
        return (f"    parameter real P_PERIOD_PS = {t:.1f}    // typical; {1e6 / d['conditions']['ss']['out_mhz']:.0f} slow, "
                f"{1e6 / d['conditions']['ff']['out_mhz']:.0f} fast",
                """    // CLK is low while EN is low and first rises half a period after EN.
    initial CLK = 1'b0;
    always @(EN) if (EN !== 1'b1) CLK = 1'b0;
    always begin
        wait (EN === 1'b1);
        #(P_PERIOD_PS / 2.0);
        if (EN === 1'b1) CLK = ~CLK;
    end""", ("CLK",))
    if macro == "ro_trng":
        t = [r["period_ps"] for r in d["conditions"]["tt"]]
        j = d.get("jitter") or {}
        s = [next((r["sigma_fs"] for r in j.get("rows", []) if r["condition"] == "tt" and r["ring"] == i), 0.0) for i in (0, 1)]
        return (f"    parameter real P_PERIOD0_PS = {t[0]:.3f},\n    parameter real P_PERIOD1_PS = {t[1]:.3f},\n"
                f"    parameter real P_JITTER0_FS = {s[0]:.1f},   // of one period, from thermal noise (macros/ring.py)\n"
                f"    parameter real P_JITTER1_FS = {s[1]:.1f},\n    parameter integer P_SEED = 1",
                """    // Each ring's every half period carries its own random part: the model of the jitter
    // a sampler draws its bits from. A simulation's bits are pseudo-random, from P_SEED.
    integer seed0, seed1;
    initial begin RO0 = 1'b0; RO1 = 1'b0; seed0 = P_SEED; seed1 = P_SEED + 7919; end
    always @(EN) if (EN !== 1'b1) begin RO0 = 1'b0; RO1 = 1'b0; end
    always begin
        wait (EN === 1'b1);
        #(P_PERIOD0_PS / 2.0 + $dist_normal(seed0, 0, 1000000) * 1.0e-9 * P_JITTER0_FS * 0.7071);
        if (EN === 1'b1) RO0 = ~RO0;
    end
    always begin
        wait (EN === 1'b1);
        #(P_PERIOD1_PS / 2.0 + $dist_normal(seed1, 0, 1000000) * 1.0e-9 * P_JITTER1_FS * 0.7071);
        if (EN === 1'b1) RO1 = ~RO1;
    end""", ("RO0", "RO1"))
    if macro == "dco":
        rows = d["conditions"]["tt"]["rows"]
        t0 = rows[0]["ring_period_ps"]
        dt = (rows[-1]["ring_period_ps"] - t0) / (rows[-1]["code"] - rows[0]["code"])
        return (f"    parameter real P_RING_PS = {t0:.3f},    // the ring's period at CODE 0, typical\n"
                f"    parameter real P_STEP_PS = {dt:.4f},    // more for each step of CODE\n"
                f"    parameter integer P_DIVIDE = {d['divide']}",
                """    // CLK's period is P_DIVIDE x (P_RING_PS + P_STEP_PS x code). CODE is taken in when CLK
    // falls, so it comes from flip-flops on CLK's rising edge and has half a period to arrive.
    reg [""" + str(ring.DCO_BITS - 1) + """:0] code;
    initial begin CLK = 1'b0; code = 0; end
    always @(EN) if (EN !== 1'b1) begin CLK = 1'b0; code = 0; end
    always begin
        wait (EN === 1'b1);
        #(P_DIVIDE * (P_RING_PS + P_STEP_PS * code) / 2.0);
        if (EN === 1'b1) begin
            CLK = ~CLK;
            if (CLK === 1'b0) code = CODE;
        end
    end""", ("CLK",))
    if macro == "por":
        rows = [r for r in d["level"]["rows"] if r["corner"] == "tt" and r["temp"] == 25][0]
        return (f"    parameter real P_HOLD_PS = {d['hold_us']['tt'] * 1e6:.0f}    // typical; the level is {rows['rising_v']:.2f} V, which a logic model cannot show",
                """    // POR_N rises P_HOLD_PS after the start of a simulation (the supply is taken as there),
    // and with USE_POWER_PINS falls when VDD is not 1 and rises again P_HOLD_PS after it is.
    initial POR_N = 1'b0;
`ifdef USE_POWER_PINS
    always @(VDD) if (VDD !== 1'b1) POR_N = 1'b0;
    always begin
        wait (VDD === 1'b1 && POR_N === 1'b0);
        #(P_HOLD_PS);
        if (VDD === 1'b1) POR_N = 1'b1;
    end
`else
    initial #(P_HOLD_PS) POR_N = 1'b1;
`endif""", ("POR_N",))
    bits = d["bits"]
    return (f'    parameter P_INIT = "",              // a $readmemb file of the bits, one a line\n'
            f"    parameter integer P_BLOW_CLKS = 200  // clocks PROG must be held: 5 us at 40 MHz",
            f"""    // SENSE high at a clock edge: BIT is fuse ADDR after that edge. PROG high for P_BLOW_CLKS
    // edges in a row with one ADDR and VQPS high: that fuse is blown, for good. A fuse cannot
    // be made whole again. +fuses=<file> loads the bits; +fuse_weak=<n> makes fuse n read
    // 0 after it is programmed, to test what a design does when a fuse fails to blow.
    reg [{bits - 1}:0] fuses;
    reg [{bits - 1}:0] image [0:0];
    reg [1023:0] file;
    integer weak_at, held;
    reg [6:0] last;
    initial begin
        fuses = 0; held = 0; weak_at = -1; BIT = 1'b0; last = 0;
        if (P_INIT != "") begin $readmemb(P_INIT, image); fuses = image[0]; end
        if ($value$plusargs("fuses=%s", file)) begin $readmemb(file, image); fuses = image[0]; end
        if (!$value$plusargs("fuse_weak=%d", weak_at)) weak_at = -1;
    end
    always @(posedge CLK) begin
        if (SENSE) BIT <= fuses[ADDR];
        if (PROG && VQPS === 1'b1 && (held == 0 || ADDR == last)) begin
            held = held + 1;
            if (held >= P_BLOW_CLKS && ADDR != weak_at) fuses[ADDR] = 1'b1;
        end else held = 0;
        last <= ADDR;
    end""", ("BIT",))


def verilog(macro, m):
    n = name(macro)
    params, body, reg = behaviour(macro, m)
    head = f"// {n}: {m['about']}.\n// sub10 {B.NODE}, a predictive process that no fab makes. A model of what the circuit does,\n// with the typical corner's numbers from its simulation (macros/).\n"
    model = f"{head}`timescale 1ps/1fs\nmodule {n} #(\n{params}\n) (\n{port_list(m, reg)}\n);\n{body}\nendmodule\n"
    bb = f"// {n}: blackbox for synthesis (see {n}.v for its behaviour).\n(* blackbox *)\nmodule {n} (\n{port_list(m)}\n);\nendmodule\n"
    return model, bb


# ---- Liberty


def liberty(macro, m, corner):
    cells, flop = cells_lib(corner)
    need = [(x, pin) for rows in m["cap"].values() for x, pin, _ in rows]
    if any(c not in cells for c in m["net"].cells) or any(pin not in cells[x]["cap"] for x, pin in need):
        return None             # this corner's cell library is not whole yet
    c = B.common.corner(B.NODE, corner)
    n, t, (w, h) = name(macro), tag(corner), size(m)
    leak = sum(cells[x]["leakage"] * k for x, k in m["net"].cells.items()) + m.get("extra_leak_nw", {}).get(corner, 0.0)
    lib = f"{n}__{t}"
    supply = ['      related_power_pin : "VDD" ;', '      related_ground_pin : "VSS" ;']
    out = [f"/* {n}: {m['about']}.", f"   sub10 {B.NODE}, a predictive process that no fab makes. {m['note'][corner]}.",
           "   From the macro's simulation (macros/); no layout stands behind the area. */",
           f"library ({lib}) {{", "  delay_model : table_lookup ;", "  technology (cmos) ;", '  time_unit : "1ns" ;',
           '  voltage_unit : "1V" ;', '  current_unit : "1mA" ;', '  pulling_resistance_unit : "1kohm" ;',
           '  leakage_power_unit : "1nW" ;', "  capacitive_load_unit (1, pf) ;", "  nom_process : 1 ;",
           f"  nom_voltage : {c['vdd']} ;", f"  nom_temperature : {c['temp']} ;", f"  voltage_map (VDD, {c['vdd']}) ;",
           "  voltage_map (VSS, 0) ;", "  input_threshold_pct_rise : 50 ;", "  input_threshold_pct_fall : 50 ;",
           "  output_threshold_pct_rise : 50 ;", "  output_threshold_pct_fall : 50 ;", "  slew_lower_threshold_pct_rise : 20 ;",
           "  slew_lower_threshold_pct_fall : 20 ;", "  slew_upper_threshold_pct_rise : 80 ;", "  slew_upper_threshold_pct_fall : 80 ;",
           "  slew_derate_from_library : 1 ;", f"  operating_conditions ({t}) {{", "    process : 1 ;", f"    voltage : {c['vdd']} ;",
           f"    temperature : {c['temp']} ;", "    tree_type : balanced_tree ;", "  }", f"  default_operating_conditions : {t} ;"]
    for width in sorted({wd for _, _, wd in m["pins"] if wd}):
        out += [f"  type (bus_{width}) {{", "    base_type : array ;", "    data_type : bit ;", f"    bit_width : {width} ;",
                f"    bit_from : {width - 1} ;", "    bit_to : 0 ;", "    downto : true ;", "  }"]
    out += [f"  cell ({n}) {{", f"    area : {w * h / 1e6:.3f} ;", "    interface_timing : true ;", "    dont_use : true ;",
            "    dont_touch : true ;", f"    cell_leakage_power : {leak:.4f} ;",
            "    pg_pin (VDD) { voltage_name : VDD ; pg_type : primary_power ; }",
            "    pg_pin (VSS) { voltage_name : VSS ; pg_type : primary_ground ; }"]
    clocked = m.get("clocked") and flop
    for p, kind, width in m["pins"]:
        head = [f"    bus ({p}) {{", f"      bus_type : bus_{width} ;"] if width else [f"    pin ({p}) {{"]
        if kind == "supply":
            out += head + ["      direction : input ;", "      capacitance : 0 ;",
                           "      /* the fuse supply, 1.8 V only while programming, else ground: a wide wire, not a signal */", "    }"]
        elif kind == "input":
            cap = sum(cells[x]["cap"][pin] * k for x, pin, k in m["cap"][p])
            out += head + ["      direction : input ;", f"      capacitance : {cap:.6f} ;"] + supply
            if clocked and p == "CLK":
                out += ["      clock : true ;"]
            elif clocked:
                for kind_t in ("setup", "hold"):
                    out += ["      timing () {", '        related_pin : "CLK" ;', f"        timing_type : {kind_t}_rising ;",
                            f'        rise_constraint (scalar) {{ values ("{flop[kind_t]:.6f}") ; }}',
                            f'        fall_constraint (scalar) {{ values ("{flop[kind_t]:.6f}") ; }}', "      }"]
            out += ["    }"]
        else:
            out += head + ["      direction : output ;", f"      max_capacitance : {32 * cells['INV_X1']['cap']['A']:.6f} ;"] + supply
            if clocked:
                out += ["      timing () {", '        related_pin : "CLK" ;', "        timing_type : rising_edge ;",
                        "        timing_sense : non_unate ;"]
                for edge in ("rise", "fall"):
                    out += [f'        cell_{edge} (scalar) {{ values ("{2 * flop["delay"]:.6f}") ; }}',
                            f'        {edge}_transition (scalar) {{ values ("{flop.get(edge, flop["delay"]):.6f}") ; }}']
                out += ["      }"]
            out += ["    }"]
    return lib, "\n".join(out + ["  }", "}", ""])


def main():
    for d in ("lef", "gds", "verilog", "lib"):
        (OUT / d).mkdir(parents=True, exist_ok=True)
    table = {}
    for macro, m in macros().items():
        n = name(macro)
        (OUT / "lef" / f"{n}.lef").write_text(lef(macro, m))
        gds(macro, m, OUT / "gds" / f"{n}.gds")
        model, bb = verilog(macro, m)
        (OUT / "verilog" / f"{n}.v").write_text(model)
        (OUT / "verilog" / f"{n}_blackbox.v").write_text(bb)
        libs = []
        for corner in B.CORNERS:
            got = liberty(macro, m, corner)
            if got:
                (OUT / "lib" / f"{got[0]}.lib").write_text(got[1])
                libs.append(corner)
        w, h = size(m)
        table[n] = {"width_um": w / 1000, "height_um": h / 1000, "area_um2": w * h / 1e6, "cells": dict(m["net"].cells),
                    "devices": m["net"].devices(), "corners": libs, "about": m["about"]}
        print(f"{n}: {um(w)} x {um(h)} um, Liberty for {', '.join(libs) or 'no corner'}")
    (OUT / "macros.json").write_text(json.dumps(table, indent=1) + "\n")


if __name__ == "__main__":
    main()
