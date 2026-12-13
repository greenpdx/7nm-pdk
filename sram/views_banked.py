"""The banked macros' views for a design flow, beside the others under pdk_<node>/libs.ref/sub10_<node>_sram/:

    python3 -m sram.views_banked [banks ...]      (2 and 4 by default; needs klayout's Python module)

The macros are sub10_<node>_sram_1rw1r_1024x32n (2 banks) and sub10_<node>_sram_1rw1r_2048x32n (4 banks):
banks of the native 512 x 32 macro side by side (sram/banked.py), the same pins by name as it, with one
address bit more for 2 banks and two more for 4, A0[9] (A0[10]) and A1[9] (A1[10]) picking the bank.

- GDS: the whole layout, every transistor and wire, its top cell at 0, 0, the pins' labels in brackets.
- LEF: as the native macro's (sram/views_native.py): the outline a whole number of placement sites; the
  control and address pins on M2 at the bottom (port 0) and top (port 1) edges, the data pins on M3 at the
  left (port 0) and right (port 1) edges, each on a routing track of its layer; the supplies the M5 stripes
  across the whole macro, every one a pin. M1 to M4 are closed but for the strips along the edges where the
  pins are, in which only what is drawn there is closed. Unlike the native macro, a banked one draws on M5
  and M6 too (the data lines over the banks on M6, through M5 pads): those shapes are closed, as drawn,
  so a grid's M6 crosses between them.
- Verilog: the native macro's model with this many words and address bits.
- Liberty: from build/sram/native/char_banked_<banks>_<corner>.json (sram/char_banked.py), for each corner it is there.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from sram import cell as C  # noqa: E402
from sram import views as V  # noqa: E402
from sram import views_native as VN  # noqa: E402

STRIP = VN.STRIP


def build(banks):
    from sram import banked as BD
    return BD.Banked(banks).build()


def geometry(m):
    """(w, h), {pin: (layer, [x0, y0, x1, y1], direction)}, {supply: [rects]} in nm, the outline's lower left at 0, 0."""
    x0, y0, x1, y1 = m.outline()
    pins, supplies = {}, {}
    for net, shapes in m.pins.items():
        for layer, r in shapes:
            rect = [r[0] - x0, r[1] - y0, r[2] - x0, r[3] - y0]
            if net in ("VDD", "VSS"):
                assert layer == "M5", (net, layer)
                supplies.setdefault(net, []).append(rect)
            else:
                assert net not in pins, net
                pins[VN.bus(net)] = (layer, rect, "output" if net.startswith("DOUT") else "input")
    for rs in supplies.values():
        rs.sort(key=lambda r: r[1])
    return (x1 - x0, y1 - y0), pins, supplies


def gds(m, path):
    """The whole layout, its outline at 0, 0, the pins' labels in their brackets."""
    import klayout.db as db
    src = C.OUT / f"{m.name}.gds"
    if not src.exists():
        m.gds()
    ly = db.Layout()
    ly.read(str(src))
    top = ly.cell(m.name)
    x0, y0, _, _ = m.outline()
    top.transform(db.Trans(-C.nm(x0), -C.nm(y0)))
    for layer in ("M2", "M3"):
        shapes = top.shapes(ly.layer(C.GDS[layer], 1))
        for s in list(shapes.each()):
            if s.is_text() and VN.bus(s.text_string) != s.text_string:
                t = s.text
                t.string = VN.bus(s.text_string)
                s.text = t
    opt = db.SaveLayoutOptions()
    opt.write_timestamps = False
    ly.write(str(path), opt)
    return path


