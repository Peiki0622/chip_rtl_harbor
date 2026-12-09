// Per-Input-Port QDI Elastic Pipeline, Header Decoder, CRC-8 Engine, Error Drainer & 1-to-6 Demux

module qdi_input_engine #(
    parameter integer DATA_W       = 8,
    parameter [3:0]   PORT_EN_MASK = 4'b1111,
    parameter [1:0]   PORT_ID      = 2'd0,
    parameter integer FIFO_STAGES  = 6
) (
    input  logic                      rst_n,

    // Upstream 4-phase dual-rail Push input
    input  logic [DATA_W+7:0]         s_flit_t,
    input  logic [DATA_W+7:0]         s_flit_f,
    output logic                      s_ack,

    // 4 downstream port request/data/ack channels (M_FLIT_W = DATA_W + 9)
    output logic [4*(DATA_W+9)-1:0]   tx_m_t,
    output logic [4*(DATA_W+9)-1:0]   tx_m_f,
    output logic [3:0]                tx_m_req,
    input  logic [3:0]                tx_m_ack,

    // Error audit request/data/ack channel (ERR_W = 10)
    output logic [9:0]                tx_err_t,
    output logic [9:0]                tx_err_f,
    output logic                      tx_err_req,
    input  logic                      tx_err_ack
);
    localparam integer S_FLIT_W = DATA_W + 8;
    localparam integer M_FLIT_W = DATA_W + 9;
    localparam integer ERR_W    = 10;
    localparam integer STATE_W  = 17;

    // 1. Input WCHB Elastic FIFO
    logic [S_FLIT_W-1:0] f_t;
    logic [S_FLIT_W-1:0] f_f;
    logic                in_comp;
    logic                ack_a;

    qdi_wchb_fifo #(
        .WIDTH  (S_FLIT_W),
        .STAGES (FIFO_STAGES)
    ) u_in_fifo (
        .rst_n    (rst_n),
        .in_t     (s_flit_t),
        .in_f     (s_flit_f),
        .ack_out  (s_ack),
        .out_t    (f_t),
        .out_f    (f_f),
        .out_comp (in_comp),
        .ack_in   (ack_a)
    );

    // Unpack incoming flit fields: {sop, eop, dst[1:0], ttl[3:0], data[DATA_W-1:0]}
    // Buffer high-fanout sop/eop rails to keep latch output load low
    logic              sop_t,     sop_f;
    logic              sop_crc_t, sop_crc_f;
    logic              eop_t,     eop_f;
    logic              eop_st_t,  eop_st_f;
    logic [1:0]        dst_t,     dst_f;
    logic [3:0]        ttl_t,     ttl_f;
    logic [DATA_W-1:0] dat_t,     dat_f;

    qdi_buf u_sop_t0 (.a(f_t[DATA_W + 7]), .y(sop_t));
    qdi_buf u_sop_f0 (.a(f_f[DATA_W + 7]), .y(sop_f));
    qdi_buf u_sop_t1 (.a(f_t[DATA_W + 7]), .y(sop_crc_t));
    qdi_buf u_sop_f1 (.a(f_f[DATA_W + 7]), .y(sop_crc_f));
    qdi_buf u_eop_t0 (.a(f_t[DATA_W + 6]), .y(eop_t));
    qdi_buf u_eop_f0 (.a(f_f[DATA_W + 6]), .y(eop_f));
    qdi_buf u_eop_t1 (.a(f_t[DATA_W + 6]), .y(eop_st_t));
    qdi_buf u_eop_f1 (.a(f_f[DATA_W + 6]), .y(eop_st_f));
    assign dst_t = f_t[DATA_W + 5 : DATA_W + 4];
    assign dst_f = f_f[DATA_W + 5 : DATA_W + 4];
    assign ttl_t = f_t[DATA_W + 3 : DATA_W];
    assign ttl_f = f_f[DATA_W + 3 : DATA_W];
    assign dat_t = f_t[DATA_W - 1 : 0];
    assign dat_f = f_f[DATA_W - 1 : 0];

    // 2. 17-bit QDI State Loop: {saved_is_err[16], saved_dst[15:14], saved_err_flags[13:12], saved_cnt[11:8], saved_crc[7:0]}
    logic [STATE_W-1:0]  a_state_t;
    logic [STATE_W-1:0]  a_state_f;
    logic [STATE_W-1:0]  c_state_t;
    logic [STATE_W-1:0]  c_state_f;
    logic                ack_b;
    logic                c_comp;

    qdi_state_loop_bc #(
        .WIDTH (STATE_W)
    ) u_state_bc (
        .rst_n      (rst_n),
        .a_t        (a_state_t),
        .a_f        (a_state_f),
        .ack_c_in   (ack_a),
        .extra_c_en (1'b1),
        .ack_b_out  (ack_b),
        .c_t        (c_state_t),
        .c_f        (c_state_f),
        .c_comp_out (c_comp)
    );

    logic       saved_is_err_t,    saved_is_err_f;
    logic [1:0] saved_dst_t,       saved_dst_f;
    logic [1:0] saved_err_flags_t, saved_err_flags_f;
    logic [3:0] saved_cnt_t,       saved_cnt_f;
    logic [7:0] saved_crc_t,       saved_crc_f;

    assign saved_is_err_t    = c_state_t[16];
    assign saved_is_err_f    = c_state_f[16];
    assign saved_dst_t       = c_state_t[15:14];
    assign saved_dst_f       = c_state_f[15:14];
    assign saved_err_flags_t = c_state_t[13:12];
    assign saved_err_flags_f = c_state_f[13:12];
    assign saved_cnt_t       = c_state_t[11:8];
    assign saved_cnt_f       = c_state_f[11:8];
    assign saved_crc_t       = c_state_t[7:0];
    assign saved_crc_f       = c_state_f[7:0];

    // 3. Monotonic Dual-Rail Header Decode & Datapath
    logic go_valid;
    assign go_valid = in_comp & c_comp;

    // Dual-rail constants gated by go_valid
    logic [3:0] mask_const_t, mask_const_f;
    logic [3:0] zero4_t,      zero4_f;
    logic [7:0] zero8_t,      zero8_f;
    logic [STATE_W-1:0] zero_st_t, zero_st_f;
    logic [1:0] src_id_t,     src_id_f;

    genvar b;
    generate
        for (b = 0; b < 4; b = b + 1) begin : g_mconst
            assign mask_const_t[b] = PORT_EN_MASK[b] ? go_valid : 1'b0;
            assign mask_const_f[b] = PORT_EN_MASK[b] ? 1'b0     : go_valid;
            assign zero4_t[b]      = 1'b0;
            assign zero4_f[b]      = go_valid;
        end
        for (b = 0; b < 8; b = b + 1) begin : g_z8
            assign zero8_t[b] = 1'b0;
            assign zero8_f[b] = go_valid;
        end
        for (b = 0; b < STATE_W; b = b + 1) begin : g_zst
            assign zero_st_t[b] = 1'b0;
            assign zero_st_f[b] = go_valid;
        end
        for (b = 0; b < 2; b = b + 1) begin : g_pid
            assign src_id_t[b] = PORT_ID[b] ? go_valid : 1'b0;
            assign src_id_f[b] = PORT_ID[b] ? 1'b0     : go_valid;
        end
    endgenerate

    // Lookup PORT_EN_MASK[dst]
    logic en01_t, en01_f;
    logic en23_t, en23_f;
    logic port_en_t, port_en_f;
    logic port_dis_t, port_dis_f;

    qdi_dr_mux2_vec #(.WIDTH(1)) u_en01 (
        .sel_t(dst_t[0]), .sel_f(dst_f[0]),
        .d0_t(mask_const_t[0]), .d0_f(mask_const_f[0]),
        .d1_t(mask_const_t[1]), .d1_f(mask_const_f[1]),
        .y_t(en01_t), .y_f(en01_f)
    );
    qdi_dr_mux2_vec #(.WIDTH(1)) u_en23 (
        .sel_t(dst_t[0]), .sel_f(dst_f[0]),
        .d0_t(mask_const_t[2]), .d0_f(mask_const_f[2]),
        .d1_t(mask_const_t[3]), .d1_f(mask_const_f[3]),
        .y_t(en23_t), .y_f(en23_f)
    );
    qdi_dr_mux2_vec #(.WIDTH(1)) u_en_dst (
        .sel_t(dst_t[1]), .sel_f(dst_f[1]),
        .d0_t(en01_t), .d0_f(en01_f),
        .d1_t(en23_t), .d1_f(en23_f),
        .y_t(port_en_t), .y_f(port_en_f)
    );
    assign port_dis_t = port_en_f;
    assign port_dis_f = port_en_t;

    // Check ttl == 4'd0
    logic tz01_t, tz01_f;
    logic tz23_t, tz23_f;
    logic ttl_zero_t, ttl_zero_f;

    qdi_dr_and2 u_tz01 (.a_t(ttl_f[0]), .a_f(ttl_t[0]), .b_t(ttl_f[1]), .b_f(ttl_t[1]), .y_t(tz01_t),     .y_f(tz01_f));
    qdi_dr_and2 u_tz23 (.a_t(ttl_f[2]), .a_f(ttl_t[2]), .b_t(ttl_f[3]), .b_f(ttl_t[3]), .y_t(tz23_t),     .y_f(tz23_f));
    qdi_dr_and2 u_tz   (.a_t(tz01_t),   .a_f(tz01_f),   .b_t(tz23_t),   .b_f(tz23_f),   .y_t(ttl_zero_t), .y_f(ttl_zero_f));

    // Head-flit error classification
    logic       head_is_err_t,    head_is_err_f;
    logic [1:0] head_err_flags_t, head_err_flags_f;

    qdi_dr_or2 u_herr (
        .a_t(port_dis_t), .a_f(port_dis_f),
        .b_t(ttl_zero_t), .b_f(ttl_zero_f),
        .y_t(head_is_err_t), .y_f(head_is_err_f)
    );
    assign head_err_flags_t = {port_dis_t, ttl_zero_t};
    assign head_err_flags_f = {port_dis_f, ttl_zero_f};

    // Select active packet context by sop
    logic       cur_is_err_t,    cur_is_err_f;
    logic [1:0] cur_dst_t,       cur_dst_f;
    logic [1:0] cur_err_flags_t, cur_err_flags_f;
    logic [3:0] cur_cnt_t,       cur_cnt_f;
    logic [7:0] crc_seed_t,      crc_seed_f;

    qdi_dr_mux2_vec #(.WIDTH(1)) u_cur_err (
        .sel_t(sop_t), .sel_f(sop_f),
        .d0_t(saved_is_err_t), .d0_f(saved_is_err_f),
        .d1_t(head_is_err_t),  .d1_f(head_is_err_f),
        .y_t(cur_is_err_t),    .y_f(cur_is_err_f)
    );
    qdi_dr_mux2_vec #(.WIDTH(2)) u_cur_dst (
        .sel_t(sop_t), .sel_f(sop_f),
        .d0_t(saved_dst_t), .d0_f(saved_dst_f),
        .d1_t(dst_t),       .d1_f(dst_f),
        .y_t(cur_dst_t),    .y_f(cur_dst_f)
    );
    qdi_dr_mux2_vec #(.WIDTH(2)) u_cur_ef (
        .sel_t(sop_t), .sel_f(sop_f),
        .d0_t(saved_err_flags_t), .d0_f(saved_err_flags_f),
        .d1_t(head_err_flags_t),  .d1_f(head_err_flags_f),
        .y_t(cur_err_flags_t),    .y_f(cur_err_flags_f)
    );
    qdi_dr_mux2_vec #(.WIDTH(4)) u_cur_cnt (
        .sel_t(sop_t), .sel_f(sop_f),
        .d0_t(saved_cnt_t), .d0_f(saved_cnt_f),
        .d1_t(zero4_t),     .d1_f(zero4_f),
        .y_t(cur_cnt_t),    .y_f(cur_cnt_f)
    );
    qdi_dr_mux2_vec #(.WIDTH(8)) u_crc_seed (
        .sel_t(sop_crc_t), .sel_f(sop_crc_f),
        .d0_t(saved_crc_t), .d0_f(saved_crc_f),
        .d1_t(zero8_t),     .d1_f(zero8_f),
        .y_t(crc_seed_t),   .y_f(crc_seed_f)
    );

    // TTL decrement on sop == 1 only; pass through on sop == 0
    logic [3:0] ttl_dec_t, ttl_dec_f;
    logic [3:0] out_ttl_t, out_ttl_f;

    qdi_dr_dec4 u_ttl_dec (.a_t(ttl_t), .a_f(ttl_f), .y_t(ttl_dec_t), .y_f(ttl_dec_f));
    qdi_dr_mux2_vec #(.WIDTH(4)) u_out_ttl (
        .sel_t(sop_t), .sel_f(sop_f),
        .d0_t(ttl_t),     .d0_f(ttl_f),
        .d1_t(ttl_dec_t), .d1_f(ttl_dec_f),
        .y_t(out_ttl_t),  .y_f(out_ttl_f)
    );

    // CRC-8/SMBus update & tail crc_ok
    logic [7:0] crc_after_t, crc_after_f;
    logic [3:0] cz_l1_t, cz_l1_f;
    logic [1:0] cz_l2_t, cz_l2_f;
    logic       crc_zero_t, crc_zero_f;
    logic       out_crc_ok_t, out_crc_ok_f;

    qdi_crc8_flit_dr #(
        .DATA_W (DATA_W)
    ) u_crc (
        .crc_in_t  (crc_seed_t),
        .crc_in_f  (crc_seed_f),
        .data_t    (dat_t),
        .data_f    (dat_f),
        .crc_out_t (crc_after_t),
        .crc_out_f (crc_after_f)
    );

    generate
        for (b = 0; b < 4; b = b + 1) begin : g_cz1
            qdi_dr_and2 u_cz1 (
                .a_t(crc_after_f[2*b]),     .a_f(crc_after_t[2*b]),
                .b_t(crc_after_f[2*b + 1]), .b_f(crc_after_t[2*b + 1]),
                .y_t(cz_l1_t[b]),           .y_f(cz_l1_f[b])
            );
        end
        for (b = 0; b < 2; b = b + 1) begin : g_cz2
            qdi_dr_and2 u_cz2 (
                .a_t(cz_l1_t[2*b]),     .a_f(cz_l1_f[2*b]),
                .b_t(cz_l1_t[2*b + 1]), .b_f(cz_l1_f[2*b + 1]),
                .y_t(cz_l2_t[b]),       .y_f(cz_l2_f[b])
            );
        end
    endgenerate
    qdi_dr_and2 u_cz_top (.a_t(cz_l2_t[0]), .a_f(cz_l2_f[0]), .b_t(cz_l2_t[1]), .b_f(cz_l2_f[1]), .y_t(crc_zero_t),   .y_f(crc_zero_f));
    qdi_dr_and2 u_crc_ok (.a_t(eop_t),      .a_f(eop_f),      .b_t(crc_zero_t), .b_f(crc_zero_f), .y_t(out_crc_ok_t), .y_f(out_crc_ok_f));

    // Next state computation (reset cleanly to 0 on eop == 1)
    logic [3:0]         cnt_inc_t,   cnt_inc_f;
    logic [STATE_W-1:0] hold_st_t,   hold_st_f;
    logic [STATE_W-1:0] next_st_t,   next_st_f;

    qdi_dr_inc4 u_cnt_inc (.a_t(cur_cnt_t), .a_f(cur_cnt_f), .y_t(cnt_inc_t), .y_f(cnt_inc_f));

    assign hold_st_t = {cur_is_err_t, cur_dst_t, cur_err_flags_t, cnt_inc_t, crc_after_t};
    assign hold_st_f = {cur_is_err_f, cur_dst_f, cur_err_flags_f, cnt_inc_f, crc_after_f};

    qdi_dr_mux2_vec #(.WIDTH(STATE_W)) u_next_st (
        .sel_t(eop_st_t), .sel_f(eop_st_f),
        .d0_t(hold_st_t), .d0_f(hold_st_f),
        .d1_t(zero_st_t), .d1_f(zero_st_f),
        .y_t(next_st_t),  .y_f(next_st_f)
    );

    // 4. 6-Way Mutually Exclusive Destination Decode
    logic [3:0] dst_eq_t, dst_eq_f;
    logic [5:0] br_sel_t, br_sel_f;

    qdi_dr_and2 u_deq0 (.a_t(cur_dst_f[1]), .a_f(cur_dst_t[1]), .b_t(cur_dst_f[0]), .b_f(cur_dst_t[0]), .y_t(dst_eq_t[0]), .y_f(dst_eq_f[0]));
    qdi_dr_and2 u_deq1 (.a_t(cur_dst_f[1]), .a_f(cur_dst_t[1]), .b_t(cur_dst_t[0]), .b_f(cur_dst_f[0]), .y_t(dst_eq_t[1]), .y_f(dst_eq_f[1]));
    qdi_dr_and2 u_deq2 (.a_t(cur_dst_t[1]), .a_f(cur_dst_f[1]), .b_t(cur_dst_f[0]), .b_f(cur_dst_t[0]), .y_t(dst_eq_t[2]), .y_f(dst_eq_f[2]));
    qdi_dr_and2 u_deq3 (.a_t(cur_dst_t[1]), .a_f(cur_dst_f[1]), .b_t(cur_dst_t[0]), .b_f(cur_dst_f[0]), .y_t(dst_eq_t[3]), .y_f(dst_eq_f[3]));

    generate
        for (b = 0; b < 4; b = b + 1) begin : g_br_m
            qdi_dr_and2 u_br_m (
                .a_t(cur_is_err_f), .a_f(cur_is_err_t),
                .b_t(dst_eq_t[b]),  .b_f(dst_eq_f[b]),
                .y_t(br_sel_t[b]),  .y_f(br_sel_f[b])
            );
        end
    endgenerate
    qdi_dr_and2 u_br_err   (.a_t(cur_is_err_t), .a_f(cur_is_err_f), .b_t(eop_t), .b_f(eop_f), .y_t(br_sel_t[4]), .y_f(br_sel_f[4]));
    qdi_dr_and2 u_br_drain (.a_t(cur_is_err_t), .a_f(cur_is_err_f), .b_t(eop_f), .b_f(eop_t), .y_t(br_sel_t[5]), .y_f(br_sel_f[5]));

    // Candidate payloads
    logic [M_FLIT_W-1:0] cand_m_t,   cand_m_f;
    logic [ERR_W-1:0]    cand_err_t, cand_err_f;

    assign cand_m_t   = {out_crc_ok_t, sop_t, eop_t, dst_t, out_ttl_t, dat_t};
    assign cand_m_f   = {out_crc_ok_f, sop_f, eop_f, dst_f, out_ttl_f, dat_f};
    assign cand_err_t = {src_id_t, cur_dst_t, cur_err_flags_t, cur_cnt_t};
    assign cand_err_f = {src_id_f, cur_dst_f, cur_err_flags_f, cur_cnt_f};

    // 5. Stage A Output Latches & Strong QDI Completion (2-level physical buffer fanout <= 6)
    localparam integer GRP_SZ    = 6;
    localparam integer ST_GRPS   = (STATE_W  + GRP_SZ - 1) / GRP_SZ;
    localparam integer M_GRPS    = (M_FLIT_W + GRP_SZ - 1) / GRP_SZ;
    localparam integer ERR_GRPS  = (ERR_W    + GRP_SZ - 1) / GRP_SZ;

    logic               rst_local;
    logic               ack_comb;
    logic [5:0]         en_a_br_n;
    logic [5:0]         go_br;
    logic [ST_GRPS-1:0] en_a_st_grp;
    logic [ST_GRPS-1:0] go_st_grp;
    logic [ST_GRPS-1:0] rst_st_grp;
    logic [ERR_GRPS-1:0] en_a_err_grp;
    logic [ERR_GRPS-1:0] rst_err_grp;
    logic               en_a_drain;

    logic [STATE_W-1:0] a_st_v;
    logic               a_state_comp;
    logic               drain_tok;
    logic               any_br_comp;
    logic               a_outputs_comp;
    logic               inputs_c;
    logic               any_br_ack;

    qdi_buf u_rst_loc (.a(rst_n), .y(rst_local));

    genvar g, j;
    generate
        for (g = 0; g < 6; g = g + 1) begin : g_br_buf
            qdi_buf      u_en_br (.a(ack_comb), .y(en_a_br_n[g]));
            qdi_and2_buf u_go_br (.a(in_comp),  .b(c_comp), .y(go_br[g]));
        end
        for (g = 0; g < ST_GRPS; g = g + 1) begin : g_st_buf
            qdi_inv u_en_st  (.a(en_a_br_n[5]), .y(en_a_st_grp[g]));
            qdi_buf u_go_st  (.a(go_br[5]),     .y(go_st_grp[g]));
            qdi_buf u_rst_st (.a(rst_local),    .y(rst_st_grp[g]));
        end
        for (g = 0; g < ERR_GRPS; g = g + 1) begin : g_err_buf
            qdi_inv u_en_err  (.a(en_a_br_n[4]), .y(en_a_err_grp[g]));
            qdi_buf u_rst_err (.a(rst_local),    .y(rst_err_grp[g]));
        end

        for (b = 0; b < STATE_W; b = b + 1) begin : g_a_st
            qdi_c2_rst u_ast_t (.rst_n(rst_st_grp[b / GRP_SZ]), .a(go_st_grp[b / GRP_SZ] & next_st_t[b]), .b(en_a_st_grp[b / GRP_SZ]), .q(a_state_t[b]));
            qdi_c2_rst u_ast_f (.rst_n(rst_st_grp[b / GRP_SZ]), .a(go_st_grp[b / GRP_SZ] & next_st_f[b]), .b(en_a_st_grp[b / GRP_SZ]), .q(a_state_f[b]));
            assign a_st_v[b] = a_state_t[b] | a_state_f[b];
        end
    endgenerate

    qdi_comp_tree #(.WIDTH(STATE_W), .INIT_ONE(1'b0)) u_ast_comp (
        .rst_n (rst_local),
        .din   (a_st_v),
        .dout  (a_state_comp)
    );

    generate
        for (j = 0; j < 4; j = j + 1) begin : g_tx_m
            logic [M_GRPS-1:0]   en_m_grp;
            logic [M_GRPS-1:0]   sel_m_grp;
            logic [M_GRPS-1:0]   rst_m_grp;
            logic                rst_mc;
            logic [M_FLIT_W-1:0] m_lane_t;
            logic [M_FLIT_W-1:0] m_lane_f;
            logic [M_FLIT_W-1:0] m_lane_v;

            qdi_buf u_rst_mc (.a(rst_local), .y(rst_mc));

            for (g = 0; g < M_GRPS; g = g + 1) begin : g_m_buf
                qdi_inv      u_en_m  (.a(en_a_br_n[j]), .y(en_m_grp[g]));
                qdi_and2_buf u_sel_m (.a(go_br[j]),     .b(br_sel_t[j]), .y(sel_m_grp[g]));
                qdi_buf      u_rst_m (.a(rst_mc),       .y(rst_m_grp[g]));
            end

            for (b = 0; b < M_FLIT_W; b = b + 1) begin : g_mb
                qdi_c2_rst u_mt (.rst_n(rst_m_grp[b / GRP_SZ]), .a(sel_m_grp[b / GRP_SZ] & cand_m_t[b]), .b(en_m_grp[b / GRP_SZ]), .q(m_lane_t[b]));
                qdi_c2_rst u_mf (.rst_n(rst_m_grp[b / GRP_SZ]), .a(sel_m_grp[b / GRP_SZ] & cand_m_f[b]), .b(en_m_grp[b / GRP_SZ]), .q(m_lane_f[b]));
                assign m_lane_v[b] = m_lane_t[b] | m_lane_f[b];
            end

            assign tx_m_t[j*M_FLIT_W +: M_FLIT_W] = m_lane_t;
            assign tx_m_f[j*M_FLIT_W +: M_FLIT_W] = m_lane_f;

            qdi_comp_tree #(.WIDTH(M_FLIT_W), .INIT_ONE(1'b0)) u_m_comp (
                .rst_n (rst_mc),
                .din   (m_lane_v),
                .dout  (tx_m_req[j])
            );
        end
    endgenerate

    logic [ERR_W-1:0]    err_v;
    logic [ERR_GRPS-1:0] sel_err_grp;
    generate
        for (g = 0; g < ERR_GRPS; g = g + 1) begin : g_esel_buf
            qdi_and2_buf u_esel (.a(go_br[4]), .b(br_sel_t[4]), .y(sel_err_grp[g]));
        end
        for (b = 0; b < ERR_W; b = b + 1) begin : g_tx_err
            qdi_c2_rst u_et (.rst_n(rst_err_grp[b / GRP_SZ]), .a(sel_err_grp[b / GRP_SZ] & cand_err_t[b]), .b(en_a_err_grp[b / GRP_SZ]), .q(tx_err_t[b]));
            qdi_c2_rst u_ef (.rst_n(rst_err_grp[b / GRP_SZ]), .a(sel_err_grp[b / GRP_SZ] & cand_err_f[b]), .b(en_a_err_grp[b / GRP_SZ]), .q(tx_err_f[b]));
            assign err_v[b] = tx_err_t[b] | tx_err_f[b];
        end
    endgenerate

    qdi_comp_tree #(.WIDTH(ERR_W), .INIT_ONE(1'b0)) u_err_comp (
        .rst_n (rst_local),
        .din   (err_v),
        .dout  (tx_err_req)
    );

    qdi_inv u_en_drn (.a(en_a_br_n[4]), .y(en_a_drain));
    qdi_c2_rst u_drain_tok (
        .rst_n (rst_local),
        .a     (go_br[4] & br_sel_t[5]),
        .b     (en_a_drain),
        .q     (drain_tok)
    );

    logic unused_br_f;
    assign unused_br_f = |br_sel_f;

    assign any_br_comp = (|tx_m_req) | tx_err_req | drain_tok;
    assign any_br_ack  = (|tx_m_ack) | tx_err_ack | drain_tok;

    qdi_c2_rst u_a_out_comp (.rst_n(rst_local), .a(a_state_comp), .b(any_br_comp),    .q(a_outputs_comp));
    qdi_c2_rst u_in_c       (.rst_n(rst_local), .a(in_comp),      .b(c_comp),         .q(inputs_c));
    qdi_c2_rst u_ack_a      (.rst_n(rst_local), .a(inputs_c),     .b(a_outputs_comp), .q(ack_a));
    qdi_c2_rst u_ack_comb   (.rst_n(rst_local), .a(ack_b),        .b(any_br_ack),     .q(ack_comb));
endmodule
