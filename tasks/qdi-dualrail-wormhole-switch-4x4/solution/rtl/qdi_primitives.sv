// QDI Asynchronous Primitives, Completion Trees, WCHB Buffers, State Loops & Dual-Rail Gates

(* keep_hierarchy = 1 *)
module qdi_inv (
    input  logic a,
    output logic y
);
    (* keep = 1 *) logic y_k;
    assign y_k = ~a;
    assign y   = y_k;
endmodule

(* keep_hierarchy = 1 *)
module qdi_buf (
    input  logic a,
    output logic y
);
    logic n;
    qdi_inv u_i0 (.a(a), .y(n));
    qdi_inv u_i1 (.a(n), .y(y));
endmodule

(* keep_hierarchy = 1 *)
module qdi_and2_buf (
    input  logic a,
    input  logic b,
    output logic y
);
    (* keep = 1 *) logic y_k;
    assign y_k = a & b;
    assign y   = y_k;
endmodule

(* keep_hierarchy = 1 *)
module qdi_c2_rst (
    input  logic rst_n,
    input  logic a,
    input  logic b,
    output logic q
);
    (* keep = 1 *) logic d_maj;
    logic eq_en;

    assign d_maj = (a & b) | (q & (a | b));
    assign eq_en = ~(a ^ b);

    always_latch begin
        if (!rst_n)
            q = 1'b0;
        else if (eq_en)
            q = d_maj;
    end
endmodule

(* keep_hierarchy = 1 *)
module qdi_c2_set (
    input  logic rst_n,
    input  logic a,
    input  logic b,
    output logic q
);
    logic q_n;

    qdi_c2_rst u_inv_c2 (
        .rst_n (rst_n),
        .a     (~a),
        .b     (~b),
        .q     (q_n)
    );

    assign q = ~q_n;
endmodule

module qdi_comp_level #(
    parameter integer IN_W     = 2,
    parameter integer OUT_W    = (IN_W + 1) / 2,
    parameter bit     INIT_ONE = 1'b0
) (
    input  logic             rst_n,
    input  logic [IN_W-1:0]  din,
    output logic [OUT_W-1:0] dout
);
    localparam integer PAIRS = IN_W / 2;

    genvar k;
    generate
        for (k = 0; k < PAIRS; k = k + 1) begin : g_pair
            if (INIT_ONE) begin : g_set
                qdi_c2_set u_c (
                    .rst_n (rst_n),
                    .a     (din[2*k]),
                    .b     (din[2*k + 1]),
                    .q     (dout[k])
                );
            end else begin : g_rst
                qdi_c2_rst u_c (
                    .rst_n (rst_n),
                    .a     (din[2*k]),
                    .b     (din[2*k + 1]),
                    .q     (dout[k])
                );
            end
        end
        if ((IN_W % 2) == 1) begin : g_odd
            assign dout[OUT_W - 1] = din[IN_W - 1];
        end
    endgenerate
endmodule

// Balanced binary Muller C-element completion tree (supports 1 <= WIDTH <= 64)
module qdi_comp_tree #(
    parameter integer WIDTH    = 16,
    parameter bit     INIT_ONE = 1'b0
) (
    input  logic             rst_n,
    input  logic [WIDTH-1:0] din,
    output logic             dout
);
    localparam integer W1 = (WIDTH + 1) / 2;
    localparam integer W2 = (W1    + 1) / 2;
    localparam integer W3 = (W2    + 1) / 2;
    localparam integer W4 = (W3    + 1) / 2;
    localparam integer W5 = (W4    + 1) / 2;
    localparam integer W6 = (W5    + 1) / 2;

    logic [W1-1:0] s1;
    logic [W2-1:0] s2;
    logic [W3-1:0] s3;
    logic [W4-1:0] s4;
    logic [W5-1:0] s5;
    logic [W6-1:0] s6;

    qdi_comp_level #(.IN_W(WIDTH), .OUT_W(W1), .INIT_ONE(INIT_ONE)) u_l1 (.rst_n(rst_n), .din(din), .dout(s1));
    qdi_comp_level #(.IN_W(W1),    .OUT_W(W2), .INIT_ONE(INIT_ONE)) u_l2 (.rst_n(rst_n), .din(s1),  .dout(s2));
    qdi_comp_level #(.IN_W(W2),    .OUT_W(W3), .INIT_ONE(INIT_ONE)) u_l3 (.rst_n(rst_n), .din(s2),  .dout(s3));
    qdi_comp_level #(.IN_W(W3),    .OUT_W(W4), .INIT_ONE(INIT_ONE)) u_l4 (.rst_n(rst_n), .din(s3),  .dout(s4));
    qdi_comp_level #(.IN_W(W4),    .OUT_W(W5), .INIT_ONE(INIT_ONE)) u_l5 (.rst_n(rst_n), .din(s4),  .dout(s5));
    qdi_comp_level #(.IN_W(W5),    .OUT_W(W6), .INIT_ONE(INIT_ONE)) u_l6 (.rst_n(rst_n), .din(s5),  .dout(s6));

    assign dout = s6[0];