def obstructions(m, gds_path, w, h, pins, supplies):
    """{layer: [rects]}: M1 and M4 closed; M2 and M3 closed but in the strips along the edges, where only
    what is drawn is closed; on M5 what is drawn but the supply pins, on M6 what is drawn (merged, each
    piece as its bounding box)."""
    import klayout.db as db
    ly = db.Layout()
    ly.read(str(gds_path))
    top = ly.cell(m.name)
    dbu = ly.dbu * 1000

    def drawn(layer):
        return db.Region(top.begin_shapes_rec(ly.layer(C.GDS[layer], 0))).merged()

    def box(r):
        return db.Box(*(round(v / dbu) for v in r))

    def rects(region):
        return [[b.left * dbu, b.bottom * dbu, b.right * dbu, b.top * dbu] for b in (p.bbox() for p in region.merged().each())]

    out = {"M1": [[0, 0, w, h]], "M4": [[0, 0, w, h]]}
    for layer, strips, inner in (("M2", [(0, 0, w, STRIP), (0, h - STRIP, w, h)], [0, STRIP, w, h - STRIP]),
                                 ("M3", [(0, 0, STRIP, h), (w - STRIP, 0, w, h)], [STRIP, 0, w - STRIP, h])):
        region, pin_region = drawn(layer), db.Region()
        for n, (pl, r, _) in pins.items():
            if pl == layer:
                pin_region.insert(box(r))
        out[layer] = [inner]
        for s in strips:
            out[layer] += rects((region & db.Region(box(s))) - pin_region)
    supply = db.Region()
    for rs in supplies.values():
        for r in rs:
            supply.insert(box(r))
    out["M5"] = rects(drawn("M5") - supply)
    out["M6"] = rects(drawn("M6"))
    return {k: v for k, v in out.items() if v}


def lef(m, gds_path):
    (w, h), pins, supplies = geometry(m)
    um, name = V.um, m.name
    out = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "", f"MACRO {name}", "  CLASS BLOCK ;",
           f"  FOREIGN {name} 0 0 ;", "  ORIGIN 0 0 ;", f"  SIZE {um(w)} BY {um(h)} ;", "  SYMMETRY X Y ;"]

    def pin(n, layer, rects, direction, use):
        port = [f"      LAYER {layer} ;"] + [f"        RECT {' '.join(um(v) for v in r)} ;" for r in rects]
        return [f"  PIN {n}", f"    DIRECTION {direction} ;", f"    USE {use} ;", "    PORT"] + port + ["    END", f"  END {n}"]

    for n in sorted(pins, key=V.key):
        layer, rect, direction = pins[n]
        out += pin(n, layer, [rect], direction.upper(), "CLOCK" if n == "CLK" else "SIGNAL")
    for n in ("VDD", "VSS"):
        out += pin(n, "M5", supplies[n], "INOUT", "GROUND" if n == "VSS" else "POWER")
    out.append("  OBS")
    for layer, rects in obstructions(m, gds_path, w, h, pins, supplies).items():
        out += [f"    LAYER {layer} ;"] + [f"      RECT {' '.join(um(v) for v in r)} ;" for r in rects]
    out += ["  END", f"END {name}", "", "END LIBRARY", ""]
    return "\n".join(out)


def verilog(m):
    """The native macro's model with this macro's words and address bits."""
    saved = VN.NAME, V.WORDS, V.AB
    VN.NAME, V.WORDS, V.AB = m.name, m.words, V.AB + m.nb
    try:
        model, bb = VN.verilog()
    finally:
        VN.NAME, V.WORDS, V.AB = saved
    return model, bb


