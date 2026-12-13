// sub10_7nm_sram_1rw1r_2048x32n: 2048 words x 32 bits, two ports on one clock, on sub10 7nm (a
// predictive process: no fab makes it).
// Port 0 reads and writes: on CLK's rising edge with EN0 high, WE0 high
// writes DIN0 to A0 where WM0 is high (WM0[m]: bits 8m+7 to 8m), WE0 low reads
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
// power-up (random bits). The numbers are the drawn cell's (sram/views_native.py).
//   +puf_seed=S       the chip: the same S gives the same cells every time, and
//                     every instance of the macro in the design has its own
//   +puf_noise_mv=N   the noise's standard deviation (default 6.3 mV at 25 C;
//                     more for a cold chip or a low supply, 0 for none)
//   +puf_power_up=K   which power-up this run is, so that runs differ in noise
// power_up is also a task: a test bench calls it (through the instance's path)
// to switch the supply off and on within a run. A reset of the chip is not a
// power-up, and leaves the memory as it is.
`timescale 1ns / 1ps
module sub10_7nm_sram_1rw1r_2048x32n (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input CLK,
    input EN0,
    input WE0,
    input [3:0] WM0,
    input [10:0] A0,
    input [31:0] DIN0,
    output reg [31:0] DOUT0,
    input EN1,
    input [10:0] A1,
    output reg [31:0] DOUT1
);
  parameter OFFSET_UV = 27140;   // the cells' offsets' spread, uV
  parameter BIAS_UV = 0;       // their mean, uV (0: the cell's two halves are equal)
  parameter NOISE_UV = 6300;     // thermal noise at a storage node, sqrt(kT / C), uV
  reg [31:0] mem [0:2047];
  integer m;
  reg [31:0] word;

  integer puf_seed, puf_noise_uv, puf_chip, puf_cell, puf_draw, puf_w, puf_b, puf_v;
  reg puf_on;
  reg [8 * 256 - 1:0] puf_path;
  task power_up;
    begin
      puf_cell = puf_chip;   // the cells' offsets: the same draws at every power-up
      for (puf_w = 0; puf_w < 2048; puf_w = puf_w + 1) begin
        for (puf_b = 0; puf_b < 32; puf_b = puf_b + 1) begin
          puf_v = $dist_normal(puf_cell, BIAS_UV, OFFSET_UV);
          if (puf_noise_uv > 0) puf_v = puf_v + $dist_normal(puf_draw, 0, puf_noise_uv);
          word[puf_b] = puf_on ? (puf_v > 0) : 1'bx;
        end
        mem[puf_w] = word;
      end
      DOUT0 = {32{1'bx}};
      DOUT1 = {32{1'bx}};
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
        for (m = 0; m < 4; m = m + 1)
          if (WM0[m]) word[8 * m +: 8] = DIN0[8 * m +: 8];
        mem[A0] <= word;
        DOUT0 <= {32{1'bx}};
      end else begin
        DOUT0 <= mem[A0];
      end
    end
    if (EN1) begin
      if (EN0 && WE0 && A0 == A1) DOUT1 <= {32{1'bx}};
      else DOUT1 <= mem[A1];
    end
  end
endmodule
