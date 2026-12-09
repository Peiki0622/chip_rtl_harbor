// 4-Way Work-Conserving Round-Robin QDI Arbiter & Wormhole Output Port Controller

(* keep_hierarchy = 1 *)
module qdi_mutex2_prio (
    input  logic rst_n,
    input  logic req0,
    input  logic req1,
    output logic gnt0,
    output logic gnt1,
    output logic busy
);
    logic m0, m1;

    always_latch begin
        if (!rst_n || !req0)
            m0 = 1'b0;
        else if (!m1 && !gnt1)
            m0 = 1'b1;
    end

    always_latch begin
        if (!rst_n || !req1 || (m0 && !gnt1))
            m1 = 1'b0;
        else if (!req0 && !m0 && !gnt0)
            m1 = 1'b1;
    end

    qdi_c2_rst u_c0 (.rst_n(rst_n), .a(req0), .b(m0 & (~m1) & (~gnt1)), .q(gnt0));
    qdi_c2_rst u_c1 (.rst_n(rst_n), .a(req1), .b(m1 & (~m0) & (~gnt0)), .q(gnt1));

    assign busy = m0 | m1 | gnt0 | gnt1;
endmodule

(* keep_hierarchy = 1 *)
module qdi_arb4_rr_core (
    input  logic       rst_n,
    input  logic       arb_en,
    input  logic [1:0] rr_t,
    input  logic [1:0] rr_f,
    input  logic [3:0] req,
    output logic [3:0] gnt,
    output logic       arb_busy
);
    logic [3:0] p;
    logic [3:0] r;
    logic [3:0] rq;
    logic       g01_0, g01_1, b01;
    logic       g23_0, g23_1, b23;
    logic       top_01, top_23, btop;
    logic [3:0] g_rank;

    assign p[0] = rr_f[1] & rr_f[0];
    assign p[1] = rr_f[1] & rr_t[0];
    assign p[2] = rr_t[1] & rr_f[0];
    assign p[3] = rr_t[1] & rr_t[0];

    // Rotate requests into priority rank order [0..3]
    assign r[0] = (p[0] & req[0]) | (p[1] & req[1]) | (p[2] & req[2]) | (p[3] & req[3]);
    assign r[1] = (p[0] & req[1]) | (p[1] & req[2]) | (p[2] & req[3]) | (p[3] & req[0]);
    assign r[2] = (p[0] & req[2]) | (p[1] & req[3]) | (p[2] & req[0]) | (p[3] & req[1]);
    assign r[3] = (p[0] & req[3]) | (p[1] & req[0]) | (p[2] & req[1]) | (p[3] & req[2]);

    assign rq[0] = arb_en & r[0];
    assign rq[1] = arb_en & r[1];
    assign rq[2] = arb_en & r[2];
    assign rq[3] = arb_en & r[3];

    // Two-level Seitz mutual-exclusion priority tournament (rank 0 > 1 > 2 > 3)
    qdi_mutex2_prio u_m01 (
        .rst_n (rst_n),
        .req0  (rq[0]),
        .req1  (rq[1]),
        .gnt0  (g01_0),
        .gnt1  (g01_1),
        .busy  (b01)
    );

    qdi_mutex2_prio u_m23 (
        .rst_n (rst_n),
        .req0  (rq[2]),
        .req1  (rq[3]),
        .gnt0  (g23_0),
        .gnt1  (g23_1),
        .busy  (b23)
    );

    qdi_mutex2_prio u_mtop (
        .rst_n (rst_n),
        .req0  (arb_en & (g01_0 | g01_1)),
        .req1  (arb_en & (g23_0 | g23_1)),
        .gnt0  (top_01),
        .gnt1  (top_23),
        .busy  (btop)
    );

    qdi_c2_rst u_g0 (.rst_n(rst_n), .a(arb_en & g01_0), .b(arb_en & top_01), .q(g_rank[0]));
    qdi_c2_rst u_g1 (.rst_n(rst_n), .a(arb_en & g01_1), .b(arb_en & top_01), .q(g_rank[1]));
    qdi_c2_rst u_g2 (.rst_n(rst_n), .a(arb_en & g23_0), .b(arb_en & top_23), .q(g_rank[2]));
    qdi_c2_rst u_g3 (.rst_n(rst_n), .a(arb_en & g23_1), .b(arb_en & top_23), .q(g_rank[3]));

    assign arb_busy = b01 | b23 | btop | (|g_rank);

    // Un-rotate grants back to port indices [0..3]
    assign gnt[0] = (p[0] & g_rank[0]) | (p[1] & g_rank[3]) | (p[2] & g_rank[2]) | (p[3] & g_rank[1]);
    assign gnt[1] = (p[0] & g_rank[1]) | (p[1] & g_rank[0]) | (p[2] & g_rank[3]) | (p[3] & g_rank[2]);
    assign gnt[2] = (p[0] & g_rank[2]) | (p[1] & g_rank[1]) | (p[2] & g_rank[0]) | (p[3] & g_rank[3]);
    assign gnt[3] = (p[0] & g_rank[3]) | (p[1] & g_rank[2]) | (p[2] & g_rank[1]) | (p[3] & g_rank[0]);
