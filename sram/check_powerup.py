"""Check the memory model's power-up against the numbers it was built from.

Runs the macro's Verilog model in Icarus Verilog (iverilog, vvp) with +puf_seed:

- one chip powered up 100 times: the share of cells that came up the same every
  time and the share that differ between two power-ups, against what the cells'
  offset spread and the noise (sram/7nm/powerup.json) give;
- ones and zeros balanced; two instances in one design, and two seeds, differ in
  about half their cells; the same seed gives the same chip in a new run;
- no noise: every power-up the same. No +puf_seed: the memory comes up as x;
- the model still reads and writes, and a write survives until the next power-up.

    python3 -m sram.check_powerup
"""
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

from . import views as V

UPS = 100

TB = """`timescale 1ns / 1ps
module tb;
  reg CLK = 0, EN0 = 0, WE0 = 0, EN1 = 0;
  reg [3:0] WM0 = 0; reg [8:0] A0 = 0, A1 = 0; reg [31:0] DIN0 = 0;
  wire [31:0] DOUT0, DOUT1, DB0, DB1;
  NAME a (.CLK(CLK), .EN0(EN0), .WE0(WE0), .WM0(WM0), .A0(A0), .DIN0(DIN0), .DOUT0(DOUT0), .EN1(EN1), .A1(A1), .DOUT1(DOUT1));
  NAME b (.CLK(CLK), .EN0(1'b0), .WE0(1'b0), .WM0(4'b0), .A0(9'b0), .DIN0(32'b0), .DOUT0(DB0), .EN1(1'b0), .A1(9'b0), .DOUT1(DB1));
  always #1 CLK = ~CLK;
  reg [31:0] first [0:WORDS-1], last [0:WORDS-1];
  reg [7:0] ones [0:CELLS-1];
  integer u, w, i, same, flips, n1, ab, xs, bad;
  reg [31:0] d;
  task step; begin @(posedge CLK); #0.1; end endtask
  initial begin
    #0.5;
    n1 = 0; ab = 0; xs = 0; flips = 0; bad = 0;
    for (i = 0; i < CELLS; i = i + 1) ones[i] = 0;
    for (w = 0; w < WORDS; w = w + 1) begin
      first[w] = a.mem[w]; last[w] = a.mem[w];
      d = a.mem[w] ^ b.mem[w];
      for (i = 0; i < 32; i = i + 1) begin
        if (a.mem[w][i] === 1'bx) xs = xs + 1;
        if (a.mem[w][i] === 1'b1) n1 = n1 + 1;
        if (d[i] === 1'b1) ab = ab + 1;
      end
    end
    $writememh(OUTFILE, a.mem);
    // a write holds, and reads on both ports see it
    EN0 = 1; WE0 = 1; WM0 = 4'hF; A0 = 5; DIN0 = 32'hDEADBEEF; step;
    WE0 = 0; EN1 = 1; A1 = 5; step;
    if (DOUT0 !== 32'hDEADBEEF || DOUT1 !== 32'hDEADBEEF) bad = bad + 1;
    EN0 = 0; EN1 = 0; step;
    if (a.mem[5] !== 32'hDEADBEEF) bad = bad + 1;
    // the supply switched off and on, UPS times
    for (u = 0; u < UPS; u = u + 1) begin
      a.power_up;
      for (w = 0; w < WORDS; w = w + 1) begin
        d = a.mem[w] ^ last[w];
        for (i = 0; i < 32; i = i + 1) begin
          if (a.mem[w][i] === 1'b1) ones[32 * w + i] = ones[32 * w + i] + 1;
          if (u > 0 && d[i] === 1'b1) flips = flips + 1;
        end
        last[w] = a.mem[w];
      end
    end
    same = 0;
    for (i = 0; i < CELLS; i = i + 1) if (ones[i] == 0 || ones[i] == UPS) same = same + 1;
    $display("RESULT xs=%0d ones=%0d ab=%0d same=%0d flips=%0d bad=%0d", xs, n1, ab, same, flips, bad);
    $finish;
  end
endmodule
"""


