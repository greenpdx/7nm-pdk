"""The design rules as a KLayout deck, written from assumptions.yaml, and its checks:

    python3 -m pdk.drc [node]   -> pdk_<node>/libs.tech/klayout/sub10_<node>.drc, results/drc_<node>.json

The rules are the ones this kit's numbers set, no more:
  Mn.W, Mn.S     each metal's width and space: the layer's width, and its pitch less its width
  Vn.W, Vn.S     a via's: the metal's under it
  GATE.W, .S     a core gate is the gate length wide, no more and no less; gates a gate pitch apart
  ACTIVE.W       an active area at least a sheet (a fin, under the thick oxide) wide
  TKOX.*         the thick-oxide marker (io_device): a gate inside it at least the thick-oxide
                 gate length; the marker past its active area all round; no active area half
                 in; core active areas kept away from it; the marker's own width

The deck is run on every layout of the kit: the cells, the thick-oxide transistors, and
the macros' abstracts. And on wrong layouts made here, one for each kind of rule: the
deck must find each, by its own rule, and nothing else in them.

A foundry's deck has hundreds of rules that come from its process (density, antenna,
end-of-line, colouring); none can be derived for a process no fab makes, and none is
made up here. Clean by this deck means the layouts keep to the kit's own grid and sizes.

No LVS. The cells' layouts are abstract: active, gate and M1 shapes with no contacts and
no vias, so no netlist can be extracted from them to compare. Their netlists come from the
same description as the layouts (cells/library.py). What is checked instead, here: each
cell's pins are the same in its netlist and its layout.
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import common  # noqa: E402
from pdk import io_cells  # noqa: E402


def rules(node_name):
    """[(rule, text, ruby)] with sizes in um."""
    a, nd = common.assumptions(), common.node(node_name)
    pdk, io = a["pdk"], a["io_device"]
    par = json.loads((ROOT / "parasitics" / f"{node_name}.json").read_text())
    m1_pitch, cpp = par["m1"]["pitch_nm"] if "pitch_nm" in par["m1"] else 2 * par["m1"]["width_nm"], nd["gate_pitch"]
    um = lambda nm: f"{nm / 1000:.5f}"
    out, metal = [], {}
    for name, _, pitch, width in pdk["layers"]:
        p = cpp if pitch == "cpp" else pitch * m1_pitch
        metal[name] = (p * width, p - p * width)
    for name, (w, s) in metal.items():
        out += [(f"{name}.W", f"{name} width under {w:g} nm", f"{name.lower()}.width({um(w)})"),
                (f"{name}.S", f"{name} space under {s:g} nm", f"{name.lower()}.space({um(s)})")]
        via = "V" + name[1:]
        if via in pdk["gds"]:
            out += [(f"{via}.W", f"{via} width under {w:g} nm", f"{via.lower()}.width({um(w)})"),
                    (f"{via}.S", f"{via} space under {s:g} nm", f"{via.lower()}.space({um(s)})")]
    lg, lio = nd["gate_length"], io["gate_length"]
    out += [("GATE.W", f"a core gate under {lg} nm", f"gate_core.width({um(lg)})"),
            ("GATE.W.MAX", f"a core gate over {lg} nm (a longer gate must be inside TKOX)", f"gate_core.sized(-{um(lg / 2 + 0.25)})"),
            ("GATE.S", f"gates under {cpp - lg} nm apart", f"gate.space({um(cpp - lg)})"),
            ("ACTIVE.W", f"active area under {nd['sheet_width']} nm wide", f"active.width({um(nd['sheet_width'])})"),
            ("TKOX.GATE.W", f"a gate inside TKOX under {lio} nm", f"gate_io.width({um(lio)})"),
            ("TKOX.ACTIVE.W", f"active area inside TKOX under a fin pitch, {io['fin_pitch']} nm", f"active_io.width({um(io['fin_pitch'])})"),
            ("TKOX.EN", f"TKOX under {io['marker_enclosure']} nm past its active area", f"tkox.enclosing(active_io, {um(io['marker_enclosure'])})"),
            ("TKOX.CUT", "active area half inside TKOX", "active_io.not(tkox)"),
            ("TKOX.S", f"TKOX under {io['marker_to_core']} nm from a core active area", f"tkox.separation(active_core, {um(io['marker_to_core'])})"),
            ("TKOX.W", f"TKOX under {io['fin_pitch'] + 2 * io['marker_enclosure']} nm wide: a fin and the marker past it",
             f"tkox.width({um(io['fin_pitch'] + 2 * io['marker_enclosure'])})")]
    return out


def deck(node_name):
    num = common.assumptions()["pdk"]["gds"]
    out = [f"# sub10 {node_name}: design rules, written by pdk/drc.py from assumptions.yaml. Do not edit.",
           "#   klayout -b -r this.drc -rd input=layout.gds -rd report=out.lyrdb [-rd cell=NAME]",
           "# (a file of many cells, as a library's, needs the cell named)",
           "# These are the kit's own widths, spaces and thick-oxide rules; a foundry deck's other",
           "# rules cannot be derived for a process no fab makes.",
           "if $cell then source($input, $cell) else source($input) end", f'report("sub10 {node_name} design rules", $report)', ""]
    for name, n in num.items():
        if name != "BOUNDARY":
            out.append(f"{name.lower()} = input({n}, 0)")
    out += ["gate_io = gate.inside(tkox)", "gate_core = gate.not_inside(tkox)",
            "active_io = active.interacting(tkox)", "active_core = active.not_interacting(tkox)", ""]
    for rule, text, ruby in rules(node_name):
        out.append(f'{ruby}.output("{rule}", "{text}")')
    return "\n".join(out) + "\n"


def run(deck_path, gds):
    """{rule: violations} for one layout file, every top cell of it."""
    import klayout.db as db
    ly = db.Layout()
    ly.read(str(gds))
    found = {}
    with tempfile.TemporaryDirectory() as tmp:
        for cell in ly.top_cells():
            report = Path(tmp) / "out.lyrdb"
            r = subprocess.run(["klayout", "-b", "-r", str(deck_path), "-rd", f"input={gds}", "-rd", f"report={report}",
                                "-rd", f"cell={cell.name}"], capture_output=True, text=True)
            if r.returncode or not report.exists():
                raise RuntimeError(r.stdout + r.stderr)
            text = report.read_text()
            report.unlink()
            items = text[text.index("<items>"):] if "<items>" in text else ""
            for rule in re.findall(r"<category>'?([^'<]+)'?</category>", items):
                found[rule] = found.get(rule, 0) + 1
                found.setdefault("cells", [])
                if cell.name not in found["cells"]:
                    found["cells"].append(cell.name)
    return found


def wrong(node_name):
    """{rule: (rects)}: a layout that breaks that rule and no other."""
    io = common.assumptions()["io_device"]
    good, _ = io_cells.rects(node_name, 4)
    e, lio = io["marker_enclosure"], io["gate_length"]

    def change(layer, fn):
        return [(k, *fn(x0, y0, x1, y1), pin) if k == layer else (k, x0, y0, x1, y1, pin) for k, x0, y0, x1, y1, pin in good]

    w = max(r[3] for r in good)
    core_gate = [("ACTIVE", 0, 0, 200, 48, None), ("GATE", 50, -20, 50 + lio, 68, None)]
    return {
        "M1.W": [("M1", 0, 0, 200, 10, None)],
        "M2.S": [("M2", 0, 0, 19, 200, None), ("M2", 29, 0, 48, 200, None)],
        "M5.W": [("M5", 0, 0, 500, 20, None)],
        "GATE.W.MAX": core_gate,
        "GATE.S": [("GATE", 0, 0, 7, 100, None), ("GATE", 27, 0, 34, 100, None)],
        "TKOX.GATE.W": [r for r in change("GATE", lambda x0, y0, x1, y1: (x0 + 25, y0, x1 - 25, y1)) if r[0] != "M1"],
        "TKOX.EN": change("TKOX", lambda x0, y0, x1, y1: (x0 + e - 20, y0, x1, y1)),
        "TKOX.S": good + [("ACTIVE", w + 50, e, w + 150, e + 48, None)],
    }


def pins(node_name):
    """Each cell's pins: its netlist's ports against its layout's M1 names."""
    import klayout.db as db
    num = common.assumptions()["pdk"]["gds"]
    ref = ROOT / f"pdk_{node_name}" / "libs.ref" / f"sub10_{node_name}_sc"
    ports = {m.group(1): set(m.group(2).split()) for m in re.finditer(r"^\.subckt (\S+) (.*)$", (ref / "spice" / f"sub10_{node_name}_sc.spice").read_text(), re.M | re.I)}
    ly = db.Layout()
    ly.read(str(ref / "gds" / f"sub10_{node_name}_sc.gds"))
    label = ly.layer(num["M1"], 1)
    bad = {}
    for cell in ly.each_cell():
        names = {s.text.string for s in cell.shapes(label).each() if s.is_text()}
        if cell.name in ports and names != ports[cell.name]:
            bad[cell.name] = sorted(names ^ ports[cell.name])
    missing = sorted(set(ports) - {c.name for c in ly.each_cell()})
    return {"cells": len(ports), "differ": bad, "no_layout": missing, "ok": not bad and not missing}


