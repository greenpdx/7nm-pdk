// sub10_7nm_por: power-on reset: POR_N rises once the supply has been above the level for the hold time, and falls when it sags.
// sub10 7nm, a predictive process that no fab makes. A model of what the circuit does,
// with the typical corner's numbers from its simulation (macros/).
`timescale 1ps/1fs
module sub10_7nm_por #(
    parameter real P_HOLD_PS = 2059560550    // typical; the level is 0.41 V, which a logic model cannot show
) (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    output reg POR_N
);
    // POR_N rises P_HOLD_PS after the start of a simulation (the supply is taken as there),
    // and with USE_POWER_PINS falls when VDD is not 1 and rises again P_HOLD_PS after it is.
    initial POR_N = 1'b0;
`ifdef USE_POWER_PINS
    always @(VDD) if (VDD !== 1'b1) POR_N = 1'b0;
    always begin
        wait (VDD === 1'b1 && POR_N === 1'b0);
        #(P_HOLD_PS);
        if (VDD === 1'b1) POR_N = 1'b1;
    end
`else
    initial #(P_HOLD_PS) POR_N = 1'b1;
`endif
endmodule