def liberty(m, ch, corner):
    """Liberty from sram/char_banked.py's numbers, as sram/views.py writes the native macro's. Times in ns,
    capacitance in pF, energy in pJ, leakage in nW. A bus's timing is the worst of its bits' (an address's
    bank bits go through the bank control, the others to the banks)."""
    import common
    tag, temp = common.corner_tag(V.NODE, corner), common.corner(V.NODE, corner)["temp"]
    (w, h), _, _ = geometry(m)
    vdd, name, ab, bits, masks = ch["vdd"], m.name, m.na + m.nb, V.BITS, V.MASKS

    def ns(ps):
        return f"{ps / 1000:.5f}"

    def values(rows):
        return ", ".join('"' + ", ".join(ns(x) for x in r) + '"' for r in rows)

    slews = ", ".join(ns(x) for x in ch["slews_ps"])
    loads = ", ".join(f"{x / 1000:.5f}" for x in ch["loads_ff"])

    def constraint(kind, d):
        o = ["      timing () {", '        related_pin : "CLK" ;', f"        timing_type : {kind}_rising ;"]
        for edge in ("rise", "fall"):
            o += [f"        {edge}_constraint (sram_constraint) {{", f"          values ({values(d[f'{kind}_{edge}_ps'])}) ;", "        }"]
        return o + ["      }"]

    def inputs(n, bus, d, cap):
        head = [f"    bus ({n}) {{", f"      bus_type : bus_{bus} ;"] if bus else [f"    pin ({n}) {{"]
        return head + ["      direction : input ;", f"      capacitance : {cap:.6f} ;", '      related_power_pin : "VDD" ;',
                       '      related_ground_pin : "VSS" ;'] + constraint("setup", d) + constraint("hold", d) + ["    }"]

    def output(n, d):
        o = [f"    bus ({n}) {{", f"      bus_type : bus_{bits} ;", "      direction : output ;",
             f"      max_capacitance : {ch['loads_ff'][-1] / 1000:.5f} ;", '      related_power_pin : "VDD" ;',
             '      related_ground_pin : "VSS" ;', "      timing () {", '        related_pin : "CLK" ;',
             "        timing_type : rising_edge ;", "        timing_sense : non_unate ;"]
        for edge in ("rise", "fall"):
            o += [f"        cell_{edge} (sram_delay) {{", f"          values ({values(d[edge]['delay_ps'])}) ;", "        }",
                  f"        {edge}_transition (sram_delay) {{", f"          values ({values(d[edge]['transition_ps'])}) ;", "        }"]
        return o + ["      }", "    }"]

    def power(when, fj):
        return ["      internal_power () {", f'        when : "{when}" ;', f'        rise_power (scalar) {{ values ("{fj / 1000:.4f}") ; }}',
                '        fall_power (scalar) { values ("0") ; }', "      }"]

    e, cap, lp = ch["energy_fj"], ch["cap_pf"], ch["leakage_parts_nw"]
    lib = f"{name}__{tag}"
    o = [f"/* {name}: {m.words} words x {bits} bits, a read/write port and a read port on one clock; sub10 {V.NODE}, a",
         "   predictive process that no fab makes. "
         f"{m.banks} banks of the native 512 x 32 macro, its address bits {m.na} and up picking the bank.",
         "   The bank's numbers from its own characterization (sram/native.py: its circuits on this node's transistors,",
         "   its wires extracted from its layout); what banking adds (the bank control, the output muxes, the wires",
         "   between them and the banks, the idle banks' clock) simulated on the extracted blocks and the banked",
         "   layout's measured wires (sram/char_banked.py). A bus's timing is the worst of its bits'.",
         f"   Leakage: {lp} nW. */",
         f"library ({lib}) {{", "  delay_model : table_lookup ;", "  technology (cmos) ;", '  time_unit : "1ns" ;',
         '  voltage_unit : "1V" ;', '  current_unit : "1mA" ;', '  pulling_resistance_unit : "1kohm" ;',
         '  leakage_power_unit : "1nW" ;', "  capacitive_load_unit (1, pf) ;", "  nom_process : 1 ;",
         f"  nom_voltage : {vdd} ;", f"  nom_temperature : {temp} ;", f"  voltage_map (VDD, {vdd}) ;", "  voltage_map (VSS, 0) ;",
         "  input_threshold_pct_rise : 50 ;", "  input_threshold_pct_fall : 50 ;", "  output_threshold_pct_rise : 50 ;",
         "  output_threshold_pct_fall : 50 ;", "  slew_lower_threshold_pct_rise : 20 ;", "  slew_lower_threshold_pct_fall : 20 ;",
         "  slew_upper_threshold_pct_rise : 80 ;", "  slew_upper_threshold_pct_fall : 80 ;", "  slew_derate_from_library : 1 ;",
         f"  operating_conditions ({tag}) {{", "    process : 1 ;", f"    voltage : {vdd} ;", f"    temperature : {temp} ;",
         "    tree_type : balanced_tree ;", "  }", f"  default_operating_conditions : {tag} ;",
         "  lu_table_template (sram_delay) {", "    variable_1 : input_net_transition ;",
         "    variable_2 : total_output_net_capacitance ;", f'    index_1 ("{slews}") ;', f'    index_2 ("{loads}") ;', "  }",
         "  lu_table_template (sram_constraint) {", "    variable_1 : constrained_pin_transition ;",
         "    variable_2 : related_pin_transition ;", f'    index_1 ("{slews}") ;', f'    index_2 ("{slews}") ;', "  }"]
    for n_bits in sorted({ab, bits, masks}):
        o += [f"  type (bus_{n_bits}) {{", "    base_type : array ;", "    data_type : bit ;", f"    bit_width : {n_bits} ;",
              f"    bit_from : {n_bits - 1} ;", "    bit_to : 0 ;", "    downto : true ;", "  }"]
    o += [f"  cell ({name}) {{", f"    area : {w * h / 1e6:.3f} ;", "    interface_timing : true ;", "    dont_use : true ;",
          "    dont_touch : true ;", f"    cell_leakage_power : {ch['leakage_nw']:.1f} ;",
          "    pg_pin (VDD) { voltage_name : VDD ; pg_type : primary_power ; }",
          "    pg_pin (VSS) { voltage_name : VSS ; pg_type : primary_ground ; }",
          "    pin (CLK) {", "      direction : input ;", "      clock : true ;", f"      capacitance : {cap['CLK']:.6f} ;",
          '      related_power_pin : "VDD" ;', '      related_ground_pin : "VSS" ;',
          f"      min_period : {ns(ch['min_period_ps'])} ;", f"      min_pulse_width_high : {ns(ch['clk_min_high_ps'])} ;",
          f"      min_pulse_width_low : {ns(ch['clk_min_low_ps'])} ;"]
    o += power("EN0 & WE0 & !EN1", e["write0"]) + power("EN0 & !WE0 & !EN1", e["read0"]) + power("!EN0 & EN1", e["read1"])
    o += power("EN0 & WE0 & EN1", e["write0_read1"]) + power("EN0 & !WE0 & EN1", e["read0_read1"])
    o += power("!EN0 & !EN1", e["idle"]) + ["    }"]
    c0, c1 = ch["port0"], ch["port1"]
    o += inputs("EN0", None, c0["en"], cap["EN0"]) + inputs("WE0", None, c0["we"], cap["WE0"])
    o += inputs("WM0", masks, c0["wm"], cap["WM0"]) + inputs("A0", ab, c0["addr"], cap["A0"])
    o += inputs("DIN0", bits, c0["din"], cap["DIN0"]) + output("DOUT0", c0["dout"])
    o += inputs("EN1", None, c1["en"], cap["EN1"]) + inputs("A1", ab, c1["addr"], cap["A1"]) + output("DOUT1", c1["dout"])
    o += ["  }", "}", ""]
    return lib, "\n".join(o)