endmodule

module qdi_wormhole_output_port #(
    parameter integer FLIT_W      = 17,
    parameter bit     IS_WORMHOLE = 1'b1
) (
    input  logic                rst_n,

    // 4 upstream crossbar lanes targeting this output port
    input  logic [4*FLIT_W-1:0] in_flit_t,
    input  logic [4*FLIT_W-1:0] in_flit_f,
    input  logic [3:0]          in_req,
    output logic [3:0]          in_ack,

    // External 4-phase dual-rail Push output
    output logic [FLIT_W-1:0]   out_flit_t,
    output logic [FLIT_W-1:0]   out_flit_f,
    input  logic                out_ack
);
    localparam integer STATE_W = 5; // {locked[4], cur_port[3:2], rr_ptr[1:0]}
    localparam integer TOTAL_A = 4 + STATE_W + FLIT_W;

    genvar i;

    // 1. 5-bit QDI State Loop: {locked, cur_port[1:0], rr_ptr[1:0]}
    logic [STATE_W-1:0] a_state_t;
    logic [STATE_W-1:0] a_state_f;
    logic [STATE_W-1:0] c_state_t;
    logic [STATE_W-1:0] c_state_f;
    logic               ack_c_out;
    logic               ack_b_out;
    logic               c_out_comp;
    logic               extra_c_en;
    logic               arb_busy;

    assign extra_c_en = ~(|in_ack);

    qdi_state_loop_bc #(
        .WIDTH (STATE_W)
    ) u_out_state_bc (
        .rst_n      (rst_n),
        .a_t        (a_state_t),
        .a_f        (a_state_f),
        .ack_c_in   (ack_c_out),
        .extra_c_en (extra_c_en),
        .ack_b_out  (ack_b_out),
        .c_t        (c_state_t),
        .c_f        (c_state_f),
        .c_comp_out (c_out_comp)
    );

    logic       locked_t,   locked_f;
    logic [1:0] cur_port_t, cur_port_f;
    logic [1:0] rr_ptr_t,   rr_ptr_f;

    assign locked_t   = c_state_t[4];
    assign locked_f   = c_state_f[4];
    assign cur_port_t = c_state_t[3:2];
    assign cur_port_f = c_state_f[3:2];
    assign rr_ptr_t   = c_state_t[1:0];
    assign rr_ptr_f   = c_state_f[1:0];

    // 2. Packet-Head Fair Arbitration vs Mid-Packet Wormhole Lock
    logic       ack_comb_out;
    logic       en_a_out;
    logic       arb_en;
    logic [3:0] arb_gnt;
    logic [3:0] arb_sel_t;
    logic [3:0] arb_sel_f;
    logic [3:0] lock_sel_t;
    logic [3:0] lock_sel_f;
    logic [3:0] raw_sel_t;
    logic [3:0] raw_sel_f;

    assign en_a_out = ~ack_comb_out;
    assign arb_en   = c_out_comp & locked_f & en_a_out;

    qdi_arb4_rr_core u_arb (
        .rst_n    (rst_n),
        .arb_en   (arb_en),
        .rr_t     (rr_ptr_t),
        .rr_f     (rr_ptr_f),
        .req      (in_req),
        .gnt      (arb_gnt),
        .arb_busy (arb_busy)
    );

    assign arb_sel_t[0] = arb_gnt[0];
    assign arb_sel_t[1] = arb_gnt[1];
    assign arb_sel_t[2] = arb_gnt[2];
    assign arb_sel_t[3] = arb_gnt[3];

    assign arb_sel_f[0] = arb_gnt[1] | arb_gnt[2] | arb_gnt[3];
    assign arb_sel_f[1] = arb_gnt[0] | arb_gnt[2] | arb_gnt[3];
    assign arb_sel_f[2] = arb_gnt[0] | arb_gnt[1] | arb_gnt[3];
    assign arb_sel_f[3] = arb_gnt[0] | arb_gnt[1] | arb_gnt[2];

    generate
        if (IS_WORMHOLE) begin : g_wh_lock
            logic [3:0] cp_oh_t;
            logic [3:0] cp_oh_f;
            logic       req_locked;
            logic       lock_go;

            qdi_dr_and2 u_cp0 (.a_t(cur_port_f[1]), .a_f(cur_port_t[1]), .b_t(cur_port_f[0]), .b_f(cur_port_t[0]), .y_t(cp_oh_t[0]), .y_f(cp_oh_f[0]));
            qdi_dr_and2 u_cp1 (.a_t(cur_port_f[1]), .a_f(cur_port_t[1]), .b_t(cur_port_t[0]), .b_f(cur_port_f[0]), .y_t(cp_oh_t[1]), .y_f(cp_oh_f[1]));
            qdi_dr_and2 u_cp2 (.a_t(cur_port_t[1]), .a_f(cur_port_f[1]), .b_t(cur_port_f[0]), .b_f(cur_port_t[0]), .y_t(cp_oh_t[2]), .y_f(cp_oh_f[2]));
            qdi_dr_and2 u_cp3 (.a_t(cur_port_t[1]), .a_f(cur_port_f[1]), .b_t(cur_port_t[0]), .b_f(cur_port_f[0]), .y_t(cp_oh_t[3]), .y_f(cp_oh_f[3]));

            assign req_locked = (cp_oh_t[0] & in_req[0]) |
                                (cp_oh_t[1] & in_req[1]) |
                                (cp_oh_t[2] & in_req[2]) |
                                (cp_oh_t[3] & in_req[3]);
            assign lock_go    = c_out_comp & locked_t & req_locked;

            for (i = 0; i < 4; i = i + 1) begin : g_lsel
                assign lock_sel_t[i] = lock_go & cp_oh_t[i];
                assign lock_sel_f[i] = lock_go & cp_oh_f[i];
            end
        end else begin : g_no_wh
            logic unused_lock_sigs;
            assign unused_lock_sigs = locked_t | (|cur_port_t) | (|cur_port_f);
            assign lock_sel_t = 4'b0000;
            assign lock_sel_f = 4'b0000;
        end
    endgenerate

    assign raw_sel_t = arb_sel_t | lock_sel_t;
    assign raw_sel_f = arb_sel_f | lock_sel_f;

    // 3. 4:1 Positive-Unate Dual-Rail Crossbar Mux & Next State
    logic [FLIT_W-1:0]  mux_flit_t;
    logic [FLIT_W-1:0]  mux_flit_f;
    logic [1:0]         sel_idx_t,  sel_idx_f;
    logic [1:0]         sel_p1_t,   sel_p1_f;
    logic               sel_any;
    logic [STATE_W-1:0] next_st_t,  next_st_f;

    genvar b;
    generate
        for (b = 0; b < FLIT_W; b = b + 1) begin : g_xmux
            assign mux_flit_t[b] = (raw_sel_t[0] & in_flit_t[0*FLIT_W + b]) |
                                   (raw_sel_t[1] & in_flit_t[1*FLIT_W + b]) |
                                   (raw_sel_t[2] & in_flit_t[2*FLIT_W + b]) |
                                   (raw_sel_t[3] & in_flit_t[3*FLIT_W + b]);
            assign mux_flit_f[b] = (raw_sel_t[0] & in_flit_f[0*FLIT_W + b]) |
                                   (raw_sel_t[1] & in_flit_f[1*FLIT_W + b]) |
                                   (raw_sel_t[2] & in_flit_f[2*FLIT_W + b]) |
                                   (raw_sel_t[3] & in_flit_f[3*FLIT_W + b]);
        end
    endgenerate

    assign sel_idx_t[1] = raw_sel_t[2] | raw_sel_t[3];
    assign sel_idx_f[1] = raw_sel_t[0] | raw_sel_t[1];
    assign sel_idx_t[0] = raw_sel_t[1] | raw_sel_t[3];
    assign sel_idx_f[0] = raw_sel_t[0] | raw_sel_t[2];

    assign sel_p1_t[0]  = sel_idx_f[0];
    assign sel_p1_f[0]  = sel_idx_t[0];
    qdi_dr_xor2 u_p1_b1 (
        .a_t (sel_idx_t[1]), .a_f (sel_idx_f[1]),
        .b_t (sel_idx_t[0]), .b_f (sel_idx_f[0]),
        .y_t (sel_p1_t[1]),  .y_f (sel_p1_f[1])
    );

    assign sel_any = |raw_sel_t;

    generate
        if (IS_WORMHOLE) begin : g_wh_next
            // In m_flit, eop is at bit [FLIT_W - 3] = [DATA_W + 6]
            logic       flit_eop_t, flit_eop_f;
            logic [1:0] zero2_t,    zero2_f;
            logic [1:0] nxt_cp_t,   nxt_cp_f;
            logic [1:0] nxt_rr_t,   nxt_rr_f;

            assign flit_eop_t = mux_flit_t[FLIT_W - 3];
            assign flit_eop_f = mux_flit_f[FLIT_W - 3];
            assign zero2_t    = 2'b00;
            assign zero2_f    = {sel_any, sel_any};

            qdi_dr_mux2_vec #(.WIDTH(2)) u_nxt_cp (
                .sel_t (flit_eop_t), .sel_f (flit_eop_f),
                .d0_t  (sel_idx_t),  .d0_f  (sel_idx_f),
                .d1_t  (zero2_t),    .d1_f  (zero2_f),
                .y_t   (nxt_cp_t),   .y_f   (nxt_cp_f)
            );
            qdi_dr_mux2_vec #(.WIDTH(2)) u_nxt_rr (
                .sel_t (flit_eop_t), .sel_f (flit_eop_f),
                .d0_t  (rr_ptr_t),   .d0_f  (rr_ptr_f),
                .d1_t  (sel_p1_t),   .d1_f  (sel_p1_f),
                .y_t   (nxt_rr_t),   .y_f   (nxt_rr_f)
            );

            assign next_st_t = {flit_eop_f, nxt_cp_t, nxt_rr_t};
            assign next_st_f = {flit_eop_t, nxt_cp_f, nxt_rr_f};
        end else begin : g_err_next
            assign next_st_t = {1'b0,    2'b00,               sel_p1_t};
            assign next_st_f = {sel_any, {sel_any, sel_any},  sel_p1_f};
        end
    endgenerate

    // 4. Stage A_out Capture & Output WCHB Stage (physical buffer fanout <= 6)
    localparam integer GRP_SZ = 6;
    localparam integer F_GRPS = (FLIT_W + GRP_SZ - 1) / GRP_SZ;

    logic              rst_local;
    logic              en_a_sel;
    logic              en_a_st;
    logic [F_GRPS-1:0] en_a_f_grp;
    logic [F_GRPS-1:0] rst_f_grp;

    logic [3:0]          a_sel_t;
    logic [3:0]          a_sel_f;
    logic [FLIT_W-1:0]   a_flit_t;
    logic [FLIT_W-1:0]   a_flit_f;
    logic [TOTAL_A-1:0]  a_all_v;
    logic                a_all_comp;
    logic                out_wchb_ack;

    qdi_buf u_rst_loc (.a(rst_n),        .y(rst_local));
    qdi_inv u_en_asel (.a(ack_comb_out), .y(en_a_sel));
    qdi_inv u_en_ast  (.a(ack_comb_out), .y(en_a_st));

    genvar g;
    generate
        for (g = 0; g < F_GRPS; g = g + 1) begin : g_f_buf
            qdi_inv u_en_af  (.a(ack_comb_out), .y(en_a_f_grp[g]));
            qdi_buf u_rst_af (.a(rst_local),    .y(rst_f_grp[g]));
        end
        for (i = 0; i < 4; i = i + 1) begin : g_asel
            qdi_c2_rst u_asel_t (.rst_n(rst_local), .a(raw_sel_t[i]), .b(en_a_sel), .q(a_sel_t[i]));
            qdi_c2_rst u_asel_f (.rst_n(rst_local), .a(raw_sel_f[i]), .b(en_a_sel), .q(a_sel_f[i]));
            assign a_all_v[i] = a_sel_t[i] | a_sel_f[i];
        end
        for (b = 0; b < STATE_W; b = b + 1) begin : g_ast
            qdi_c2_rst u_ast_t (.rst_n(rst_local), .a(next_st_t[b]), .b(en_a_st), .q(a_state_t[b]));
            qdi_c2_rst u_ast_f (.rst_n(rst_local), .a(next_st_f[b]), .b(en_a_st), .q(a_state_f[b]));
            assign a_all_v[4 + b] = a_state_t[b] | a_state_f[b];
        end
        for (b = 0; b < FLIT_W; b = b + 1) begin : g_aflit
            qdi_c2_rst u_af_t (.rst_n(rst_f_grp[b / GRP_SZ]), .a(mux_flit_t[b]), .b(en_a_f_grp[b / GRP_SZ]), .q(a_flit_t[b]));
            qdi_c2_rst u_af_f (.rst_n(rst_f_grp[b / GRP_SZ]), .a(mux_flit_f[b]), .b(en_a_f_grp[b / GRP_SZ]), .q(a_flit_f[b]));
            assign a_all_v[4 + STATE_W + b] = a_flit_t[b] | a_flit_f[b];
        end
    endgenerate

    qdi_comp_tree #(
        .WIDTH    (TOTAL_A),
        .INIT_ONE (1'b0)
    ) u_a_comp (
        .rst_n (rst_n),
        .din   (a_all_v),
        .dout  (a_all_comp)
    );

    qdi_c2_rst u_ack_c_out (
        .rst_n (rst_n),
        .a     (c_out_comp),
        .b     (a_all_comp),
        .q     (ack_c_out)
    );

    generate
        for (i = 0; i < 4; i = i + 1) begin : g_in_ack
            qdi_c2_rst u_iack (
                .rst_n (rst_n),
                .a     (in_req[i]),
                .b     (a_sel_t[i] & a_all_comp),
                .q     (in_ack[i])
            );
        end
    endgenerate

    qdi_wchb_stage #(
        .WIDTH (FLIT_W)
    ) u_out_wchb (
        .rst_n   (rst_n),
        .in_t    (a_flit_t),
        .in_f    (a_flit_f),
        .ack_out (out_wchb_ack),
        .out_t   (out_flit_t),
        .out_f   (out_flit_f),
        .ack_in  (out_ack)
    );

    logic ack_comb_raw;

    qdi_c2_rst u_ack_comb_raw (
        .rst_n (rst_n),
        .a     (ack_b_out),
        .b     (out_wchb_ack),
        .q     (ack_comb_raw)
    );

    qdi_c2_rst u_ack_comb_out (
        .rst_n (rst_n),
        .a     (ack_comb_raw | arb_busy),
        .b     (ack_comb_raw),
        .q     (ack_comb_out)
    );
endmodule