endmodule

// 4-Phase 1-of-2 Dual-Rail Weak-Conditioned Half-Buffer (WCHB) Stage
module qdi_wchb_stage #(
    parameter integer WIDTH = 16
) (
    input  logic             rst_n,
    input  logic [WIDTH-1:0] in_t,
    input  logic [WIDTH-1:0] in_f,
    output logic             ack_out,
    output logic [WIDTH-1:0] out_t,
    output logic [WIDTH-1:0] out_f,
    input  logic             ack_in
);
    localparam integer GRP_SZ  = 6;
    localparam integer NUM_GRP = (WIDTH + GRP_SZ - 1) / GRP_SZ;

    logic [NUM_GRP-1:0] en_grp;
    logic [NUM_GRP-1:0] rst_grp;
    logic               rst_comp;
    logic [WIDTH-1:0]   bit_v;

    qdi_buf u_rst_comp (.a(rst_n), .y(rst_comp));

    genvar g, b;
    generate
        for (g = 0; g < NUM_GRP; g = g + 1) begin : g_en_buf
            qdi_inv u_en_inv (.a(ack_in), .y(en_grp[g]));
            qdi_buf u_rst_b  (.a(rst_n),  .y(rst_grp[g]));
        end

        for (b = 0; b < WIDTH; b = b + 1) begin : g_bit
            qdi_c2_rst u_ct (
                .rst_n (rst_grp[b / GRP_SZ]),
                .a     (in_t[b]),
                .b     (en_grp[b / GRP_SZ]),
                .q     (out_t[b])
            );
            qdi_c2_rst u_cf (
                .rst_n (rst_grp[b / GRP_SZ]),
                .a     (in_f[b]),
                .b     (en_grp[b / GRP_SZ]),
                .q     (out_f[b])
            );
            assign bit_v[b] = out_t[b] | out_f[b];
        end
    endgenerate

    qdi_comp_tree #(
        .WIDTH    (WIDTH),
        .INIT_ONE (1'b0)
    ) u_comp (
        .rst_n (rst_comp),
        .din   (bit_v),
        .dout  (ack_out)
    );
endmodule

// Multi-stage WCHB Elastic Pipeline FIFO
module qdi_wchb_fifo #(
    parameter integer WIDTH  = 16,
    parameter integer STAGES = 6
) (
    input  logic             rst_n,
    input  logic [WIDTH-1:0] in_t,
    input  logic [WIDTH-1:0] in_f,
    output logic             ack_out,
    output logic [WIDTH-1:0] out_t,
    output logic [WIDTH-1:0] out_f,
    output logic             out_comp,
    input  logic             ack_in
);
    logic [(STAGES+1)*WIDTH-1:0] st_t;
    logic [(STAGES+1)*WIDTH-1:0] st_f;
    logic [STAGES:0]             st_ack;

    assign st_t[0 +: WIDTH]        = in_t;
    assign st_f[0 +: WIDTH]        = in_f;
    assign ack_out                 = st_ack[0];
    assign out_t                   = st_t[STAGES*WIDTH +: WIDTH];
    assign out_f                   = st_f[STAGES*WIDTH +: WIDTH];
    assign out_comp                = st_ack[STAGES - 1];
    assign st_ack[STAGES]          = ack_in;

    genvar s;
    generate
        for (s = 0; s < STAGES; s = s + 1) begin : g_st
            qdi_wchb_stage #(
                .WIDTH (WIDTH)
            ) u_st (
                .rst_n   (rst_n),
                .in_t    (st_t[s*WIDTH +: WIDTH]),
                .in_f    (st_f[s*WIDTH +: WIDTH]),
                .ack_out (st_ack[s]),
                .out_t   (st_t[(s + 1)*WIDTH +: WIDTH]),
                .out_f   (st_f[(s + 1)*WIDTH +: WIDTH]),
                .ack_in  (st_ack[s + 1])
            );
        end
    endgenerate
endmodule

