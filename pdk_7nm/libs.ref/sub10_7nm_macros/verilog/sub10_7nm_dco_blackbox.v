// sub10_7nm_dco: blackbox for synthesis (see sub10_7nm_dco.v for its behaviour).
(* blackbox *)
module sub10_7nm_dco (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input EN,
    input [6:0] CODE,
    output CLK
);
endmodule