def run(tmp, model, out, *plus):
    tb = TB.replace("NAME", V.NAME).replace("CELLS", str(V.WORDS * V.BITS)).replace("WORDS", str(V.WORDS)).replace("UPS", str(UPS)).replace("OUTFILE", f'"{out}"')
    (tmp / "tb.v").write_text(tb)
    subprocess.run(["iverilog", "-g2005", "-o", str(tmp / "tb.vvp"), str(tmp / "tb.v"), str(model)], check=True)
    said = subprocess.run(["vvp", "-n", str(tmp / "tb.vvp"), *plus], capture_output=True, text=True, check=True).stdout
    line = next(l for l in said.splitlines() if l.startswith("RESULT"))
    return {k: int(v) for k, v in (p.split("=") for p in line.split()[1:])}


def bits(path):
    words = [w for w in Path(path).read_text().split() if not w.startswith(("//", "@"))]
    return "".join(f"{int(w, 16):032b}" for w in words)


def expected(sigma, noise):
    """The share of cells the same in all UPS power-ups, and the share differing between two, for normal offsets."""
    if noise == 0:
        return 1.0, 0.0
    same = diff = 0.0
    n = 4001
    for k in range(n):
        x = (k / (n - 1) - 0.5) * 12
        wgt = math.exp(-x * x / 2) / math.sqrt(2 * math.pi) * 12 / (n - 1)
        p = 0.5 * (1 + math.erf(x * sigma / noise / math.sqrt(2)))
        same += wgt * (p ** UPS + (1 - p) ** UPS)
        diff += wgt * 2 * p * (1 - p)
    return same, diff


def main():
    model = V.OUT / "verilog" / f"{V.NAME}.v"
    up = json.loads((V.HERE / V.NODE / "powerup.json").read_text())["model"]
    cells = V.WORDS * V.BITS
    fails = []

    def check(what, ok, value):
        print(f"  {'ok  ' if ok else 'FAIL'} {what}: {value}")
        if not ok:
            fails.append(what)

    with tempfile.TemporaryDirectory(prefix="powerup_") as tmp:
        tmp = Path(tmp)
        r = run(tmp, model, tmp / "s1.hex", "+puf_seed=1")
        same, diff = expected(up["offset_sigma_mv"], up["noise_mv"])
        check("no x with +puf_seed", r["xs"] == 0, r["xs"])
        check("ones", abs(r["ones"] / cells - 0.5) < 0.02, f"{r['ones'] / cells:.3f}")
        check("two instances differ", abs(r["ab"] / cells - 0.5) < 0.02, f"{r['ab'] / cells:.3f}")
        got = r["same"] / cells
        check(f"same in all {UPS} power-ups", abs(got - same) < 0.02, f"{got:.3f} (the numbers give {same:.3f})")
        got = r["flips"] / cells / (UPS - 1)
        check("differ between two power-ups", abs(got - diff) < 0.005, f"{got:.4f} (the numbers give {diff:.4f})")
        check("reads, writes, a write holds", r["bad"] == 0, r["bad"])
        run(tmp, model, tmp / "s1b.hex", "+puf_seed=1")
        check("same seed, same chip", bits(tmp / "s1.hex") == bits(tmp / "s1b.hex"), "identical" if bits(tmp / "s1.hex") == bits(tmp / "s1b.hex") else "differ")
        run(tmp, model, tmp / "s1k.hex", "+puf_seed=1", "+puf_power_up=2")
        d = sum(x != y for x, y in zip(bits(tmp / "s1.hex"), bits(tmp / "s1k.hex"))) / cells
        check("another power-up of the chip in a new run", abs(d - diff) < 0.01 and d > 0, f"{d:.4f} differ")
        run(tmp, model, tmp / "s2.hex", "+puf_seed=2")
        d = sum(x != y for x, y in zip(bits(tmp / "s1.hex"), bits(tmp / "s2.hex"))) / cells
        check("two seeds differ", abs(d - 0.5) < 0.02, f"{d:.3f}")
        r = run(tmp, model, tmp / "q.hex", "+puf_seed=1", "+puf_noise_mv=0")
        check("no noise, every power-up the same", r["same"] == cells and r["flips"] == 0, f"{r['same'] / cells:.3f}")
        r = run(tmp, model, tmp / "x.hex")
        check("no +puf_seed, all x", r["xs"] == cells, r["xs"])
    print("POWER-UP MODEL " + ("OK" if not fails else "BAD: " + ", ".join(fails)))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
