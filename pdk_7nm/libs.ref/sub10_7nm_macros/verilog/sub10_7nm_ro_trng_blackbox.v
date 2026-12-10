// sub10_7nm_ro_trng: blackbox for synthesis (see sub10_7nm_ro_trng.v for its behaviour).
(* blackbox *)
module sub10_7nm_ro_trng (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input EN,
    output RO0,
    output RO1
);
endmodule
