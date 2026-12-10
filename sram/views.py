"""The two-port memory's views for a design flow, under
pdk_<node>/libs.ref/sub10_<node>_sram/: a LEF abstract, a GDS of the same
abstraction (outline, pins, supply lines), a Verilog model and blackbox, and
Liberty from sram/dual.py's numbers.

    python3 -m sram.views        (needs klayout's Python module for the GDS)

The macro is sub10_<node>_sram_1rw1r_512x32: 512 words of 32 bits, two ports
on one clock.

  Port 0 reads and writes. On CLK's rising edge with EN0 high: WE0 high
  writes DIN0 to A0, a byte at a time where WM0's bit is high; WE0 low reads
  A0 onto DOUT0, which holds until the next read.

  Port 1 only reads. On CLK's rising edge with EN1 high it reads A1 onto
  DOUT1, which holds until the next read.

Its size and its pins' places are the 22 nm macro's (sram/ptm22_pins_*.json),
shrunk with the bit cell as its wires are (sram/wires.py) and put on this
node's grid: the size on the placement site, each pin on a routing track of
its layer. Port 0's pins are on the bottom edge and port 1's on the top, the
control and address pins on M2 and the data pins on M4.

One supply, VDD and VSS: an M5 line each across the macro at its bottom edge
and again at its top, as the 22 nm macro has them, for a power grid's M6
lines to cross. Inside, the macro uses M1 to M5 (M5 holds the word lines'
straps and the lines along the array), so those are closed to routing but
for the strips at the bottom and top edges where the pins are.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from common import assumptions  # noqa: E402

NODE = "7nm"
ROWS, COLS = 128, 128
WORDS, BITS, MASKS, AB = 512, 32, 4, 9
NAME = f"sub10_{NODE}_sram_1rw1r_{WORDS}x{BITS}"
CORNER = "tt_0p65v_25c"
OUT = ROOT / f"pdk_{NODE}" / "libs.ref" / f"sub10_{NODE}_sram"
BUSES = ("DOUT0", "DOUT1", "DIN0", "WM0", "A0", "A1")

# nm. The site, the tracks (offset, pitch, width) and the pins' lengths.
SITE = (38.0, 162.0)
TRACK = {"M2": (19.0, 38.0, 19.0), "M4": (27.0, 54.0, 27.0), "M5": (0.0, 54.0, 27.0)}
PIN_LEN = {"M2": 108.0, "M4": 216.0}
EDGE = 270.0                    # the strips at the bottom and top edges left open for the pins
CELL22, CELL = (1398.0, 256.0), (351.0, 76.0)
SUPPLY_W = 108.0                # an M5 supply line's width
SUPPLY_AT = {"VSS": 7, "VDD": 11}   # its M5 track, counted from the bottom edge and from the top


def geometry():
    """(w, h), {pin: (layer, [x0, y0, x1, y1], direction)}, {supply: [rects]} in nm."""
    p = json.loads((HERE / f"ptm22_pins_{ROWS}x{COLS}.json").read_text())
    bx0, by0, bx1, by1 = p["box"]
    sx, sy = CELL[0] / CELL22[0], CELL[1] / CELL22[1]
    w = round((bx1 - bx0) * sx / SITE[0]) * SITE[0]
    h = round((by1 - by0) * sy / SITE[1]) * SITE[1]
    pins, used = {}, set()
    for n, v in sorted(p["signal"].items(), key=lambda kv: kv[1]["rect"][0]):
        m = re.fullmatch(r"([A-Z]+[01])_(\d+)", n)
        name = f"{m.group(1)}[{m.group(2)}]" if m and m.group(1) in BUSES else n
        layer = v["layer"]
        off, pitch, width = TRACK[layer]
        bottom = v["rect"][1] - by0 < by1 - v["rect"][3]
        k = round(((v["rect"][0] + v["rect"][2]) / 2 - bx0) * sx / pitch - off / pitch)
        while (layer, bottom, k) in used:
            k += 1
        used.add((layer, bottom, k))
        x = off + pitch * k
        y0, y1 = (0.0, PIN_LEN[layer]) if bottom else (h - PIN_LEN[layer], h)
        pins[name] = (layer, [x - width / 2, y0, x + width / 2, y1], v["dir"])
    pitch = TRACK["M5"][1]
    supplies = {}
    for n, k in SUPPLY_AT.items():
        supplies[n] = [[pitch, y - SUPPLY_W / 2, w - pitch, y + SUPPLY_W / 2] for y in (pitch * k, h - pitch * k)]
    return (w, h), pins, supplies


def um(nm):
    return f"{nm / 1000:.5f}".rstrip("0").rstrip(".")


def key(n):
    base, _, idx = n.partition("[")
    return (base, int(idx[:-1]) if idx else -1)


def lef():
    (w, h), pins, supplies = geometry()
    out = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "", f"MACRO {NAME}", "  CLASS BLOCK ;",
           f"  FOREIGN {NAME} 0 0 ;", "  ORIGIN 0 0 ;", f"  SIZE {um(w)} BY {um(h)} ;", "  SYMMETRY X Y ;"]

    def pin(n, layer, rects, direction, use):
        port = [f"      LAYER {layer} ;"] + [f"        RECT {' '.join(um(v) for v in r)} ;" for r in rects]
        return [f"  PIN {n}", f"    DIRECTION {direction} ;", f"    USE {use} ;", "    PORT"] + port + ["    END", f"  END {n}"]

    for n in sorted(pins, key=key):
        layer, rect, direction = pins[n]
        out += pin(n, layer, [rect], direction.upper(), "CLOCK" if n == "CLK" else "SIGNAL")
    for n, rects in supplies.items():
        out += pin(n, "M5", rects, "INOUT", "GROUND" if n == "VSS" else "POWER")
    out.append("  OBS")
    inner = TRACK["M5"][1] * (max(SUPPLY_AT.values()) + 2)   # M5: inside the supply lines
    for layer in ("M1", "M2", "M3", "M4", "M5"):
        e = inner if layer == "M5" else EDGE
        out += [f"    LAYER {layer} ;", f"      RECT 0 {um(e)} {um(w)} {um(h - e)} ;"]
    out += ["  END", f"END {NAME}", "", "END LIBRARY", ""]
    return "\n".join(out)


def gds(path):
    """The abstraction as a layout: the outline, each pin and supply line drawn and named."""
    import klayout.db as db
    a = assumptions()["pdk"]
    num, dbu = a["gds"], 1.0 / a["database_microns"]
    (w, h), pins, supplies = geometry()
    ly = db.Layout()
    ly.dbu = dbu
    top = ly.create_cell(NAME)

    def box(r):
        return db.Box(*(round(v / 1000 / dbu) for v in r))

    top.shapes(ly.layer(num["BOUNDARY"], 0)).insert(box([0, 0, w, h]))
    shapes = [(n, layer, rect) for n, (layer, rect, _) in pins.items()] + [(n, "M5", r) for n, rs in supplies.items() for r in rs]
    for n, layer, r in shapes:
        b = box(r)
        for datatype in (0, 2):
            top.shapes(ly.layer(num[layer], datatype)).insert(b)
        top.shapes(ly.layer(num[layer], 1)).insert(db.Text(n, db.Trans(b.center().x, b.center().y)))
    ly.write(str(path))


def ports(reg):
    out = "reg " if reg else ""
    return f"""`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input CLK,
    input EN0,
    input WE0,
    input [{MASKS - 1}:0] WM0,
    input [{AB - 1}:0] A0,
    input [{BITS - 1}:0] DIN0,
    output {out}[{BITS - 1}:0] DOUT0,
    input EN1,
    input [{AB - 1}:0] A1,
    output {out}[{BITS - 1}:0] DOUT1"""


def verilog():
    per = BITS // MASKS
    up = HERE / NODE / "powerup.json"
    if not up.exists():
        raise SystemExit(f"{up} is missing: run python3 -m sram.powerup")
    up = json.loads(up.read_text())
    case, up = up["cases"][f"{up['model']['cell']}_{up['model']['ramp']}"], up["model"]
    offset_uv, noise_uv, bias_uv = (round(up[k] * 1000) for k in ("offset_sigma_mv", "noise_mv", "offset_mean_mv"))
    if abs(case["mean_mv"]) < 2 * case["mean_error_mv"]:
        bias_uv = 0     # no pull to a side beyond what the sample's size leaves open
    model = f"""// {NAME}: {WORDS} words x {BITS} bits, two ports on one clock, on sub10 {NODE} (a
// predictive process: no fab makes it).
// Port 0 reads and writes: on CLK's rising edge with EN0 high, WE0 high
// writes DIN0 to A0 where WM0 is high (WM0[m]: bits {per}m+{per - 1} to {per}m), WE0 low reads
// A0 onto DOUT0. DOUT0 holds between reads; after a write it is undefined
// until the next read (the sense amplifier fires on every access).
// Port 1 reads: on CLK's rising edge with EN1 high it reads A1 onto DOUT1,
// which holds between reads. Both ports work in the same cycle; a read by
// port 1 of the word port 0 is writing in that cycle is undefined.
//
// Power-up. The memory comes up undefined (x), or, with +puf_seed=S on the
// simulator's command line, as the silicon would: each cell falls to the side
// its transistors' random mismatch favours, so a chip has its own pattern (a
// PUF), and thermal noise decides the nearly balanced cells anew at every
// power-up (random bits). The numbers are from sram/powerup.py.
//   +puf_seed=S       the chip: the same S gives the same cells every time, and
//                     every instance of the macro in the design has its own
//   +puf_noise_mv=N   the noise's standard deviation (default {noise_uv / 1000:g} mV at 25 C;
//                     more for a cold chip or a low supply, 0 for none)
//   +puf_power_up=K   which power-up this run is, so that runs differ in noise
// power_up is also a task: a test bench calls it (through the instance's path)
// to switch the supply off and on within a run. A reset of the chip is not a
// power-up, and leaves the memory as it is.
`timescale 1ns / 1ps
module {NAME} (
{ports(True)}
);
  parameter OFFSET_UV = {offset_uv};   // the cells' offsets' spread, uV
  parameter BIAS_UV = {bias_uv};       // their mean, uV (0: the cell's two halves are equal)
  parameter NOISE_UV = {noise_uv};     // thermal noise at a storage node, sqrt(kT / C), uV
  reg [{BITS - 1}:0] mem [0:{WORDS - 1}];
  integer m;
  reg [{BITS - 1}:0] word;

  integer puf_seed, puf_noise_uv, puf_chip, puf_cell, puf_draw, puf_w, puf_b, puf_v;
  reg puf_on;
  reg [8 * 256 - 1:0] puf_path;
  task power_up;
    begin
      puf_cell = puf_chip;   // the cells' offsets: the same draws at every power-up
      for (puf_w = 0; puf_w < {WORDS}; puf_w = puf_w + 1) begin
        for (puf_b = 0; puf_b < {BITS}; puf_b = puf_b + 1) begin
          puf_v = $dist_normal(puf_cell, BIAS_UV, OFFSET_UV);
          if (puf_noise_uv > 0) puf_v = puf_v + $dist_normal(puf_draw, 0, puf_noise_uv);
          word[puf_b] = puf_on ? (puf_v > 0) : 1'bx;
        end
        mem[puf_w] = word;
      end
      DOUT0 = {{{BITS}{{1'bx}}}};
      DOUT1 = {{{BITS}{{1'bx}}}};
    end
  endtask
  initial begin
    puf_on = 0;
    puf_seed = 0;
    if ($value$plusargs("puf_seed=%d", puf_seed)) puf_on = 1;
    puf_noise_uv = NOISE_UV;
    if ($value$plusargs("puf_noise_mv=%d", puf_v)) puf_noise_uv = puf_v * 1000;
    $sformat(puf_path, "%m");
    puf_chip = puf_seed * 1000003 + 12345;
    for (puf_w = 0; puf_w < 256; puf_w = puf_w + 1) puf_chip = puf_chip * 33 + puf_path[8 * puf_w +: 8];
    puf_draw = 0;
    if ($value$plusargs("puf_power_up=%d", puf_draw)) puf_draw = puf_draw * 7919;
    puf_draw = puf_draw + puf_chip * 31 + 1;
    power_up;
  end

  always @(posedge CLK) begin
    if (EN0) begin
      if (WE0) begin
        word = mem[A0];
        for (m = 0; m < {MASKS}; m = m + 1)
          if (WM0[m]) word[{per} * m +: {per}] = DIN0[{per} * m +: {per}];
        mem[A0] <= word;
        DOUT0 <= {{{BITS}{{1'bx}}}};
      end else begin
        DOUT0 <= mem[A0];
      end
    end
    if (EN1) begin
      if (EN0 && WE0 && A0 == A1) DOUT1 <= {{{BITS}{{1'bx}}}};
      else DOUT1 <= mem[A1];
    end
  end
endmodule
"""
    blackbox = f"""// {NAME}: blackbox for synthesis (see {NAME}.v for its behaviour).
(* blackbox *)
module {NAME} (
{ports(False)}
);
endmodule
"""
    return model, blackbox


def liberty(ch, corner="tt"):
    import common
    CORNER, temp = common.corner_tag(NODE, corner), common.corner(NODE, corner)["temp"]
    """Liberty from sram/dual.py's numbers. Times in ns, capacitance in pF, energy in pJ, leakage in nW."""
    (w, h), _, _ = geometry()
    vdd = ch["vdd"]

    def ns(ps):
        return f"{ps / 1000:.5f}"

    def values(rows):
        return ", ".join('"' + ", ".join(ns(x) for x in r) + '"' for r in rows)

    slews = ", ".join(ns(x) for x in ch["slews_ps"])
    loads = ", ".join(f"{x / 1000:.5f}" for x in ch["loads_ff"])

    def constraint(kind, d):
        out = ["      timing () {", '        related_pin : "CLK" ;', f"        timing_type : {kind}_rising ;"]
        for edge in ("rise", "fall"):
            out += [f"        {edge}_constraint (sram_constraint) {{", f"          values ({values(d[f'{kind}_{edge}_ps'])}) ;", "        }"]
        return out + ["      }"]

    def inputs(n, bus, d, cap):
        head = [f"    bus ({n}) {{", f"      bus_type : bus_{bus} ;"] if bus else [f"    pin ({n}) {{"]
        return head + ["      direction : input ;", f"      capacitance : {cap:.6f} ;", '      related_power_pin : "VDD" ;',
                       '      related_ground_pin : "VSS" ;'] + constraint("setup", d) + constraint("hold", d) + ["    }"]

    def output(n, d):
        out = [f"    bus ({n}) {{", f"      bus_type : bus_{BITS} ;", "      direction : output ;",
               f"      max_capacitance : {ch['loads_ff'][-1] / 1000:.5f} ;", '      related_power_pin : "VDD" ;',
               '      related_ground_pin : "VSS" ;', "      timing () {", '        related_pin : "CLK" ;',
               "        timing_type : rising_edge ;", "        timing_sense : non_unate ;"]
        for edge in ("rise", "fall"):
            out += [f"        cell_{edge} (sram_delay) {{", f"          values ({values(d[edge]['delay_ps'])}) ;", "        }",
                    f"        {edge}_transition (sram_delay) {{", f"          values ({values(d[edge]['transition_ps'])}) ;", "        }"]
        return out + ["      }", "    }"]

    def power(when, fj):
        return ["      internal_power () {", f'        when : "{when}" ;', f'        rise_power (scalar) {{ values ("{fj / 1000:.4f}") ; }}',
                '        fall_power (scalar) { values ("0") ; }', "      }"]

    e, cap = ch["energy_fj"], ch["cap_pf"]
    lib = f"{NAME}__{CORNER}"
    out = [f"/* {NAME}: {WORDS} words x {BITS} bits, a read/write port and a read port on one clock; sub10 {NODE}, a",
           "   predictive process that no fab makes. The 22 nm macro's circuits (ptm22-pdk) on this node's transistors",
           "   and wires, the whole macro simulated (sram/dual.py). No layout: the wires are the 22 nm layout's, scaled.",
           f"   Leakage: {ch['leakage_parts_nw']} nW. */",
           f"library ({lib}) {{", "  delay_model : table_lookup ;", "  technology (cmos) ;", '  time_unit : "1ns" ;',
           '  voltage_unit : "1V" ;', '  current_unit : "1mA" ;', '  pulling_resistance_unit : "1kohm" ;',
           '  leakage_power_unit : "1nW" ;', "  capacitive_load_unit (1, pf) ;", "  nom_process : 1 ;",
           f"  nom_voltage : {vdd} ;", f"  nom_temperature : {temp} ;", f"  voltage_map (VDD, {vdd}) ;", "  voltage_map (VSS, 0) ;",
           "  input_threshold_pct_rise : 50 ;", "  input_threshold_pct_fall : 50 ;", "  output_threshold_pct_rise : 50 ;",
           "  output_threshold_pct_fall : 50 ;", "  slew_lower_threshold_pct_rise : 20 ;", "  slew_lower_threshold_pct_fall : 20 ;",
           "  slew_upper_threshold_pct_rise : 80 ;", "  slew_upper_threshold_pct_fall : 80 ;", "  slew_derate_from_library : 1 ;",
           f"  operating_conditions ({CORNER}) {{", "    process : 1 ;", f"    voltage : {vdd} ;", f"    temperature : {temp} ;",
           "    tree_type : balanced_tree ;", "  }", f"  default_operating_conditions : {CORNER} ;",
           "  lu_table_template (sram_delay) {", "    variable_1 : input_net_transition ;",
           "    variable_2 : total_output_net_capacitance ;", f'    index_1 ("{slews}") ;', f'    index_2 ("{loads}") ;', "  }",
           "  lu_table_template (sram_constraint) {", "    variable_1 : constrained_pin_transition ;",
           "    variable_2 : related_pin_transition ;", f'    index_1 ("{slews}") ;', f'    index_2 ("{slews}") ;', "  }"]
    for n_bits in sorted({AB, BITS, MASKS}):
        out += [f"  type (bus_{n_bits}) {{", "    base_type : array ;", "    data_type : bit ;", f"    bit_width : {n_bits} ;",
                f"    bit_from : {n_bits - 1} ;", "    bit_to : 0 ;", "    downto : true ;", "  }"]
    out += [f"  cell ({NAME}) {{", f"    area : {w * h / 1e6:.3f} ;", "    interface_timing : true ;", "    dont_use : true ;",
            "    dont_touch : true ;", f"    cell_leakage_power : {ch['leakage_nw']:.1f} ;",
            "    pg_pin (VDD) { voltage_name : VDD ; pg_type : primary_power ; }",
            "    pg_pin (VSS) { voltage_name : VSS ; pg_type : primary_ground ; }",
            "    pin (CLK) {", "      direction : input ;", "      clock : true ;", f"      capacitance : {cap['CLK']:.6f} ;",
            '      related_power_pin : "VDD" ;', '      related_ground_pin : "VSS" ;',
            f"      min_period : {ns(ch['min_period_ps'])} ;", f"      min_pulse_width_high : {ns(ch['clk_min_high_ps'])} ;",
            f"      min_pulse_width_low : {ns(ch['clk_min_low_ps'])} ;"]
    out += power("EN0 & WE0 & !EN1", e["write0"]) + power("EN0 & !WE0 & !EN1", e["read0"]) + power("!EN0 & EN1", e["read1"])
    out += power("EN0 & WE0 & EN1", e["write0"] + e["read1"]) + power("EN0 & !WE0 & EN1", e["read0"] + e["read1"]) + ["    }"]
    c0, c1 = ch["port0"], ch["port1"]
    out += inputs("EN0", None, c0["addr"], cap["A0"]) + inputs("WE0", None, c0["addr"], cap["A0"])
    out += inputs("WM0", MASKS, c0["addr"], cap["WM0"]) + inputs("A0", AB, c0["addr"], cap["A0"])
    out += inputs("DIN0", BITS, c0["din"], cap["DIN0"]) + output("DOUT0", c0["dout"])
    out += inputs("EN1", None, c1["addr"], cap["A1"]) + inputs("A1", AB, c1["addr"], cap["A1"]) + output("DOUT1", c1["dout"])
    out += ["  }", "}", ""]
    return lib, "\n".join(out)


def main():
    for d in ("lef", "gds", "verilog", "lib"):
        (OUT / d).mkdir(parents=True, exist_ok=True)
    (OUT / "lef" / f"{NAME}.lef").write_text(lef())
    gds(OUT / "gds" / f"{NAME}.gds")
    model, bb = verilog()
    (OUT / "verilog" / f"{NAME}.v").write_text(model)
    (OUT / "verilog" / f"{NAME}_blackbox.v").write_text(bb)
    made = ["lef", "gds", "verilog"]
    for corner in ("tt", "ss", "ff"):
        ch = ROOT / "build" / "sram" / NODE / f"char_{ROWS}x{COLS}_{corner}.json"
        if ch.exists():
            lib, text = liberty(json.loads(ch.read_text()), corner)
            (OUT / "lib" / f"{lib}.lib").write_text(text)
            made.append(f"lib {corner}")
    (w, h), pins, supplies = geometry()
    print(f"{NAME}: {um(w)} x {um(h)} um, {len(pins)} pins, {sum(len(r) for r in supplies.values())} supply lines; {', '.join(made)} in {OUT}")


if __name__ == "__main__":
    main()
