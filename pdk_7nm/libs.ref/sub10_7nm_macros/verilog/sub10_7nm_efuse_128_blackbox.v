// sub10_7nm_efuse_128: blackbox for synthesis (see sub10_7nm_efuse_128.v for its behaviour).
(* blackbox *)
module sub10_7nm_efuse_128 (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input CLK,
    input [6:0] ADDR,
    input SENSE,
    input PROG,
    output BIT,
    input VQPS
);
endmodule
