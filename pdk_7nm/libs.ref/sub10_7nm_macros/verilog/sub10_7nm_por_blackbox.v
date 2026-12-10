// sub10_7nm_por: blackbox for synthesis (see sub10_7nm_por.v for its behaviour).
(* blackbox *)
module sub10_7nm_por (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    output POR_N
);
endmodule
