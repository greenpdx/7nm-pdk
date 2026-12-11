"""The native macro's views for a design flow, beside the scaled macro's under
pdk_<node>/libs.ref/sub10_<node>_sram/ (sram/views.py writes those, and none of its files is
touched here):

    python3 -m sram.views_native        (needs klayout's Python module)

The macro is sub10_<node>_sram_1rw1r_512x32n: the same memory as sub10_<node>_sram_1rw1r_512x32,
the same pins by name and the same behaviour, but drawn (sram/macro.py) and characterized from its
own layout (sram/native.py).

- GDS: the whole layout, every transistor and wire (the scaled macro has only an abstraction).
  Beside the kit's layers it uses the memory's own: PSEL, LI, CA and CB (assumptions.yaml, sram:
  gds), checked by the memory's rules (sram/check.py).
- LEF: the outline, a whole number of placement sites; the pins where they are drawn, each on a
  routing track of its layer: the control and address pins on M2 at the bottom (port 0) and top
  (port 1) edges, the data pins on M3 at the left (port 0) and right (port 1) edges; the supplies
  are the M5 stripes across the whole macro, every one a pin, for a grid's M6 to cross. M1 to M4 are
  closed to routing but for the strips along the edges where the pins are, in which only what is
  drawn there is closed; M5 holds nothing but the supply pins.
- Liberty for each corner from build/sram/native/char_128x128_<corner>.json.
- Verilog: the scaled macro's model, under this name, its power-up from the drawn cell's runs.
"""
import json
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from sram import cell as C  # noqa: E402
from sram import views as V  # noqa: E402

NAME = f"{V.NAME}n"
STRIP = 270.0       # nm: the strips along the edges where the pins are, open but for what is drawn in them
POWERUP = C.OUT / "powerup_drawn.json"


def macro():
    from sram import macro as M
    if not hasattr(macro, "m"):
        macro.m = M.Macro(V.ROWS, V.COLS).build()
    return macro.m


def bus(n):
    mm = re.fullmatch(r"([A-Z]+[01])_(\d+)", n)
    return f"{mm.group(1)}[{mm.group(2)}]" if mm and mm.group(1) in V.BUSES else n


def geometry():
    """(w, h), {pin: (layer, [x0, y0, x1, y1], direction)}, {supply: [rects]} in nm, the outline's
    lower left corner at 0, 0."""
    m = macro()
    x0, y0, x1, y1 = m.outline()
    pins, supplies = {}, {}
    for net, shapes in m.pins.items():
        for layer, r in shapes:
            rect = [r[0] - x0, r[1] - y0, r[2] - x0, r[3] - y0]
            if net in ("VDD", "VSS"):
                supplies.setdefault(net, []).append(rect)
            else:
                assert net not in pins, net
                pins[bus(net)] = (layer, rect, "output" if net.startswith("DOUT") else "input")
    for rs in supplies.values():
        rs.sort(key=lambda r: r[1])
    return (x1 - x0, y1 - y0), pins, supplies


def on_tracks(w, h, pins):
    """Each pin on a routing track of its layer (the kit's tech LEF: M2 up from 19 every 38, M3 across
    from 0 every 27), and the size on the site: [what is wrong]."""
    bad = []
    if w % V.SITE[0] or h % V.SITE[1]:
        bad.append(f"size {w} x {h} not on the {V.SITE} site")
    for n, (layer, r, _) in pins.items():
        c = (r[0] + r[2]) / 2 if layer == "M2" else (r[1] + r[3]) / 2
        off, pitch = (19.0, 38.0) if layer == "M2" else (0.0, 27.0)
        if abs((c - off) / pitch - round((c - off) / pitch)) > 1e-6:
            bad.append(f"{n} at {c} off the {layer} tracks")
        edge = min(r[1], h - r[3]) if layer == "M2" else min(r[0], w - r[2])
        if edge > 1e-6:
            bad.append(f"{n} does not reach the edge")
    return bad


def obstructions(gds, w, h, pins):
    """{layer: [rects]}: M1 to M4 closed, but in the strips along the edges where the pins are, where
    only the shapes drawn there (merged, each as its bounding box) are closed."""
    import klayout.db as db
    m = macro()
    x0, y0, _, _ = m.outline()
    ly = db.Layout()
    ly.read(str(gds))
    top = ly.cell(NAME) or ly.cell(m.name)
    dbu = ly.dbu * 1000
    out = {"M1": [[0, 0, w, h]], "M4": [[0, 0, w, h]]}
    for layer, strips, inner in (("M2", [(0, 0, w, STRIP), (0, h - STRIP, w, h)], [0, STRIP, w, h - STRIP]),
                                 ("M3", [(0, 0, STRIP, h), (w - STRIP, 0, w, h)], [STRIP, 0, w - STRIP, h])):
        out[layer] = [inner]
        region = db.Region(top.begin_shapes_rec(ly.layer(C.GDS[layer], 0))).merged()
        region.move(-round(x0 / dbu), -round(y0 / dbu))
        pin_region = db.Region()
        for n, (pl, r, _) in pins.items():
            if pl == layer:
                pin_region.insert(db.Box(*(round(v / dbu) for v in r)))
        for s in strips:
            part = (region & db.Region(db.Box(*(round(v / dbu) for v in s)))) - pin_region
            for p in part.merged().each():
                b = p.bbox()
                out[layer].append([b.left * dbu, b.bottom * dbu, b.right * dbu, b.top * dbu])
    return out


