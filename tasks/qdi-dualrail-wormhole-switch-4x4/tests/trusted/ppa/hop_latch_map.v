// Unit-hop synchronous stepping map for asynchronous latches & SR cells on `$global_clock`
// (`run_ppa.py` wires `$ff` cells to input port `ppa_hop_clk` for deterministic hop counting).

module \$_DLATCH_P_ (input E, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (E) q_ff <= D;
    assign Q = q_ff;
endmodule

module \$_DLATCH_N_ (input E, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (!E) q_ff <= D;
    assign Q = q_ff;
endmodule

module \$_DLATCH_PP0_ (input E, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (R) q_ff <= 1'b0; else if (E) q_ff <= D;
    assign Q = R ? 1'b0 : q_ff;
endmodule

module \$_DLATCH_PN0_ (input E, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (!R) q_ff <= 1'b0; else if (E) q_ff <= D;
    assign Q = (!R) ? 1'b0 : q_ff;
endmodule

module \$_DLATCH_NP0_ (input E, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (R) q_ff <= 1'b0; else if (!E) q_ff <= D;
    assign Q = R ? 1'b0 : q_ff;
endmodule

module \$_DLATCH_NN0_ (input E, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (!R) q_ff <= 1'b0; else if (!E) q_ff <= D;
    assign Q = (!R) ? 1'b0 : q_ff;
endmodule

module \$_DLATCH_PP1_ (input E, input R, input D, output Q);
    reg q_ff = 1'b1;
    always @($global_clock) if (R) q_ff <= 1'b1; else if (E) q_ff <= D;
    assign Q = R ? 1'b1 : q_ff;
endmodule

module \$_DLATCH_PN1_ (input E, input R, input D, output Q);
    reg q_ff = 1'b1;
    always @($global_clock) if (!R) q_ff <= 1'b1; else if (E) q_ff <= D;
    assign Q = (!R) ? 1'b1 : q_ff;
endmodule

module \$_DLATCH_NP1_ (input E, input R, input D, output Q);
    reg q_ff = 1'b1;
    always @($global_clock) if (R) q_ff <= 1'b1; else if (!E) q_ff <= D;
    assign Q = R ? 1'b1 : q_ff;
endmodule

module \$_DLATCH_NN1_ (input E, input R, input D, output Q);
    reg q_ff = 1'b1;
    always @($global_clock) if (!R) q_ff <= 1'b1; else if (!E) q_ff <= D;
    assign Q = (!R) ? 1'b1 : q_ff;
endmodule

module \$_DLATCHSR_PPP_ (input E, input S, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (R) q_ff <= 1'b0; else if (S) q_ff <= 1'b1; else if (E) q_ff <= D;
    assign Q = R ? 1'b0 : (S ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_PNP_ (input E, input S, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (R) q_ff <= 1'b0; else if (!S) q_ff <= 1'b1; else if (E) q_ff <= D;
    assign Q = R ? 1'b0 : ((!S) ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_PPN_ (input E, input S, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (!R) q_ff <= 1'b0; else if (S) q_ff <= 1'b1; else if (E) q_ff <= D;
    assign Q = (!R) ? 1'b0 : (S ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_PNN_ (input E, input S, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (!R) q_ff <= 1'b0; else if (!S) q_ff <= 1'b1; else if (E) q_ff <= D;
    assign Q = (!R) ? 1'b0 : ((!S) ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_NPP_ (input E, input S, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (R) q_ff <= 1'b0; else if (S) q_ff <= 1'b1; else if (!E) q_ff <= D;
    assign Q = R ? 1'b0 : (S ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_NNP_ (input E, input S, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (R) q_ff <= 1'b0; else if (!S) q_ff <= 1'b1; else if (!E) q_ff <= D;
    assign Q = R ? 1'b0 : ((!S) ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_NPN_ (input E, input S, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (!R) q_ff <= 1'b0; else if (S) q_ff <= 1'b1; else if (!E) q_ff <= D;
    assign Q = (!R) ? 1'b0 : (S ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_NNN_ (input E, input S, input R, input D, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (!R) q_ff <= 1'b0; else if (!S) q_ff <= 1'b1; else if (!E) q_ff <= D;
    assign Q = (!R) ? 1'b0 : ((!S) ? 1'b1 : q_ff);
endmodule

module \$_SR_PP_ (input S, input R, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (R) q_ff <= 1'b0; else if (S) q_ff <= 1'b1;
    assign Q = R ? 1'b0 : (S ? 1'b1 : q_ff);
endmodule

module \$_SR_PN_ (input S, input R, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (!R) q_ff <= 1'b0; else if (S) q_ff <= 1'b1;
    assign Q = (!R) ? 1'b0 : (S ? 1'b1 : q_ff);
endmodule

module \$_SR_NP_ (input S, input R, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (R) q_ff <= 1'b0; else if (!S) q_ff <= 1'b1;
    assign Q = R ? 1'b0 : ((!S) ? 1'b1 : q_ff);
endmodule

module \$_SR_NN_ (input S, input R, output Q);
    reg q_ff = 1'b0;
    always @($global_clock) if (!R) q_ff <= 1'b0; else if (!S) q_ff <= 1'b1;
    assign Q = (!R) ? 1'b0 : ((!S) ? 1'b1 : q_ff);
endmodule
