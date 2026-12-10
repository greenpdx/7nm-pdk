// sub10_7nm_ro_ref: a ring oscillator and a divider by 1024: a reference clock near 1 MHz.
// sub10 7nm, a predictive process that no fab makes. A model of what the circuit does,
// with the typical corner's numbers from its simulation (macros/).
`timescale 1ps/1fs
module sub10_7nm_ro_ref #(
    parameter real P_PERIOD_PS = 1005644.8    // typical; 1461009 slow, 779048 fast
) (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input EN,
    output reg CLK
);
    // CLK is low while EN is low and first rises half a period after EN.
    initial CLK = 1'b0;
    always @(EN) if (EN !== 1'b1) CLK = 1'b0;
    always begin
        wait (EN === 1'b1);
        #(P_PERIOD_PS / 2.0);
        if (EN === 1'b1) CLK = ~CLK;
    end
endmodule