def lef(gds):
    (w, h), pins, supplies = geometry()
    um = V.um
    out = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "", f"MACRO {NAME}", "  CLASS BLOCK ;",
           f"  FOREIGN {NAME} 0 0 ;", "  ORIGIN 0 0 ;", f"  SIZE {um(w)} BY {um(h)} ;", "  SYMMETRY X Y ;"]

    def pin(n, layer, rects, direction, use):
        port = [f"      LAYER {layer} ;"] + [f"        RECT {' '.join(um(v) for v in r)} ;" for r in rects]
        return [f"  PIN {n}", f"    DIRECTION {direction} ;", f"    USE {use} ;", "    PORT"] + port + ["    END", f"  END {n}"]

    for n in sorted(pins, key=V.key):
        layer, rect, direction = pins[n]
        out += pin(n, layer, [rect], direction.upper(), "CLOCK" if n == "CLK" else "SIGNAL")
    for n in ("VDD", "VSS"):
        out += pin(n, "M5", supplies[n], "INOUT", "GROUND" if n == "VSS" else "POWER")
    out.append("  OBS")
    for layer, rects in obstructions(gds, w, h, pins).items():
        out += [f"    LAYER {layer} ;"] + [f"      RECT {' '.join(um(v) for v in r)} ;" for r in rects]
    out += ["  END", f"END {NAME}", "", "END LIBRARY", ""]
    return "\n".join(out)


def gds(path):
    """The whole layout, its top cell renamed, its outline at 0, 0, the pins' labels in their brackets."""
    import klayout.db as db
    m = macro()
    src = C.OUT / f"{m.name}.gds"
    if not src.exists():
        m.gds()
    ly = db.Layout()
    ly.read(str(src))
    top = ly.cell(m.name)
    top.name = NAME
    x0, y0, _, _ = m.outline()
    top.transform(db.Trans(-C.nm(x0), -C.nm(y0)))
    for layer in ("M2", "M3"):
        shapes = top.shapes(ly.layer(C.GDS[layer], 1))
        for s in list(shapes.each()):
            if s.is_text() and bus(s.text_string) != s.text_string:
                t = s.text
                t.string = bus(s.text_string)
                s.text = t
    opt = db.SaveLayoutOptions()
    opt.write_timestamps = False
    ly.write(str(path), opt)
    return path


def verilog():
    """The scaled macro's model under this name; the power-up from the drawn cell's runs (POWERUP)."""
    d = json.loads(POWERUP.read_text())["drawn"]
    ramp = d["ramps"]["1us"]
    model = {"cell": "10t", "ramp": "1us", "offset_sigma_mv": ramp["sigma_mv"], "offset_mean_mv": ramp["mean_mv"], "noise_mv": d["noise_mv"]}
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / V.NODE).mkdir()
        (Path(tmp) / V.NODE / "powerup.json").write_text(json.dumps({"model": model, "cases": {"10t_1us": ramp}}))
        here, name = V.HERE, V.NAME
        V.HERE, V.NAME = Path(tmp), NAME
        try:
            text, bb = V.verilog()
        finally:
            V.HERE, V.NAME = here, name
    text = text.replace("The numbers are from sram/powerup.py.", "The numbers are the drawn cell's (sram/views_native.py).")
    return text, bb


def liberty(ch, corner):
    name, geo = V.NAME, V.geometry
    V.NAME, V.geometry = NAME, geometry
    try:
        lib, text = V.liberty(ch, corner)
    finally:
        V.NAME, V.geometry = name, geo
    old = ("   predictive process that no fab makes. The 22 nm macro's circuits (ptm22-pdk) on this node's transistors\n"
           "   and wires, the whole macro simulated (sram/dual.py). No layout: the wires are the 22 nm layout's, scaled.")
    new = ("   predictive process that no fab makes. Drawn on this node (sram/macro.py); the 22 nm macro's circuits\n"
           "   (ptm22-pdk) on this node's transistors, the cell as drawn and every wire as extracted from the layout,\n"
           "   simulated as the scaled macro is (sram/native.py).")
    assert old in text
    return lib, text.replace(old, new)


def main():
    out = V.OUT
    for d in ("lef", "gds", "verilog", "lib"):
        (out / d).mkdir(parents=True, exist_ok=True)
    path = gds(out / "gds" / f"{NAME}.gds")
    (w, h), pins, supplies = geometry()
    bad = on_tracks(w, h, pins)
    if bad:
        raise SystemExit("; ".join(bad))
    (out / "lef" / f"{NAME}.lef").write_text(lef(path))
    model, bb = verilog()
    (out / "verilog" / f"{NAME}.v").write_text(model)
    (out / "verilog" / f"{NAME}_blackbox.v").write_text(bb)
    made = ["gds", "lef", "verilog"]
    for corner in ("tt", "ss", "ff"):
        ch = C.OUT / f"char_{V.ROWS}x{V.COLS}_{corner}.json"
        if ch.exists():
            lib, text = liberty(json.loads(ch.read_text()), corner)
            (out / "lib" / f"{lib}.lib").write_text(text)
            made.append(f"lib {corner}")
    print(f"{NAME}: {V.um(w)} x {V.um(h)} um, {len(pins)} pins on their tracks, "
          f"{sum(len(r) for r in supplies.values())} supply stripes; {', '.join(made)} in {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
