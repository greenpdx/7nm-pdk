// sub10_7nm_ro_trng: two ring oscillators that run free of each other, for a sampler to take random bits from.
// sub10 7nm, a predictive process that no fab makes. A model of what the circuit does,
// with the typical corner's numbers from its simulation (macros/).
`timescale 1ps/1fs
module sub10_7nm_ro_trng #(
    parameter real P_PERIOD0_PS = 88.995,
    parameter real P_PERIOD1_PS = 131.307,
    parameter real P_JITTER0_FS = 268.1,   // of one period, from thermal noise (macros/ring.py)
    parameter real P_JITTER1_FS = 308.6,
    parameter integer P_SEED = 1
) (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input EN,
    output reg RO0,
    output reg RO1
);
    // Each ring's every half period carries its own random part: the model of the jitter
    // a sampler draws its bits from. A simulation's bits are pseudo-random, from P_SEED.
    integer seed0, seed1;
    initial begin RO0 = 1'b0; RO1 = 1'b0; seed0 = P_SEED; seed1 = P_SEED + 7919; end
    always @(EN) if (EN !== 1'b1) begin RO0 = 1'b0; RO1 = 1'b0; end
    always begin
        wait (EN === 1'b1);
        #(P_PERIOD0_PS / 2.0 + $dist_normal(seed0, 0, 1000000) * 1.0e-9 * P_JITTER0_FS * 0.7071);
        if (EN === 1'b1) RO0 = ~RO0;
    end
    always begin
        wait (EN === 1'b1);
        #(P_PERIOD1_PS / 2.0 + $dist_normal(seed1, 0, 1000000) * 1.0e-9 * P_JITTER1_FS * 0.7071);
        if (EN === 1'b1) RO1 = ~RO1;
    end
endmodule