def main(node_name):
    tech = ROOT / f"pdk_{node_name}" / "libs.tech" / "klayout"
    tech.mkdir(parents=True, exist_ok=True)
    deck_path = tech / f"sub10_{node_name}.drc"
    deck_path.write_text(deck(node_name))
    io_cells.main(node_name)
    out = {"rules": [{"rule": r, "text": t} for r, t, _ in rules(node_name)], "layouts": {}, "wrong": {}}
    ok = True
    for gds in sorted((ROOT / f"pdk_{node_name}" / "libs.ref").glob("*/gds/*.gds")):
        found = run(deck_path, gds)
        out["layouts"][str(gds.relative_to(ROOT))] = found
        ok &= not found
        print(f"{gds.name}: {'clean' if not found else found}")
    with tempfile.TemporaryDirectory() as tmp:
        for rule, shapes in wrong(node_name).items():
            path = Path(tmp) / "wrong.gds"
            io_cells.write(node_name, path, {"WRONG": (shapes, (1000, 1000))})
            found = run(deck_path, path)
            good = set(found) - {"cells"} == {rule}
            out["wrong"][rule] = {"found": found, "ok": good}
            ok &= good
            print(f"a layout breaking {rule}: found {found}", "OK" if good else "FAILED")
    out["pins"] = pins(node_name)
    ok &= out["pins"]["ok"]
    print(f"pins of {out['pins']['cells']} cells, netlist against layout:", "OK" if out["pins"]["ok"] else f"FAILED {out['pins']}")
    out["ok"] = bool(ok)
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / f"drc_{node_name}.json").write_text(json.dumps(out, indent=1) + "\n")
    print("DRC OK" if ok else "DRC FAILED")
    return ok


if __name__ == "__main__":
    sys.exit(0 if main(sys.argv[1] if len(sys.argv) > 1 else "7nm") else 1)
