// Top-level interface declaration: Clockless 4-Phase Dual-Rail QDI 4x4 Wormhole Packet Switch
// - Purely clockless module using 4-Phase Return-to-Zero (4-Phase RZ) 1-of-2 Dual-Rail Push handshakes
// - Dual-rail encoding: {t[b], f[b]} == 2'b00 Spacer (NULL), 2'b01 Logic 0, 2'b10 Logic 1, 2'b11 Illegal
// - In all 4-lane packed vectors, port index k (0..3) occupies slice [k*W +: W]:
//   * Upstream lane logical width   S_FLIT_W = DATA_W + 8: {sop, eop, dst[1:0], ttl[3:0], data[DATA_W-1:0]}
//   * Downstream lane logical width M_FLIT_W = DATA_W + 9: {crc_ok, sop, eop, dst[1:0], ttl[3:0], data[DATA_W-1:0]}
//   * Error-audit logical width     ERR_W    = 10:         {src_port[1:0], orig_dst[1:0], err_flags[1:0], flit_cnt_m1[3:0]}

module qdi_wormhole_switch_4x4 #(
    parameter integer       DATA_W       = 8,
    parameter [3:0]         PORT_EN_MASK = 4'b1111
) (
    // Global active-low asynchronous reset
    input  logic                        rst_n,

    // 4 upstream 4-phase dual-rail push input channels (port i = 0..3, S_FLIT_W = DATA_W + 8 logical bits/lane)
    input  logic [4*(DATA_W+8)-1:0]     s_flit_t,
    input  logic [4*(DATA_W+8)-1:0]     s_flit_f,
    output logic [3:0]                  s_ack,

    // 4 downstream 4-phase dual-rail push output channels (port j = 0..3, M_FLIT_W = DATA_W + 9 logical bits/lane)
    output logic [4*(DATA_W+9)-1:0]     m_flit_t,
    output logic [4*(DATA_W+9)-1:0]     m_flit_f,
    input  logic [3:0]                  m_ack,

    // Dropped abnormal-packet 4-phase dual-rail push audit output channel (10 logical bits)
    output logic [9:0]                  err_flit_t,
    output logic [9:0]                  err_flit_f,
    input  logic                        err_ack
);
endmodule