def main():
    banks = [int(a) for a in sys.argv[1:]] or [2, 4]
    out = V.OUT
    for d in ("lef", "gds", "verilog", "lib"):
        (out / d).mkdir(parents=True, exist_ok=True)
    for n in banks:
        m = build(n)
        path = gds(m, out / "gds" / f"{m.name}.gds")
        (w, h), pins, supplies = geometry(m)
        bad = VN.on_tracks(w, h, pins)
        if bad:
            raise SystemExit(f"{m.name}: " + "; ".join(bad))
        (out / "lef" / f"{m.name}.lef").write_text(lef(m, path))
        model, bb = verilog(m)
        (out / "verilog" / f"{m.name}.v").write_text(model)
        (out / "verilog" / f"{m.name}_blackbox.v").write_text(bb)
        made = ["gds", "lef", "verilog"]
        for corner in ("tt", "ss", "ff"):
            ch = C.OUT / f"char_banked_{n}_{corner}.json"
            if ch.exists():
                lib, text = liberty(m, json.loads(ch.read_text()), corner)
                (out / "lib" / f"{lib}.lib").write_text(text)
                made.append(f"lib {corner}")
        print(f"{m.name}: {V.um(w)} x {V.um(h)} um, {len(pins)} pins on their tracks, "
              f"{sum(len(r) for r in supplies.values())} supply stripes; {', '.join(made)} in {out.relative_to(ROOT)}", flush=True)


if __name__ == "__main__":
    main()