// B -> C Half-Buffer Pair for 3-Stage QDI State Feedback Loop
// Initializes C to Valid All-Zero codeword (t=0, f=1, c_comp=1) and B to Spacer (0,0) on rst_n == 0
module qdi_state_loop_bc #(
    parameter integer WIDTH = 5
) (
    input  logic             rst_n,
    input  logic [WIDTH-1:0] a_t,
    input  logic [WIDTH-1:0] a_f,
    input  logic             ack_c_in,
    input  logic             extra_c_en,
    output logic             ack_b_out,
    output logic [WIDTH-1:0] c_t,
    output logic [WIDTH-1:0] c_f,
    output logic             c_comp_out
);
    localparam integer GRP_SZ  = 6;
    localparam integer NUM_GRP = (WIDTH + GRP_SZ - 1) / GRP_SZ;

    logic [NUM_GRP-1:0] en_b_grp;
    logic [NUM_GRP-1:0] en_c_grp;
    logic [NUM_GRP-1:0] rst_grp;
    logic               rst_comp;
    logic               ack_c_n;
    logic [WIDTH-1:0]   b_t;
    logic [WIDTH-1:0]   b_f;
    logic [WIDTH-1:0]   b_v;
    logic [WIDTH-1:0]   c_v;

    qdi_buf u_rst_comp (.a(rst_n),    .y(rst_comp));
    qdi_inv u_ack_cn   (.a(ack_c_in), .y(ack_c_n));

    genvar g, k;
    generate
        for (g = 0; g < NUM_GRP; g = g + 1) begin : g_bc_buf
            qdi_inv      u_enb (.a(c_comp_out), .y(en_b_grp[g]));
            qdi_and2_buf u_enc (.a(ack_c_n),    .b(extra_c_en), .y(en_c_grp[g]));
            qdi_buf      u_rst (.a(rst_n),      .y(rst_grp[g]));
        end

        for (k = 0; k < WIDTH; k = k + 1) begin : g_bc
            qdi_c2_rst u_bt (
                .rst_n (rst_grp[k / GRP_SZ]),
                .a     (a_t[k]),
                .b     (en_b_grp[k / GRP_SZ]),
                .q     (b_t[k])
            );
            qdi_c2_rst u_bf (
                .rst_n (rst_grp[k / GRP_SZ]),
                .a     (a_f[k]),
                .b     (en_b_grp[k / GRP_SZ]),
                .q     (b_f[k])
            );
            assign b_v[k] = b_t[k] | b_f[k];

            qdi_c2_rst u_ct (
                .rst_n (rst_grp[k / GRP_SZ]),
                .a     (b_t[k]),
                .b     (en_c_grp[k / GRP_SZ]),
                .q     (c_t[k])
            );
            qdi_c2_set u_cf (
                .rst_n (rst_grp[k / GRP_SZ]),
                .a     (b_f[k]),
                .b     (en_c_grp[k / GRP_SZ]),
                .q     (c_f[k])
            );
            assign c_v[k] = c_t[k] | c_f[k];
        end
    endgenerate

    qdi_comp_tree #(
        .WIDTH    (WIDTH),
        .INIT_ONE (1'b0)
    ) u_b_comp (
        .rst_n (rst_comp),
        .din   (b_v),
        .dout  (ack_b_out)
    );

    qdi_comp_tree #(
        .WIDTH    (WIDTH),
        .INIT_ONE (1'b1)
    ) u_c_comp (
        .rst_n (rst_comp),
        .din   (c_v),
        .dout  (c_comp_out)
    );
endmodule

// Positive-Unate Monotonic Dual-Rail Logic Gates (Zero Inverters, Hazard-Free)
module qdi_dr_and2 (
    input  logic a_t,
    input  logic a_f,
    input  logic b_t,
    input  logic b_f,
    output logic y_t,
    output logic y_f
);
    assign y_t = a_t & b_t;
    assign y_f = (a_f & (b_t | b_f)) | (a_t & b_f);
endmodule

module qdi_dr_or2 (
    input  logic a_t,
    input  logic a_f,
    input  logic b_t,
    input  logic b_f,
    output logic y_t,
    output logic y_f
);
    assign y_t = (a_t & (b_t | b_f)) | (a_f & b_t);
    assign y_f = a_f & b_f;
endmodule

module qdi_dr_xor2 (
    input  logic a_t,
    input  logic a_f,
    input  logic b_t,
    input  logic b_f,
    output logic y_t,
    output logic y_f
);
    assign y_t = (a_t & b_f) | (a_f & b_t);
    assign y_f = (a_t & b_t) | (a_f & b_f);
endmodule

