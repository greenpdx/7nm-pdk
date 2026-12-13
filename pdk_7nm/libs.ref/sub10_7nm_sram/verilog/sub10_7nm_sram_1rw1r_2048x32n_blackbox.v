// sub10_7nm_sram_1rw1r_2048x32n: blackbox for synthesis (see sub10_7nm_sram_1rw1r_2048x32n.v for its behaviour).
(* blackbox *)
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
    output [31:0] DOUT0,
    input EN1,
    input [10:0] A1,
    output [31:0] DOUT1
);
endmodule
