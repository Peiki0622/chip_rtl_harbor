`timescale 1ps/1ps

module qdi_jitter_dlatch #(
    parameter integer DLY   = 7,
    parameter bit     EN_HI = 1'b1,
    parameter bit     HAS_R = 1'b0,
    parameter bit     R_HI  = 1'b1,
    parameter bit     R_VAL = 1'b0,
    parameter bit     HAS_S = 1'b0,
    parameter bit     S_HI  = 1'b1
) (
    input  logic E,
    input  logic R,
    input  logic S,
    input  logic D,
    output wire  Q
);
    logic q_int;
    wire  r_act = HAS_R ? (R_HI ? (R === 1'b1) : (R === 1'b0)) : 1'b0;
    wire  s_act = HAS_S ? (S_HI ? (S === 1'b1) : (S === 1'b0)) : 1'b0;
    wire  e_act = EN_HI ? (E === 1'b1) : (E === 1'b0);

    always @(*) begin
        if (r_act)
            q_int = R_VAL;
        else if (s_act)
            q_int = 1'b1;
        else if (e_act)
            q_int = D;
    end

    assign #(DLY) Q = q_int;
endmodule
