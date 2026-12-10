"""Stage 5: Liberty for one node and corner with lctime (7x7 tables).

The table indices scale with the node: loads are multiples of the inverter's
input capacitance and slews multiples of its FO4 output slew, both measured first
with ngspice (char/spice.py). The simulation step is a fraction of the FO4 delay.

lctime applies an input slew as a 0-100 % ramp, so the 20-80 % slew is 0.6x what it
is given: it is given slews / 0.6 and the indices are written back (`finish`).
lctime's ngspice gets the OSDI model from a .spiceinit in the folder it runs in.

A corner (assumptions.yaml) sets the models, the supply and the temperature.

Usage: python3 -m char.characterize [node] [--cells INV_X1 ...] [--corner tt] [--jobs N]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

from char import functions, spice  # noqa: E402

HERE = Path(__file__).resolve().parent
LOW, HIGH = 0.2, 0.8
RAMP = 1 / (HIGH - LOW)
LOAD_STEPS = [0.5, 1, 2, 4, 8, 16, 32]           # x Cin(INV_X1)
SLEW_STEPS = [0.25, 0.5, 1, 2, 4, 8, 16]         # x FO4 slew
STEPS_PER_DELAY = 50
CLOCK_STEPS = [0.5, 2, 8]                        # x FO4 slew, clock pin transitions
# lctime's clock-to-Q window is 4 periods; the period is at least this many FO4 delays,
# enough for Q to finish at the largest load (see char/lctime_run.py)
PERIOD_FO4 = 100

FUNCTIONS = {}      # every cell's kind, pins and Liberty functions: load(node)


def load(node_name):
    """The library's cells (char/functions.py). The clock gate is left out of the
    Liberty: lctime does not characterize an integrated clock gate."""
    FUNCTIONS.clear()
    FUNCTIONS.update({n: f for n, f in functions.table(node_name).items() if f["kind"] != "clockgate"})
    return FUNCTIONS


def timed():
    """The cells lctime times: logic cells with inputs."""
    return [n for n, f in FUNCTIONS.items() if f["kind"] in ("comb", "flop", "latch") and f["inputs"]]


def numbers(values):
    return ", ".join(f"{v:.6g}" for v in values)


def library_name(node_name, corner):
    return f"sub10_{node_name}_{common.corner_tag(node_name, corner)}"


def template(name, nd, temp, loads, slews, clocks, area):
    vdd = nd["vdd"]
    cond = name.split("_", 2)[2]
    head = f"""library ({name}) {{
  delay_model : table_lookup;
  technology (cmos);
  revision : 1.0;
  comment : "sub10 {nd['name']}: predictive exploration kit from ballistic NEGF, not manufacturable.";
  time_unit : "1ns";
  voltage_unit : "1V";
  current_unit : "1mA";
  pulling_resistance_unit : "1kohm";
  leakage_power_unit : "1nW";
  capacitive_load_unit (1, pf);

  operating_conditions ({cond}) {{
    process : 1;
    voltage : {vdd:g};
    temperature : {temp};
    tree_type : balanced_tree;
  }}
  default_operating_conditions : {cond};
  nom_process : 1;
  nom_voltage : {vdd:g};
  nom_temperature : {temp};
  voltage_map (VDD, {vdd:g});
  voltage_map (VSS, 0);

  input_threshold_pct_rise : 50;
  input_threshold_pct_fall : 50;
  output_threshold_pct_rise : 50;
  output_threshold_pct_fall : 50;
  slew_lower_threshold_pct_rise : {LOW * 100:g};
  slew_lower_threshold_pct_fall : {LOW * 100:g};
  slew_upper_threshold_pct_rise : {HIGH * 100:g};
  slew_upper_threshold_pct_fall : {HIGH * 100:g};
  slew_derate_from_library : 1;

  default_cell_leakage_power : 0;
  default_fanout_load : 1;
  default_inout_pin_cap : 0;
  default_input_pin_cap : 0;
  default_output_pin_cap : 0;
  default_max_transition : {slews[-1]:g};

  lu_table_template (delay_template_7x7) {{
    variable_1 : total_output_net_capacitance;
    variable_2 : input_net_transition;
    index_1 ("{numbers(loads)}");
    index_2 ("{numbers(slews)}");
  }}
  power_lut_template (energy_template_7x7) {{
    variable_1 : total_output_net_capacitance;
    variable_2 : input_transition_time;
    index_1 ("{numbers(loads)}");
    index_2 ("{numbers(slews)}");
  }}
  lu_table_template (constraint_template_3x7) {{
    variable_1 : related_pin_transition;
    variable_2 : constrained_pin_transition;
    index_1 ("{numbers(clocks)}");
    index_2 ("{numbers(slews)}");
  }}
"""
    body = []
    for cell, f in FUNCTIONS.items():
        if cell not in area:
            continue
        lines = [f"  cell ({cell}) {{", f"    area : {area[cell]:.6f};",
                 f'    cell_footprint : "{cell.rsplit("_", 1)[0]}";']
        if f["kind"] == "physical":
            lines.append("    dont_touch : true;")
        if f.get("flop"):
            lines += ["    ff (IQ, IQN) {", '      clocked_on : "CLK";', '      next_state : "D";']
            if "RESET_B" in f["inputs"]:
                lines.append('      clear : "!RESET_B";')
            lines.append("    }")
        if f["kind"] == "latch":
            # as lctime reads a latch; made Liberty's in the end (finish)
            lines += ["    latch (IQ, IQN) {", '      clocked_on : "GATE";', '      next_state : "D";', "    }"]
        lines += ["    pg_pin (VDD) {", '      pg_type : "primary_power";', '      voltage_name : "VDD";', "    }",
                  "    pg_pin (VSS) {", '      pg_type : "primary_ground";', '      voltage_name : "VSS";', "    }"]
        for pin in f["inputs"]:
            lines += [f"    pin ({pin}) {{", "      direction : input;"]
            if pin in ("CLK", "GATE") and f.get("sequential"):
                lines.append('      clock : "true";')
            if f["kind"] == "physical":
                lines.append("      capacitance : 0;")
            lines += ['      related_power_pin : "VDD";', '      related_ground_pin : "VSS";', "    }"]
        for pin, fn in f["outputs"].items():
            lines += [f"    pin ({pin}) {{", "      direction : output;", f'      function : "{fn}";',
                      f"      max_capacitance : {loads[-1]:g};",
                      '      related_power_pin : "VDD";', '      related_ground_pin : "VSS";', "    }"]
        lines.append("  }")
        body.append("\n".join(lines))
    return head + "\n".join(body) + "\n}\n"


def leakage(node_name, cell, corner="tt"):
    """Leakage power (nW) for every input state (and, for the flop and latch, stored state).

    Combinational cells: ngspice operating points. The flop: a transient that first
    clocks in the stored value q, then sets D and CLK and averages the supply current
    at the end. With CLK high the slave follows D, so only Q = D exists then. A reset
    input is held inactive. The latch: q stored while GATE is high, then GATE and D
    set; with GATE high Q = D.
    """
    c = common.corner(node_name, corner)
    vdd, temp = c["vdd"], c["temp"]
    f = FUNCTIONS[cell]
    inputs = f["inputs"]
    head = [f".option temp={temp}", f".include {spice.models(node_name, corner)}", f".include {spice.cells(node_name)}",
            f"VDD vdd 0 {vdd}"]
    ports = " ".join({"VDD": "vdd", "VSS": "0"}.get(p, f"in_{p}" if p in inputs else f"out_{p}")
                     for p in spice.ports(node_name)[cell])
    out = {}
    if f["kind"] == "latch":
        for q in (0, 1):
            for d in (0, 1):
                for gate in (0, 1):
                    if gate and q != d:
                        continue
                    lines = head + [
                        f"VD in_D 0 PWL(0 {vdd * q} 100p {vdd * q} 105p {vdd * d})",
                        f"VG in_GATE 0 PWL(0 {vdd} 60p {vdd} 65p 0 140p 0 145p {vdd * gate})",
                        f"X1 {ports} {cell}"]
                    m, log = spice.run("\n".join(lines),
                                       "tran 0.1p 600p\nmeas tran iavg avg i(vdd) from=400p to=600p\nprint iavg")
                    when = " & ".join([("D" if d else "!D"), ("GATE" if gate else "!GATE"), ("Q" if q else "!Q")])
                    out[when] = -m["iavg"] * vdd * 1e9
        return out
    if not f.get("flop"):
        for state in range(2 ** len(inputs)):
            bits = {p: (state >> i) & 1 for i, p in enumerate(inputs)}
            lines = head + [f"V{p} in_{p} 0 {vdd * b}" for p, b in bits.items()] + [f"X1 {ports} {cell}"]
            m, log = spice.run("\n".join(lines), "op\nlet ileak = -i(vdd)\nprint ileak")
            if "ileak" not in m or "source stepping failed" in log:
                # no operating point (cold, long series stacks): the supply raised in 1 ns and
                # held 1 ms, far longer than any node between off devices takes to settle
                lines[len(head) - 1] = f"VDD vdd 0 PWL(0 0 1n {vdd})"
                m, log = spice.run("\n".join(lines), "tran 10u 1m uic\nmeas tran iavg avg i(vdd) from=0.9m to=1m\n"
                                                      "let ileak = -iavg\nprint ileak")
            when = " & ".join(p if b else f"!{p}" for p, b in bits.items())
            out[when] = m["ileak"] * vdd * 1e9
        return out
    for q in (0, 1):
        for d in (0, 1):
            for clk in (0, 1):
                if clk and q != d:
                    continue
                lines = head + [
                    f"VD in_D 0 PWL(0 {vdd * q} 100p {vdd * q} 105p {vdd * d})",
                    f"VCLK in_CLK 0 PWL(0 0 20p 0 25p {vdd} 60p {vdd} 65p 0 140p 0 145p {vdd * clk})",
                    f"X1 {ports} {cell}"] + [f"V{p} in_{p} 0 {vdd}" for p in inputs if p not in ("D", "CLK")]
                m, log = spice.run("\n".join(lines),
                                   "tran 0.1p 600p\nmeas tran iavg avg i(vdd) from=400p to=600p\nprint iavg")
                when = " & ".join([("D" if d else "!D"), ("CLK" if clk else "!CLK"), ("Q" if q else "!Q")])
                out[when] = -m["iavg"] * vdd * 1e9
    return out


def add_leakage(text, cell, leak):
    groups = "".join(f'    leakage_power () {{\n      when : "{w}";\n      value : {v:.6g};\n    }}\n'
                     for w, v in leak.items() if w)          # a tie cell has one state and no inputs
    avg = sum(leak.values()) / len(leak)
    return re.sub(rf"(cell \({cell}\) \{{\n(\s*area : [^;]+;\n))",
                  lambda m: m.group(1) + f"    cell_leakage_power : {avg:.6g};\n" + groups, text, count=1)


def restore_templates(text, loads, slews, clocks):
    """lctime writes placeholder indices (1000, 1001, ...) into the templates."""
    def fix(m):
        group = m.group(0)
        first = clocks if "related_pin_transition" in group else loads
        group = re.sub(r'(index_1 \(\s*\\?\s*)"[^"]+"', lambda g: f'{g.group(1)}"{numbers(first)}"', group)
        return re.sub(r'(index_2 \(\s*\\?\s*)"[^"]+"', lambda g: f'{g.group(1)}"{numbers(slews)}"', group)
    return re.sub(r"(lu_table_template|power_lut_template) \([^)]*\) \{[^}]*\}", fix, text)


def finish(text, slews, clocks):
    """The slews lctime was given (over 0.6) back to the slews they are; the
    default operating conditions after the group they name (OpenSTA warns otherwise);
    and the flip-flop groups as OpenSTA and Yosys read them: setup and hold tables on
    the library's constraint template (lctime names templates it adds at the end,
    after the cells that use them), clock-to-Q as a rising_edge arc, and ff-group
    and Q expressions without parentheses (Yosys dfflibmap doesn't map them else)."""
    default = re.search(r"\n *default_operating_conditions : [^;]+;", text)
    if default:
        text = text.replace(default.group(0), "", 1)
        group = re.search(r"\n *operating_conditions \([^)]*\) \{[^}]*\}", text)
        text = text[: group.end()] + default.group(0) + text[group.end():]
    text = re.sub(r"\n *lu_table_template \((?:setup|hold)_template_3x7\) \{[^}]*\}", "", text)
    text = re.sub(r"\b(?:setup|hold)_template_3x7\b", "constraint_template_3x7", text)
    text = re.sub(r'(related_pin : "CLK";\n)(\s*)timing_sense : non_unate;', r"\1\2timing_type : rising_edge;", text)
    text = re.sub(r"latch \(IQ, ?IQN\) \{[^}]*\}",
                  lambda m: m.group(0).replace("clocked_on", "enable").replace("next_state", "data_in"), text)
    text = re.sub(r'((?:clocked_on|next_state|clear|preset|enable|data_in) : )"\((!?\w+)\)"', r'\1"\2"', text)
    text = re.sub(r'(function : )"\((IQ\w*)\)"', r'\1"\2"', text)

    def index(match):
        values = [float(v) for v in match.group(2).replace("\\", "").replace("\n", "").split(",")]
        for real in (slews, clocks):
            given = [s * RAMP for s in real]
            if len(values) == len(given) and all(abs(v - g) <= 6e-7 + 1e-4 * g for v, g in zip(values, given)):   # lctime prints six decimals of a ns
                return f'{match.group(1)}"{numbers(real)}"'
        return match.group(0)
    return re.sub(r'(index_\d \(\s*\\?\s*)"([^"]+)"', index, text)


def run_cell(cell, base, work, nd, node_name, loads, slews, clocks, step, period, corner="tt"):
    work.mkdir(parents=True, exist_ok=True)
    (work / ".spiceinit").write_text(f"osdi {spice.OSDI}\n")
    out = work / f"{cell}.lib"
    out.unlink(missing_ok=True)
    # the models behind the same shunt as every other deck (char/spice.py): without it ngspice finds
    # no operating point for four devices in series at -40 C, and lctime measures nothing
    # Cold, the delay cells' eight devices in series need more: 1e10 ohm, 70 pA a node, against switching
    # currents of microamps. Timing only; leakage is measured apart (below), with the weak shunt.
    cold = common.corner(node_name, corner)["temp"] < 0
    models = work / "models.inc"
    models.write_text(f"{'.option rshunt=1e10' if cold else spice.SHUNT}\n.include {spice.models(node_name, corner)}\n")
    cmd = [sys.executable, str(HERE / "lctime_run.py"), "--liberty", str(base), "--cell", cell,
           "--spice", str(spice.cells(node_name)), "--include", str(models),
           "--output-loads", numbers(loads), "--slew-times", numbers(s * RAMP for s in slews),
           "--time-step", f"{step:.4g}", "--workingdir", str(work), "--output", str(out)]
    if FUNCTIONS[cell].get("sequential"):
        cmd += ["--related-pin-transition", numbers(s * RAMP for s in clocks)]
    start = time.time()
    env = {**os.environ, "LCTIME_MIN_PERIOD": f"{period:.4g}"}
    done = subprocess.run(cmd, capture_output=True, text=True, cwd=work, env=env)
    (work / "lctime.log").write_text(done.stdout + done.stderr)
    return cell, out if out.exists() else None, time.time() - start


def characterize(node_name, cells=None, corner="tt", jobs=4):
    """lctime on `cells` (None: every timed cell; []: none, merge only), then the
    library merged from every cell timed so far, this run or before."""
    c = common.corner(node_name, corner)
    temp = c["temp"]
    nd = {**common.node(node_name), "vdd": c["vdd"]}
    load(node_name)
    cells = timed() if cells is None else cells
    layout = json.loads((common.ROOT / "cells" / node_name / "layout.json").read_text())
    # every cell in the template, so a run of some cells and the merge agree on the base
    area = {c: layout[c]["area_um2"] for c in FUNCTIONS if c in layout}
    name = library_name(node_name, corner)
    build = HERE / "build" / name
    build.mkdir(parents=True, exist_ok=True)
    with common.timed("characterization", node_name, f"fo4_reference_{corner}_{temp}C") as note:
        ref = spice.fo4(node_name, corner=corner)
        note["note"] = f"FO4 {ref['delay_s'] * 1e12:.2f} ps, Cin {ref['cin_f'] * 1e18:.1f} aF"
    loads = [ref["cin_f"] * k * 1e12 for k in LOAD_STEPS]          # pF
    slews = [ref["slew_s"] * k * 1e9 for k in SLEW_STEPS]          # ns
    clocks = [ref["slew_s"] * k * 1e9 for k in CLOCK_STEPS]        # ns
    step = ref["delay_s"] / STEPS_PER_DELAY
    period = ref["delay_s"] * PERIOD_FO4
    base = build / "template.lib"
    base.write_text(template(name, nd, temp, loads, slews, clocks, area))
    (build / "grid.json").write_text(json.dumps({"loads_pf": loads, "slews_ns": slews, "clock_slews_ns": clocks,
                                                 "time_step_s": step, "min_period_s": period, "fo4": ref}, indent=1))
    with ThreadPoolExecutor(jobs) as pool:
        futures = [pool.submit(run_cell, cell, base, build / "work" / cell, nd, node_name, loads, slews, clocks, step,
                               period, corner) for cell in cells]
        for f in futures:
            cell, lib, seconds = f.result()
            common.log("characterization", node_name, f"lctime_{cell}_{corner}_{temp}C", seconds, 0, 0,
                       "ok" if lib else "failed: see char/build/.../lctime.log")
            print(cell, "ok" if lib else "FAILED", f"{seconds:.0f} s", flush=True)
    # every cell timed so far, this run or before
    parts = {c: build / "work" / c / f"{c}.lib" for c in FUNCTIONS if (build / "work" / c / f"{c}.lib").exists()}
    if not parts:
        return None
    out = HERE / "liberty" / f"{name}.lib"
    out.parent.mkdir(exist_ok=True)
    if len(parts) == 1:
        text = next(iter(parts.values())).read_text()
    else:
        merged = build / "merged.lib"
        merged.unlink(missing_ok=True)
        tool = str(Path(sys.executable).parent / "libertymerge")      # from the venv, with lctime
        subprocess.run([tool, "-b", str(base), "-o", str(merged), "-u", *map(str, parts.values())], check=True)
        text = merged.read_text()
    text = restore_templates(finish(text, slews, clocks), loads, slews, clocks)
    # leakage of every logic cell in the library (timed or not: the ties, a latch lctime can't time)
    leaky = [c for c, f in FUNCTIONS.items() if f["kind"] != "physical" and re.search(rf"cell \({c}\) ", text)]
    with common.timed("characterization", node_name, f"leakage_{corner}_{temp}C") as note:
        with ThreadPoolExecutor(jobs) as pool:
            leaks = list(pool.map(lambda cell: leakage(node_name, cell, corner), leaky))
        for cell, leak in zip(leaky, leaks):
            text = add_leakage(text, cell, leak)
        note["note"] = f"{len(leaky)} cells, every input state"
    out.write_text(text)
    print("wrote", out)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("node", nargs="?", default="7nm")
    p.add_argument("--cells", nargs="*", default=None, help="default: every timed cell; none given: merge only")
    p.add_argument("--corner", default="tt")
    p.add_argument("--jobs", type=int, default=4)
    a = p.parse_args()
    characterize(a.node, a.cells, a.corner, jobs=a.jobs)


if __name__ == "__main__":
    main()
