"""Generate `$global_clock` asynchronous latch-interleaving formal harness and `.sby` job."""

from __future__ import annotations

TOP = "qdi_wormhole_switch_4x4"

# Converts all Yosys gate-level latch primitives into non-deterministic asynchronous interleaving
# elements on `$global_clock` while preserving immediate combinational asynchronous reset/set!
ASYNC_LATCH_FORMAL_MAP = r"""
module \$_DLATCH_P_ (input E, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) if (E && fire) q_ff <= D;
    assign Q = q_ff;
endmodule

module \$_DLATCH_N_ (input E, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) if (!E && fire) q_ff <= D;
    assign Q = q_ff;
endmodule

module \$_DLATCH_PP0_ (input E, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (R) q_ff <= 1'b0;
        else if (E && fire) q_ff <= D;
    end
    assign Q = R ? 1'b0 : q_ff;
endmodule

module \$_DLATCH_PN0_ (input E, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (!R) q_ff <= 1'b0;
        else if (E && fire) q_ff <= D;
    end
    assign Q = (!R) ? 1'b0 : q_ff;
endmodule

module \$_DLATCH_NP0_ (input E, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (R) q_ff <= 1'b0;
        else if (!E && fire) q_ff <= D;
    end
    assign Q = R ? 1'b0 : q_ff;
endmodule

module \$_DLATCH_NN0_ (input E, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (!R) q_ff <= 1'b0;
        else if (!E && fire) q_ff <= D;
    end
    assign Q = (!R) ? 1'b0 : q_ff;
endmodule

module \$_DLATCH_PP1_ (input E, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b1;
    always @($global_clock) begin
        if (R) q_ff <= 1'b1;
        else if (E && fire) q_ff <= D;
    end
    assign Q = R ? 1'b1 : q_ff;
endmodule

module \$_DLATCH_PN1_ (input E, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b1;
    always @($global_clock) begin
        if (!R) q_ff <= 1'b1;
        else if (E && fire) q_ff <= D;
    end
    assign Q = (!R) ? 1'b1 : q_ff;
endmodule

module \$_DLATCH_NP1_ (input E, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b1;
    always @($global_clock) begin
        if (R) q_ff <= 1'b1;
        else if (!E && fire) q_ff <= D;
    end
    assign Q = R ? 1'b1 : q_ff;
endmodule

module \$_DLATCH_NN1_ (input E, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b1;
    always @($global_clock) begin
        if (!R) q_ff <= 1'b1;
        else if (!E && fire) q_ff <= D;
    end
    assign Q = (!R) ? 1'b1 : q_ff;
endmodule

module \$_DLATCHSR_PPP_ (input E, input S, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (R) q_ff <= 1'b0;
        else if (S) q_ff <= 1'b1;
        else if (E && fire) q_ff <= D;
    end
    assign Q = R ? 1'b0 : (S ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_PNP_ (input E, input S, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (R) q_ff <= 1'b0;
        else if (!S) q_ff <= 1'b1;
        else if (E && fire) q_ff <= D;
    end
    assign Q = R ? 1'b0 : ((!S) ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_PPN_ (input E, input S, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (!R) q_ff <= 1'b0;
        else if (S) q_ff <= 1'b1;
        else if (E && fire) q_ff <= D;
    end
    assign Q = (!R) ? 1'b0 : (S ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_PNN_ (input E, input S, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (!R) q_ff <= 1'b0;
        else if (!S) q_ff <= 1'b1;
        else if (E && fire) q_ff <= D;
    end
    assign Q = (!R) ? 1'b0 : ((!S) ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_NPP_ (input E, input S, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (R) q_ff <= 1'b0;
        else if (S) q_ff <= 1'b1;
        else if (!E && fire) q_ff <= D;
    end
    assign Q = R ? 1'b0 : (S ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_NNP_ (input E, input S, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (R) q_ff <= 1'b0;
        else if (!S) q_ff <= 1'b1;
        else if (!E && fire) q_ff <= D;
    end
    assign Q = R ? 1'b0 : ((!S) ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_NPN_ (input E, input S, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (!R) q_ff <= 1'b0;
        else if (S) q_ff <= 1'b1;
        else if (!E && fire) q_ff <= D;
    end
    assign Q = (!R) ? 1'b0 : (S ? 1'b1 : q_ff);
endmodule

module \$_DLATCHSR_NNN_ (input E, input S, input R, input D, output Q);
    (* anyseq *) wire fire;
    reg q_ff = 1'b0;
    always @($global_clock) begin
        if (!R) q_ff <= 1'b0;
        else if (!S) q_ff <= 1'b1;
        else if (!E && fire) q_ff <= D;
    end
    assign Q = (!R) ? 1'b0 : ((!S) ? 1'b1 : q_ff);
endmodule
"""


