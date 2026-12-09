// Top-level interface declaration: 3-Clock Asynchronous 2-Phase NRZ / 4-Phase RZ Bundled-Data Bidirectional Handshake Bridge
// Delay model: Async-CDC + Bundled-Data
// Independent clock domains: src_clk, dst_clk, cfg_clk

module async_2phase_handshake_bridge #(
    parameter integer DATA_W   = 32,
    parameter integer CHAN_CAP = 8
) (
    input  logic               src_clk,
    input  logic               src_rst_n,
    input  logic               dst_clk,
    input  logic               dst_rst_n,
    input  logic               cfg_clk,
    input  logic               cfg_rst_n,
    input  logic               fwd_in_valid,
    output logic               fwd_in_ready,
    input  logic [DATA_W-1:0]  fwd_in_data,
    input  logic               fwd_in_last,
    output logic               bwd_out_valid,
    input  logic               bwd_out_ready,
    output logic [DATA_W-1:0]  bwd_out_data,
    output logic               dst_req,
    input  logic               dst_ack,
    output logic [DATA_W-1:0]  dst_data,
    output logic               dst_last,
    input  logic               rsp_req,
    output logic               rsp_ack,
    input  logic [DATA_W-1:0]  rsp_data,
    input  logic               cfg_4phase_en,
    input  logic               cfg_stat_clr,
    output logic               stat_busy,
    output logic               stat_fwd_busy,
    output logic               stat_bwd_busy,
    output logic [16-1:0]      stat_fwd_beats,
    output logic [16-1:0]      stat_fwd_pkts,
    output logic [16-1:0]      stat_bwd_beats
);
endmodule
