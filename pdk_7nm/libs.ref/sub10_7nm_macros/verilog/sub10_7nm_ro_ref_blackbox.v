// sub10_7nm_ro_ref: blackbox for synthesis (see sub10_7nm_ro_ref.v for its behaviour).
(* blackbox *)
module sub10_7nm_ro_ref (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input EN,
    output CLK
);
endmodule
