// sub10_7nm_dco: a ring oscillator whose speed CODE sets, and a divider by 32.
// sub10 7nm, a predictive process that no fab makes. A model of what the circuit does,
// with the typical corner's numbers from its simulation (macros/).
`timescale 1ps/1fs
module sub10_7nm_dco #(
    parameter real P_RING_PS = 425.107,    // the ring's period at CODE 0, typical
    parameter real P_STEP_PS = 5.6969,    // more for each step of CODE
    parameter integer P_DIVIDE = 32
) (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input EN,
    input [6:0] CODE,
    output reg CLK
);
    // CLK's period is P_DIVIDE x (P_RING_PS + P_STEP_PS x code). CODE is taken in when CLK
    // falls, so it comes from flip-flops on CLK's rising edge and has half a period to arrive.
    reg [6:0] code;
    initial begin CLK = 1'b0; code = 0; end
    always @(EN) if (EN !== 1'b1) begin CLK = 1'b0; code = 0; end
    always begin
        wait (EN === 1'b1);
        #(P_DIVIDE * (P_RING_PS + P_STEP_PS * code) / 2.0);
        if (EN === 1'b1) begin
            CLK = ~CLK;
            if (CLK === 1'b0) code = CODE;
        end
    end
endmodule
