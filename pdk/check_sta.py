"""Stage 7's demo: OpenSTA reads the node's Liberty without a warning, and Yosys maps
two designs onto it that OpenSTA then times (no wires):

- `demo`, ptm22's check design: two 8-bit registers added into a 9-bit register and an
  8-bit counter, with an asynchronous reset;
- `counter32`, the spec's 32-bit counter, with a synchronous reset and enable.

For each: cells, area, the worst path and the fastest clock it meets.

Usage: python3 -m pdk.check_sta [node]
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402

DESIGNS = {
    "demo": """
module demo (input clk, input rst_n, input [7:0] a, input [7:0] b,
             output reg [8:0] sum, output reg [7:0] count);
  reg [7:0] ra, rb;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin ra <= 0; rb <= 0; sum <= 0; count <= 0; end
    else begin ra <= a; rb <= b; sum <= ra + rb; count <= count + 1; end
endmodule
""",
    "counter32": """
module counter32 (input clk, input rst_n, input en, output reg [31:0] q);
  always @(posedge clk)
    if (!rst_n) q <= 0;
    else if (en) q <= q + 1;
endmodule
""",
}


def library(node_name):
    libs = sorted((common.ROOT / f"pdk_{node_name}/libs.ref/sub10_{node_name}_sc/lib").glob("*_tt_*_25c.lib"))
    if not libs:
        raise SystemExit("no tt 25 C Liberty: run char.characterize and pdk.package first")
    return libs[0]


def run(command, work, script=None):
    if script is not None:
        (work / "script.tcl").write_text(script)
        command = [*command, "script.tcl"]
    done = subprocess.run(command, cwd=work, capture_output=True, text=True)
    return done.returncode, done.stdout + done.stderr


def troubles(text):
    return [line.strip() for line in text.splitlines() if re.search(r"\b(warning|error)\b", line, re.I)]


def main():
    node_name = sys.argv[1] if len(sys.argv) > 1 else "7nm"
    lib = library(node_name)
    bad = 0
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        code, said = run(["sta", "-no_splash", "-exit"], work, f"read_liberty {lib}\nexit\n")
        trouble = troubles(said)
        bad += bool(code or trouble)
        print(f"OpenSTA reads {lib.name}: {'no warnings' if not (code or trouble) else '; '.join(trouble[:5])}")
        for top, verilog in DESIGNS.items():
            (work / f"{top}.v").write_text(verilog)
            code, said = run(["yosys", "-p", (
                f"read_verilog {top}.v; synth -top {top}; dfflibmap -liberty {lib}; abc -liberty {lib}; "
                "hilomap -singleton -hicell TIEHI_X1 HI -locell TIELO_X1 LO; "
                "opt_clean -purge; insbuf -buf BUF_X1 A X; splitnets -ports; opt_clean; "
                f"tee -o {top}_stat.txt stat -liberty {lib}; write_verilog -noattr {top}_mapped.v")], work)
            if code or not (work / f"{top}_mapped.v").exists():
                print(f"{top}: Yosys could not map it:\n{said[-1500:]}")
                bad += 1
                continue
            stat = (work / f"{top}_stat.txt").read_text()
            cells = re.findall(r"^\s+(\d+)\s+[\d.E+-]*\s*cells$", stat, re.M) or \
                re.findall(r"Number of cells:\s+(\d+)", stat)
            area = re.search(r"Chip area for (?:top )?module .*?:\s+([\d.]+)", stat)
            flops = sum(int(n) for n in re.findall(r"^\s+(\d+)\s+(?:[\d.E+-]+\s+)?DFFR?_X1\s*$", stat, re.M)) or \
                sum(int(n) for n in re.findall(r"DFFR?_X1\s+(\d+)", stat))
            script = f"""read_liberty {lib}
read_verilog {top}_mapped.v
link_design {top}
create_clock -name clk -period 1 [get_ports clk]
set_input_delay 0 -clock clk [delete_from_list [all_inputs] [get_ports clk]]
set_output_delay 0 -clock clk [all_outputs]
set_load 0.0005 [all_outputs]
report_checks -path_delay max -digits 5
report_checks -path_delay min -digits 5
exit
"""
            code, said = run(["sta", "-no_splash", "-exit"], work, script)
            slacks = [float(s) for s in re.findall(r"^\s*(-?[\d.]+)\s+slack", said, re.M)]
            arrival = re.findall(r"^\s*(-?[\d.]+)\s+data arrival time", said, re.M)
            trouble = troubles(said)
            if code or len(slacks) < 2 or trouble:
                bad += 1
                print(f"{top}: OpenSTA could not time it: {'; '.join(trouble[:5]) or said[-800:]}")
                continue
            setup, hold = slacks
            print(f"{top}: {cells[0] if cells else '?'} cells ({flops} flip-flops), "
                  f"{float(area.group(1)) if area else float('nan'):.3f} um^2; worst path "
                  f"{float(arrival[0]) * 1000:.1f} ps, hold slack {hold * 1000:.1f} ps: "
                  f"Fmax {1 / (1 - setup):.2f} GHz (no wires)")
            out = common.ROOT / "results" / f"{top}_{node_name}_sta.txt"
            out.write_text(stat + "\n" + said)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
