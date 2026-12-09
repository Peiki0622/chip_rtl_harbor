`timescale 1ps/1ps

module xz_harness (
    input  logic        rst_n,
    input  logic [63:0] s_flit_t,
    input  logic [63:0] s_flit_f,
    output logic [3:0]  s_ack,
    output logic [67:0] m_flit_t,
    output logic [67:0] m_flit_f,
    input  logic [3:0]  m_ack,
    output logic [9:0]  err_flit_t,
    output logic [9:0]  err_flit_f,
    input  logic        err_ack,
    input  logic        mon_rst_en,
    input  logic        mon_x_en,
    input  logic        mon_proto_en,
    output integer      z_err_cnt,
    output integer      x_err_cnt,
    output integer      rst_err_cnt,
    output integer      code11_err_cnt,
    output integer      hazard_err_cnt
);
`ifdef QDI_JITTER_NETLIST
    qdi_wormhole_switch_4x4 dut (
`else
    qdi_wormhole_switch_4x4 #(
        .DATA_W       (8),
        .PORT_EN_MASK (4'b1111)
    ) dut (
`endif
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

    logic [67:0] prev_m_t;
    logic [67:0] prev_m_f;
    logic [3:0]  prev_m_ack;
    logic [9:0]  prev_e_t;
    logic [9:0]  prev_e_f;
    logic        prev_e_ack;
    logic [3:0]  prev_s_ack;
    logic        prev_rst_n;
    bit          hist_valid;

    initial begin
        z_err_cnt      = 0;
        x_err_cnt      = 0;
        rst_err_cnt    = 0;
        code11_err_cnt = 0;
        hazard_err_cnt = 0;
        prev_m_t       = '0;
        prev_m_f       = '0;
        prev_m_ack     = '0;
        prev_e_t       = '0;
        prev_e_f       = '0;
        prev_e_ack     = 1'b0;
        prev_s_ack     = '0;
        prev_rst_n     = 1'b0;
        hist_valid     = 1'b0;
    end

    function automatic bit has_z_vec(input logic [159:0] v, input integer w);
        integer k;
        begin
            has_z_vec = 1'b0;
            for (k = 0; k < w; k = k + 1)
                if (v[k] === 1'bz) has_z_vec = 1'b1;
        end
    endfunction

    function automatic bit has_x_vec(input logic [159:0] v, input integer w);
        integer k;
        begin
            has_x_vec = 1'b0;
            for (k = 0; k < w; k = k + 1)
                if (v[k] === 1'bx || v[k] === 1'bz) has_x_vec = 1'b1;
        end
    endfunction

    // Sample post-delta settled state on every signal change
    logic sample_trig;
    always @(rst_n or s_ack or m_flit_t or m_flit_f or m_ack or err_flit_t or err_flit_f or err_ack or mon_rst_en or mon_x_en or mon_proto_en) begin
        #0;
        // 1. High-Z check at all times
        if (has_z_vec({92'd0, m_flit_t}, 68) || has_z_vec({92'd0, m_flit_f}, 68) ||
            has_z_vec({150'd0, err_flit_t}, 10) || has_z_vec({150'd0, err_flit_f}, 10) ||
            has_z_vec({156'd0, s_ack}, 4)) begin
            z_err_cnt = z_err_cnt + 1;
        end

        // 2. Active-low reset silence check
        if (mon_rst_en && rst_n === 1'b0) begin
            if (s_ack !== 4'b0000 || m_flit_t !== 68'd0 || m_flit_f !== 68'd0 ||
                err_flit_t !== 10'd0 || err_flit_f !== 10'd0) begin
                rst_err_cnt = rst_err_cnt + 1;
            end
        end

        // 3. Post-reset X check
        if (mon_x_en && rst_n === 1'b1) begin
            if (has_x_vec({92'd0, m_flit_t}, 68) || has_x_vec({92'd0, m_flit_f}, 68) ||
                has_x_vec({150'd0, err_flit_t}, 10) || has_x_vec({150'd0, err_flit_f}, 10) ||
                has_x_vec({156'd0, s_ack}, 4)) begin
                x_err_cnt = x_err_cnt + 1;
            end
        end

        // 4. Dual-rail illegal codeword 2'b11 & 4-phase monotonicity
        if (mon_proto_en) begin
            begin : blk_proto
                integer k, i, j;
                for (k = 0; k < 68; k = k + 1) begin
                    if (m_flit_t[k] === 1'b1 && m_flit_f[k] === 1'b1)
                        code11_err_cnt = code11_err_cnt + 1;
                end
                for (k = 0; k < 10; k = k + 1) begin
                    if (err_flit_t[k] === 1'b1 && err_flit_f[k] === 1'b1)
                        code11_err_cnt = code11_err_cnt + 1;
                end

                if (hist_valid && prev_rst_n === 1'b1 && rst_n === 1'b1) begin
                    // Check s_ack[i] full-flit completion before rise / fall
                    for (i = 0; i < 4; i = i + 1) begin
                        if (prev_s_ack[i] === 1'b0 && s_ack[i] === 1'b1) begin
                            if ((s_flit_t[i*16 +: 16] ^ s_flit_f[i*16 +: 16]) !== 16'hFFFF)
                                hazard_err_cnt = hazard_err_cnt + 1;
                        end
                        if (prev_s_ack[i] === 1'b1 && s_ack[i] === 1'b0) begin
                            if ((s_flit_t[i*16 +: 16] | s_flit_f[i*16 +: 16]) !== 16'h0000)
                                hazard_err_cnt = hazard_err_cnt + 1;
                        end
                    end

                    // Check m_flit[j] monotonicity
                    for (j = 0; j < 4; j = j + 1) begin
                        if (prev_m_ack[j] === 1'b0 && m_ack[j] === 1'b0) begin
                            if (((m_flit_t[j*17 +: 17] & prev_m_t[j*17 +: 17]) !== prev_m_t[j*17 +: 17]) ||
                                ((m_flit_f[j*17 +: 17] & prev_m_f[j*17 +: 17]) !== prev_m_f[j*17 +: 17]))
                                hazard_err_cnt = hazard_err_cnt + 1;
                        end
                        if (prev_m_ack[j] === 1'b1 && m_ack[j] === 1'b1) begin
                            if (((m_flit_t[j*17 +: 17] & ~prev_m_t[j*17 +: 17]) !== 17'd0) ||
                                ((m_flit_f[j*17 +: 17] & ~prev_m_f[j*17 +: 17]) !== 17'd0))
                                hazard_err_cnt = hazard_err_cnt + 1;
                        end
                    end

                    // Check err_flit monotonicity
                    if (prev_e_ack === 1'b0 && err_ack === 1'b0) begin
                        if (((err_flit_t & prev_e_t) !== prev_e_t) ||
                            ((err_flit_f & prev_e_f) !== prev_e_f))
                            hazard_err_cnt = hazard_err_cnt + 1;
                    end
                    if (prev_e_ack === 1'b1 && err_ack === 1'b1) begin
                        if (((err_flit_t & ~prev_e_t) !== 10'd0) ||
                            ((err_flit_f & ~prev_e_f) !== 10'd0))
                            hazard_err_cnt = hazard_err_cnt + 1;
                    end
                end
            end
        end

        prev_m_t   = m_flit_t;
        prev_m_f   = m_flit_f;
        prev_m_ack = m_ack;
        prev_e_t   = err_flit_t;
        prev_e_f   = err_flit_f;
        prev_e_ack = err_ack;
        prev_s_ack = s_ack;
        prev_rst_n = rst_n;
        hist_valid = 1'b1;
    end
endmodule

package xz_tb_pkg;
    function automatic logic [7:0] crc8_step_byte(input logic [7:0] crc_in, input logic [7:0] byte_in);
        logic [7:0] c;
        integer b;
        begin
            c = crc_in ^ byte_in;
            for (b = 0; b < 8; b = b + 1) begin
                if (c[7]) c = (c << 1) ^ 8'h07;
                else      c = (c << 1);
            end
            return c;
        end
    endfunction

    function automatic logic [15:0] pack_s_flit8(
        input logic       sop,
        input logic       eop,
        input logic [1:0] dst,
        input logic [3:0] ttl,
        input logic [7:0] data
    );
        return {sop, eop, dst, ttl, data};
    endfunction
endpackage