module qdi_dr_mux2_vec #(
    parameter integer WIDTH = 1
) (
    input  logic             sel_t,
    input  logic             sel_f,
    input  logic [WIDTH-1:0] d0_t,
    input  logic [WIDTH-1:0] d0_f,
    input  logic [WIDTH-1:0] d1_t,
    input  logic [WIDTH-1:0] d1_f,
    output logic [WIDTH-1:0] y_t,
    output logic [WIDTH-1:0] y_f
);
    genvar b;
    generate
        for (b = 0; b < WIDTH; b = b + 1) begin : g_mux
            assign y_t[b] = (sel_f & d0_t[b]) | (sel_t & d1_t[b]);
            assign y_f[b] = (sel_f & d0_f[b]) | (sel_t & d1_f[b]);
        end
    endgenerate
endmodule

// 4-bit Positive-Unate Dual-Rail Decrementer (y = a - 1)
module qdi_dr_dec4 (
    input  logic [3:0] a_t,
    input  logic [3:0] a_f,
    output logic [3:0] y_t,
    output logic [3:0] y_f
);
    logic b1_t, b1_f;
    logic b2_t, b2_f;
    logic x1_t, x1_f;

    // y[0] = ~a[0], borrow0 = ~a[0]
    assign y_t[0] = a_f[0];
    assign y_f[0] = a_t[0];

    // y[1] = a[1] ^ ~a[0] = ~(a[1] ^ a[0])
    qdi_dr_xor2 u_x1 (.a_t(a_t[1]), .a_f(a_f[1]), .b_t(a_t[0]), .b_f(a_f[0]), .y_t(x1_t), .y_f(x1_f));
    assign y_t[1] = x1_f;
    assign y_f[1] = x1_t;

    // b1 = ~a[1] & ~a[0]
    qdi_dr_and2 u_b1 (.a_t(a_f[1]), .a_f(a_t[1]), .b_t(a_f[0]), .b_f(a_t[0]), .y_t(b1_t), .y_f(b1_f));

    // y[2] = a[2] ^ b1
    qdi_dr_xor2 u_y2 (.a_t(a_t[2]), .a_f(a_f[2]), .b_t(b1_t),   .b_f(b1_f),   .y_t(y_t[2]), .y_f(y_f[2]));

    // b2 = ~a[2] & b1
    qdi_dr_and2 u_b2 (.a_t(a_f[2]), .a_f(a_t[2]), .b_t(b1_t),   .b_f(b1_f),   .y_t(b2_t), .y_f(b2_f));

    // y[3] = a[3] ^ b2
    qdi_dr_xor2 u_y3 (.a_t(a_t[3]), .a_f(a_f[3]), .b_t(b2_t),   .b_f(b2_f),   .y_t(y_t[3]), .y_f(y_f[3]));
endmodule

// 4-bit Positive-Unate Dual-Rail Incrementer (y = a + 1)
module qdi_dr_inc4 (
    input  logic [3:0] a_t,
    input  logic [3:0] a_f,
    output logic [3:0] y_t,
    output logic [3:0] y_f
);
    logic c1_t, c1_f;
    logic c2_t, c2_f;

    // y[0] = ~a[0], carry0 = a[0]
    assign y_t[0] = a_f[0];
    assign y_f[0] = a_t[0];

    // y[1] = a[1] ^ a[0]
    qdi_dr_xor2 u_y1 (.a_t(a_t[1]), .a_f(a_f[1]), .b_t(a_t[0]), .b_f(a_f[0]), .y_t(y_t[1]), .y_f(y_f[1]));

    // c1 = a[1] & a[0]
    qdi_dr_and2 u_c1 (.a_t(a_t[1]), .a_f(a_f[1]), .b_t(a_t[0]), .b_f(a_f[0]), .y_t(c1_t), .y_f(c1_f));

    // y[2] = a[2] ^ c1
    qdi_dr_xor2 u_y2 (.a_t(a_t[2]), .a_f(a_f[2]), .b_t(c1_t),   .b_f(c1_f),   .y_t(y_t[2]), .y_f(y_f[2]));

    // c2 = a[2] & c1
    qdi_dr_and2 u_c2 (.a_t(a_t[2]), .a_f(a_f[2]), .b_t(c1_t),   .b_f(c1_f),   .y_t(c2_t), .y_f(c2_f));

    // y[3] = a[3] ^ c2
    qdi_dr_xor2 u_y3 (.a_t(a_t[3]), .a_f(a_f[3]), .b_t(c2_t),   .b_f(c2_f),   .y_t(y_t[3]), .y_f(y_f[3]));
endmodule
