"""Checks of the macros' views (macros/views.py):

    python3 -m macros.check_views

  models    every Verilog model and blackbox compiles (iverilog), and a testbench finds each
            model doing what its macro does: the oscillators' periods, the DCO's period
            against CODE, the reset's hold, and the fuse array reading, programming only with
            VQPS, never un-programming, and +fuse_weak
  liberty   OpenSTA reads every Liberty file without a warning
  lef       every pin of the blackbox is in the LEF, and the GDS has the same outline
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from macros import bench as B
from macros import views

TB = r"""`timescale 1ps/1fs
module tb;
    reg en = 0, clk = 0, sense = 0, prog = 0, vqps = 0;
    reg [6:0] code = 0, addr = 0;
    wire ref_clk, ro0, ro1, dco_clk, por_n, fuse_bit;
    integer fails = 0;
    real t0, t1, p0, p127;
    sub10_7nm_ro_ref u_ref (.EN(en), .CLK(ref_clk));
    sub10_7nm_ro_trng u_trng (.EN(en), .RO0(ro0), .RO1(ro1));
    sub10_7nm_dco u_dco (.EN(en), .CODE(code), .CLK(dco_clk));
    sub10_7nm_por #(.P_HOLD_PS(2000000)) u_por (.POR_N(por_n));    // a short hold, for the test
    sub10_7nm_efuse_128 #(.P_BLOW_CLKS(8)) u_fuse (.CLK(clk), .ADDR(addr), .SENSE(sense), .PROG(prog), .BIT(fuse_bit), .VQPS(vqps));
    always #12500 clk = ~clk;
    task check(input ok, input [511:0] what);
        begin if (!ok) begin fails = fails + 1; $display("FAILED %0s", what); end end
    endtask
    function near(input real a, input real b);      // within a part in a million: times are rounded to 1 fs
        begin near = (a - b < 1e-6 * b) && (b - a < 1e-6 * b); if (!near) $display("  %f against %f", a, b); end
    endfunction
    task period(output real p);
        begin @(posedge dco_clk); t0 = $realtime; @(posedge dco_clk); p = $realtime - t0; end
    endtask
    task read(input [6:0] a, input want);
        begin @(negedge clk); addr = a; sense = 1; @(negedge clk); sense = 0;
              check(fuse_bit === want, "fuse read"); end
    endtask
    task blow(input [6:0] a, input integer clocks);
        begin @(negedge clk); addr = a; prog = 1; repeat (clocks) @(negedge clk); prog = 0; @(negedge clk); end
    endtask
    integer n0, n1;
    always @(posedge ro0) n0 = n0 + 1;
    always @(posedge ro1) n1 = n1 + 1;
    initial begin
        n0 = 0; n1 = 0;
        check(por_n === 1'b0 && ref_clk === 1'b0 && dco_clk === 1'b0, "outputs low at the start");
        #1000 en = 1;
        // the fuse array
        read(5, 0);
        blow(5, 12); read(5, 0);                 // VQPS low: nothing
        vqps = 1; blow(5, 4); read(5, 0);        // too short
        blow(5, 12); read(5, 1); read(6, 0);
        blow(9, 12); read(9, WEAK); read(5, 1);  // 9 is the weak one when +fuse_weak=9
        vqps = 0;
        // the DCO
        period(p0); period(p0);
        code = 127; period(p127); period(p127); period(p127);
        check(near(p0, u_dco.P_DIVIDE * u_dco.P_RING_PS), "DCO period at code 0");
        check(near(p127, u_dco.P_DIVIDE * (u_dco.P_RING_PS + 127 * u_dco.P_STEP_PS)), "DCO period at code 127");
        // the rings: so many periods in 100 ns
        n0 = 0; n1 = 0; #100000;
        check(n0 > 0.98 * 100000 / u_trng.P_PERIOD0_PS && n0 < 1.02 * 100000 / u_trng.P_PERIOD0_PS + 1, "RO0 period");
        check(n1 > 0.98 * 100000 / u_trng.P_PERIOD1_PS && n1 < 1.02 * 100000 / u_trng.P_PERIOD1_PS + 1, "RO1 period");
        // the reference and the reset
        @(posedge ref_clk); t0 = $realtime; @(posedge ref_clk);
        check(near($realtime - t0, u_ref.P_PERIOD_PS), "reference period");
        check(por_n === 1'b1 && $realtime > u_por.P_HOLD_PS, "reset released after its hold");
        en = 0; #10;
        check(ref_clk === 1'b0 && dco_clk === 1'b0 && ro0 === 1'b0, "outputs low without EN");
        if (fails == 0) $display("MODELS OK");
        $finish;
    end
    initial begin #(u_por.P_HOLD_PS - 10); check(por_n === 1'b0, "reset held"); end
endmodule
"""


def models():
    v = views.OUT / "verilog"
    names = [views.name(m) for m in views.macros()]
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        for n in names:
            r = subprocess.run(["iverilog", "-g2012", "-o", f"{tmp}/bb", str(v / f"{n}_blackbox.v")], capture_output=True, text=True)
            ok &= r.returncode == 0
            if r.returncode:
                print(n, "blackbox:", r.stderr)
        for weak, plus in (("1'b1", []), ("1'b0", ["+fuse_weak=9"])):
            Path(tmp, "tb.v").write_text(TB.replace("WEAK", weak))
            r = subprocess.run(["iverilog", "-g2012", "-o", f"{tmp}/tb", f"{tmp}/tb.v"] + [str(v / f"{n}.v") for n in names],
                               capture_output=True, text=True)
            if r.returncode:
                print(r.stderr)
                return False
            r = subprocess.run(["vvp", f"{tmp}/tb"] + plus, capture_output=True, text=True)
            good = "MODELS OK" in r.stdout
            print("models", " ".join(plus) or "(no plusarg)", "OK" if good else "FAILED\n" + r.stdout + r.stderr)
            ok &= good
    return ok


def liberty():
    libs = sorted((views.OUT / "lib").glob("*.lib"))
    script = "\n".join(f"read_liberty {p}" for p in libs) + "\nexit\n"
    r = subprocess.run(["sta", "-no_init", "-no_splash", "-exit", "/dev/stdin"], input=script, capture_output=True, text=True)
    text = r.stdout + r.stderr
    ok = r.returncode == 0 and not re.search(r"warning|error", text, re.I)
    print(f"liberty: {len(libs)} files read by OpenSTA", "OK" if ok else "FAILED\n" + text)
    return ok


def lef():
    import klayout.db as db
    ok = True
    for macro, m in views.macros().items():
        n = views.name(macro)
        text = (views.OUT / "lef" / f"{n}.lef").read_text()
        pins = set(re.findall(r"^  PIN (\S+)", text, re.M))
        want = {"VDD", "VSS"}
        for p, kind, width in m["pins"]:
            want |= {f"{p}[{i}]" for i in range(width)} if width else {p}
        w, h = (float(x) for x in re.search(r"SIZE (\S+) BY (\S+)", text).groups())
        ly = db.Layout()
        ly.read(str(views.OUT / "gds" / f"{n}.gds"))
        box = ly.top_cell().dbbox()
        good = pins == want and abs(box.width() - w) < 1e-6 and abs(box.height() - h) < 1e-6
        ok &= good
        if not good:
            print(n, "LEF or GDS FAILED", sorted(pins ^ want), (w, h), (box.width(), box.height()))
    print("lef and gds", "OK" if ok else "FAILED")
    return ok


if __name__ == "__main__":
    results = [models(), liberty(), lef()]
    print("MACRO VIEWS OK" if all(results) else "MACRO VIEWS FAILED")
    sys.exit(0 if all(results) else 1)