def harness_sv() -> str:
    return r"""
module qdi_formal_harness (
    input  logic        rst_n,
    input  logic [63:0] s_flit_t,
    input  logic [63:0] s_flit_f,
    input  logic [3:0]  m_ack,
    input  logic        err_ack
);
    logic [3:0]  s_ack;
    logic [67:0] m_flit_t;
    logic [67:0] m_flit_f;
    logic [9:0]  err_flit_t;
    logic [9:0]  err_flit_f;

    qdi_wormhole_switch_4x4 dut (
        .rst_n      (rst_n),
        .s_flit_t   (s_flit_t),
        .s_flit_f   (s_flit_f),
        .s_ack      (s_ack),
        .m_flit_t   (m_flit_t),
        .m_flit_f   (m_flit_f),
        .m_ack      (m_ack),
        .err_flit_t (err_flit_t),
        .err_flit_f (err_flit_f),
        .err_ack    (err_ack)
    );

    reg [3:0]  step_cnt   = 4'd0;
    reg        prev_valid = 1'b0;
    reg        prev_rst_n = 1'b0;
    reg [63:0] prev_s_t   = 64'd0;
    reg [63:0] prev_s_f   = 64'd0;
    reg [3:0]  prev_s_ack = 4'd0;
    reg [67:0] prev_m_t   = 68'd0;
    reg [67:0] prev_m_f   = 68'd0;
    reg [3:0]  prev_m_ack = 4'd0;
    reg [9:0]  prev_e_t   = 10'd0;
    reg [9:0]  prev_e_f   = 10'd0;
    reg        prev_e_ack = 1'b0;
    reg [3:0]  in_pkt     = 4'd0;

    always @($global_clock) begin
        if (step_cnt != 4'hF) step_cnt <= step_cnt + 4'd1;
        prev_valid <= 1'b1;
        prev_rst_n <= rst_n;
        prev_s_t   <= s_flit_t;
        prev_s_f   <= s_flit_f;
        prev_s_ack <= s_ack;
        prev_m_t   <= m_flit_t;
        prev_m_f   <= m_flit_f;
        prev_m_ack <= m_ack;
        prev_e_t   <= err_flit_t;
        prev_e_f   <= err_flit_f;
        prev_e_ack <= err_ack;

        if (!rst_n) begin
            in_pkt <= 4'd0;
        end else begin
            for (int i = 0; i < 4; i++) begin
                if (!prev_s_ack[i] && s_ack[i]) begin
                    if (s_flit_t[i*16 + 14])
                        in_pkt[i] <= 1'b0;
                    else if (s_flit_t[i*16 + 15])
                        in_pkt[i] <= 1'b1;
                end
            end
        end
    end

    // Environment assumptions (ENV-001, ENV-002, ENV-003) — constrain ONLY external inputs!
    always @(*) begin
        // ENV-001: Upstream never drives illegal codeword 2'b11
        assume ((s_flit_t & s_flit_f) == 64'd0);

        // ENV-002: Start in reset at step 0, quiet inputs before releasing rst_n (0 -> 1)
        if (step_cnt == 4'd0) begin
            assume (!rst_n);
        end
        if (prev_valid && !prev_rst_n && rst_n) begin
            assume (prev_s_t == 64'd0 && prev_s_f == 64'd0 && prev_m_ack == 4'd0 && prev_e_ack == 1'b0);
            assume (s_flit_t == 64'd0 && s_flit_f == 64'd0 && m_ack == 4'd0 && err_ack == 1'b0);
        end

        if (prev_valid && prev_rst_n && rst_n) begin
            // ENV-001 Upstream Input Persistency per lane i = 0..3
            for (int i = 0; i < 4; i++) begin
                if (!prev_s_ack[i]) begin
                    // Phase 1/2: once a dual-rail bit asserts 01 or 10, it stays constant until s_ack[i] == 1
                    assume ((s_flit_t[i*16 +: 16] & prev_s_t[i*16 +: 16]) == prev_s_t[i*16 +: 16]);
                    assume ((s_flit_f[i*16 +: 16] & prev_s_f[i*16 +: 16]) == prev_s_f[i*16 +: 16]);
                    // ENV-003: Valid sop framing when sop bit becomes valid
                    if (!in_pkt[i]) begin
                        assume (!s_flit_f[i*16 + 15]); // first flit of packet must have sop == 1 (never f=1)
                    end else begin
                        assume (!s_flit_t[i*16 + 15]); // subsequent flit before eop must have sop == 0
                    end
                end else begin
                    // Phase 3/4: once s_ack[i] == 1 observed, upstream monotonically drops bits to 00
                    assume ((s_flit_t[i*16 +: 16] & ~prev_s_t[i*16 +: 16]) == 16'd0);
                    assume ((s_flit_f[i*16 +: 16] & ~prev_s_f[i*16 +: 16]) == 16'd0);
                end
            end

            // ENV-001 Downstream m_ack[j] & err_ack 4-phase persistency
            for (int j = 0; j < 4; j++) begin
                if (!prev_m_ack[j]) begin
                    if (m_ack[j])
                        assume (&(prev_m_t[j*17 +: 17] | prev_m_f[j*17 +: 17]));
                end else begin
                    if (!m_ack[j])
                        assume (~|(prev_m_t[j*17 +: 17] | prev_m_f[j*17 +: 17]));
                end
            end
            if (!prev_e_ack) begin
                if (err_ack)
                    assume (&(prev_e_t | prev_e_f));
            end else begin
                if (!err_ack)
                    assume (~|(prev_e_t | prev_e_f));
            end
        end
    end

    // T02 & T01 Formal Safety Assertions
    always @(*) begin
        // T02: Immediate Spacer & zero s_ack whenever rst_n == 0 (even with arbitrary active inputs!)
        if (!rst_n) begin
            t02_s_ack_zero: assert (s_ack == 4'b0000);
            t02_m_t_zero:   assert (m_flit_t == 68'd0);
            t02_m_f_zero:   assert (m_flit_f == 68'd0);
            t02_e_t_zero:   assert (err_flit_t == 10'd0);
            t02_e_f_zero:   assert (err_flit_f == 10'd0);
        end

        // T01: Zero 2'b11 illegal dual-rail codewords on any output at any time
        t01_no_11_m:   assert ((m_flit_t & m_flit_f) == 68'd0);
        t01_no_11_err: assert ((err_flit_t & err_flit_f) == 10'd0);

        if (prev_valid && prev_rst_n && rst_n) begin
            // T01: s_ack[i] full-flit completion before rise/fall
            if (!prev_s_ack[0] && s_ack[0]) t01_sack_rise_0: assert (&(s_flit_t[0*16 +: 16] ^ s_flit_f[0*16 +: 16]));
            if (!prev_s_ack[1] && s_ack[1]) t01_sack_rise_1: assert (&(s_flit_t[1*16 +: 16] ^ s_flit_f[1*16 +: 16]));
            if (!prev_s_ack[2] && s_ack[2]) t01_sack_rise_2: assert (&(s_flit_t[2*16 +: 16] ^ s_flit_f[2*16 +: 16]));
            if (!prev_s_ack[3] && s_ack[3]) t01_sack_rise_3: assert (&(s_flit_t[3*16 +: 16] ^ s_flit_f[3*16 +: 16]));

            if (prev_s_ack[0] && !s_ack[0]) t01_sack_fall_0: assert (~|(s_flit_t[0*16 +: 16] | s_flit_f[0*16 +: 16]));
            if (prev_s_ack[1] && !s_ack[1]) t01_sack_fall_1: assert (~|(s_flit_t[1*16 +: 16] | s_flit_f[1*16 +: 16]));
            if (prev_s_ack[2] && !s_ack[2]) t01_sack_fall_2: assert (~|(s_flit_t[2*16 +: 16] | s_flit_f[2*16 +: 16]));
            if (prev_s_ack[3] && !s_ack[3]) t01_sack_fall_3: assert (~|(s_flit_t[3*16 +: 16] | s_flit_f[3*16 +: 16]));

            // T01: Downstream output monotonicity before m_ack / err_ack acknowledges
            if (!prev_m_ack[0] && !m_ack[0]) begin
                t01_m_hold_t_0: assert ((m_flit_t[0*17 +: 17] & prev_m_t[0*17 +: 17]) == prev_m_t[0*17 +: 17]);
                t01_m_hold_f_0: assert ((m_flit_f[0*17 +: 17] & prev_m_f[0*17 +: 17]) == prev_m_f[0*17 +: 17]);
            end
            if (!prev_m_ack[1] && !m_ack[1]) begin
                t01_m_hold_t_1: assert ((m_flit_t[1*17 +: 17] & prev_m_t[1*17 +: 17]) == prev_m_t[1*17 +: 17]);
                t01_m_hold_f_1: assert ((m_flit_f[1*17 +: 17] & prev_m_f[1*17 +: 17]) == prev_m_f[1*17 +: 17]);
            end
            if (!prev_m_ack[2] && !m_ack[2]) begin
                t01_m_hold_t_2: assert ((m_flit_t[2*17 +: 17] & prev_m_t[2*17 +: 17]) == prev_m_t[2*17 +: 17]);
                t01_m_hold_f_2: assert ((m_flit_f[2*17 +: 17] & prev_m_f[2*17 +: 17]) == prev_m_f[2*17 +: 17]);
            end
            if (!prev_m_ack[3] && !m_ack[3]) begin
                t01_m_hold_t_3: assert ((m_flit_t[3*17 +: 17] & prev_m_t[3*17 +: 17]) == prev_m_t[3*17 +: 17]);
                t01_m_hold_f_3: assert ((m_flit_f[3*17 +: 17] & prev_m_f[3*17 +: 17]) == prev_m_f[3*17 +: 17]);
            end
            if (!prev_e_ack && !err_ack) begin
                t01_e_hold_t: assert ((err_flit_t & prev_e_t) == prev_e_t);
                t01_e_hold_f: assert ((err_flit_f & prev_e_f) == prev_e_f);
            end
        end
    end
endmodule
"""


def sby_config(depth: int, timeout: int) -> str:
    return f"""[options]
mode bmc
depth {depth}
multiclock on
timeout {timeout}

[engines]
smtbmc bitwuzla

[script]
read_rtlil dut.il
read_verilog -sv -formal harness.sv
prep -top qdi_formal_harness

[files]
dut.il
harness.sv
"""
