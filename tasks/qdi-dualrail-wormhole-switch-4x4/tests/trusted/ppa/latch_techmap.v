// Complete Yosys gate-level latch & SR technology map onto SKY130HD standard cells.

module \$_DLATCH_P_ (input E, input D, output Q);
    sky130_fd_sc_hd__dlxtp_1 _TECHMAP_REPLACE_ (.D(D), .GATE(E), .Q(Q));
endmodule

module \$_DLATCH_N_ (input E, input D, output Q);
    sky130_fd_sc_hd__dlxtn_1 _TECHMAP_REPLACE_ (.D(D), .GATE_N(E), .Q(Q));
endmodule

module \$_DLATCH_PP0_ (input E, input R, input D, output Q);
    wire rst_b = ~R;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(D), .GATE(E), .RESET_B(rst_b), .Q(Q));
endmodule

module \$_DLATCH_PN0_ (input E, input R, input D, output Q);
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(D), .GATE(E), .RESET_B(R), .Q(Q));
endmodule

module \$_DLATCH_NP0_ (input E, input R, input D, output Q);
    wire rst_b = ~R;
    sky130_fd_sc_hd__dlrtn_1 _TECHMAP_REPLACE_ (.D(D), .GATE_N(E), .RESET_B(rst_b), .Q(Q));
endmodule

module \$_DLATCH_NN0_ (input E, input R, input D, output Q);
    sky130_fd_sc_hd__dlrtn_1 _TECHMAP_REPLACE_ (.D(D), .GATE_N(E), .RESET_B(R), .Q(Q));
endmodule

module \$_DLATCH_PP1_ (input E, input R, input D, output Q);
    wire d_n = ~D;
    wire r_b = ~R;
    wire q_n;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(d_n), .GATE(E), .RESET_B(r_b), .Q(q_n));
    assign Q = ~q_n;
endmodule

module \$_DLATCH_PN1_ (input E, input R, input D, output Q);
    wire d_n = ~D;
    wire q_n;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(d_n), .GATE(E), .RESET_B(R), .Q(q_n));
    assign Q = ~q_n;
endmodule

module \$_DLATCH_NP1_ (input E, input R, input D, output Q);
    wire d_n = ~D;
    wire r_b = ~R;
    wire q_n;
    sky130_fd_sc_hd__dlrtn_1 _TECHMAP_REPLACE_ (.D(d_n), .GATE_N(E), .RESET_B(r_b), .Q(q_n));
    assign Q = ~q_n;
endmodule

module \$_DLATCH_NN1_ (input E, input R, input D, output Q);
    wire d_n = ~D;
    wire q_n;
    sky130_fd_sc_hd__dlrtn_1 _TECHMAP_REPLACE_ (.D(d_n), .GATE_N(E), .RESET_B(R), .Q(q_n));
    assign Q = ~q_n;
endmodule

module \$_DLATCHSR_PPP_ (input E, input S, input R, input D, output Q);
    wire d_s = S | D;
    wire g_s = E | S;
    wire r_b = ~R;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(d_s), .GATE(g_s), .RESET_B(r_b), .Q(Q));
endmodule

module \$_DLATCHSR_PNP_ (input E, input S, input R, input D, output Q);
    wire s_act = ~S;
    wire d_s = s_act | D;
    wire g_s = E | s_act;
    wire r_b = ~R;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(d_s), .GATE(g_s), .RESET_B(r_b), .Q(Q));
endmodule

module \$_DLATCHSR_PPN_ (input E, input S, input R, input D, output Q);
    wire d_s = S | D;
    wire g_s = E | S;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(d_s), .GATE(g_s), .RESET_B(R), .Q(Q));
endmodule

module \$_DLATCHSR_PNN_ (input E, input S, input R, input D, output Q);
    wire s_act = ~S;
    wire d_s = s_act | D;
    wire g_s = E | s_act;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(d_s), .GATE(g_s), .RESET_B(R), .Q(Q));
endmodule

module \$_DLATCHSR_NPP_ (input E, input S, input R, input D, output Q);
    wire d_s = S | D;
    wire g_s = (~E) | S;
    wire r_b = ~R;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(d_s), .GATE(g_s), .RESET_B(r_b), .Q(Q));
endmodule

module \$_DLATCHSR_NNP_ (input E, input S, input R, input D, output Q);
    wire s_act = ~S;
    wire d_s = s_act | D;
    wire g_s = (~E) | s_act;
    wire r_b = ~R;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(d_s), .GATE(g_s), .RESET_B(r_b), .Q(Q));
endmodule

module \$_DLATCHSR_NPN_ (input E, input S, input R, input D, output Q);
    wire d_s = S | D;
    wire g_s = (~E) | S;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(d_s), .GATE(g_s), .RESET_B(R), .Q(Q));
endmodule

module \$_DLATCHSR_NNN_ (input E, input S, input R, input D, output Q);
    wire s_act = ~S;
    wire d_s = s_act | D;
    wire g_s = (~E) | s_act;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(d_s), .GATE(g_s), .RESET_B(R), .Q(Q));
endmodule

module \$_SR_PP_ (input S, input R, output Q);
    wire r_b = ~R;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(1'b1), .GATE(S), .RESET_B(r_b), .Q(Q));
endmodule

module \$_SR_PN_ (input S, input R, output Q);
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(1'b1), .GATE(S), .RESET_B(R), .Q(Q));
endmodule

module \$_SR_NP_ (input S, input R, output Q);
    wire s_act = ~S;
    wire r_b = ~R;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(1'b1), .GATE(s_act), .RESET_B(r_b), .Q(Q));
endmodule

module \$_SR_NN_ (input S, input R, output Q);
    wire s_act = ~S;
    sky130_fd_sc_hd__dlrtp_1 _TECHMAP_REPLACE_ (.D(1'b1), .GATE(s_act), .RESET_B(R), .Q(Q));
endmodule
