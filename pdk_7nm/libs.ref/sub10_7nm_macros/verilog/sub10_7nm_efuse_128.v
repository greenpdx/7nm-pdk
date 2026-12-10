// sub10_7nm_efuse_128: 128 electrical fuses, read one bit at a time, programmed one bit at a time from the VQPS supply.
// sub10 7nm, a predictive process that no fab makes. A model of what the circuit does,
// with the typical corner's numbers from its simulation (macros/).
`timescale 1ps/1fs
module sub10_7nm_efuse_128 #(
    parameter P_INIT = "",              // a $readmemb file of the bits, one a line
    parameter integer P_BLOW_CLKS = 200  // clocks PROG must be held: 5 us at 40 MHz
) (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input CLK,
    input [6:0] ADDR,
    input SENSE,
    input PROG,
    output reg BIT,
    input VQPS
);
    // SENSE high at a clock edge: BIT is fuse ADDR after that edge. PROG high for P_BLOW_CLKS
    // edges in a row with one ADDR and VQPS high: that fuse is blown, for good. A fuse cannot
    // be made whole again. +fuses=<file> loads the bits; +fuse_weak=<n> makes fuse n read
    // 0 after it is programmed, to test what a design does when a fuse fails to blow.
    reg [127:0] fuses;
    reg [127:0] image [0:0];
    reg [1023:0] file;
    integer weak_at, held;
    reg [6:0] last;
    initial begin
        fuses = 0; held = 0; weak_at = -1; BIT = 1'b0; last = 0;
        if (P_INIT != "") begin $readmemb(P_INIT, image); fuses = image[0]; end
        if ($value$plusargs("fuses=%s", file)) begin $readmemb(file, image); fuses = image[0]; end
        if (!$value$plusargs("fuse_weak=%d", weak_at)) weak_at = -1;
    end
    always @(posedge CLK) begin
        if (SENSE) BIT <= fuses[ADDR];
        if (PROG && VQPS === 1'b1 && (held == 0 || ADDR == last)) begin
            held = held + 1;
            if (held >= P_BLOW_CLKS && ADDR != weak_at) fuses[ADDR] = 1'b1;
        end else held = 0;
        last <= ADDR;
    end
endmodule
