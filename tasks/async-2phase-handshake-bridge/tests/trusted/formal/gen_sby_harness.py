"""Generate the scaled, multi-clock SymbiYosys harness for `async_2phase_handshake_bridge`."""

from __future__ import annotations

TOP = 'async_2phase_handshake_bridge'
HARNESS = 'async_2phase_handshake_bridge_formal_harness'
RESET_EDGES = 4
FORMAL_PARAMS: dict[str, int] = {'DATA_W': 16, 'CHAN_CAP': 4}
HAS_T01 = True
HAS_T02 = True

_HARNESS_SV = "module async_2phase_handshake_bridge_formal_harness;\n  (* gclk *) reg gclk;\n  reg [7:0] step = 8'd0;\n  (* anyseq *) reg src_clk;\n  (* anyseq *) reg src_rst_n;\n  (* anyseq *) reg dst_clk;\n  (* anyseq *) reg dst_rst_n;\n  (* anyseq *) reg cfg_clk;\n  (* anyseq *) reg cfg_rst_n;\n  (* anyseq *) reg fwd_in_valid;\n  wire fwd_in_ready;\n  (* anyseq *) reg [15:0] fwd_in_data;\n  (* anyseq *) reg fwd_in_last;\n  wire bwd_out_valid;\n  (* anyseq *) reg bwd_out_ready;\n  wire [15:0] bwd_out_data;\n  wire dst_req;\n  (* anyseq *) reg dst_ack;\n  wire [15:0] dst_data;\n  wire dst_last;\n  (* anyseq *) reg rsp_req;\n  wire rsp_ack;\n  (* anyseq *) reg [15:0] rsp_data;\n  (* anyseq *) reg cfg_4phase_en;\n  (* anyseq *) reg cfg_stat_clr;\n  wire stat_busy;\n  wire stat_fwd_busy;\n  wire stat_bwd_busy;\n  wire [15:0] stat_fwd_beats;\n  wire [15:0] stat_fwd_pkts;\n  wire [15:0] stat_bwd_beats;\n\n  reg src_clk_q = 1'd0;\n  reg src_rst_n_q = 1'd0;\n  reg dst_clk_q = 1'd0;\n  reg dst_rst_n_q = 1'd0;\n  reg cfg_clk_q = 1'd0;\n  reg cfg_rst_n_q = 1'd0;\n  reg fwd_in_valid_q = 1'd0;\n  reg fwd_in_ready_q = 1'd0;\n  reg [15:0] fwd_in_data_q = 16'd0;\n  reg fwd_in_last_q = 1'd0;\n  reg bwd_out_valid_q = 1'd0;\n  reg bwd_out_ready_q = 1'd0;\n  reg [15:0] bwd_out_data_q = 16'd0;\n  reg dst_req_q = 1'd0;\n  reg dst_ack_q = 1'd0;\n  reg [15:0] dst_data_q = 16'd0;\n  reg dst_last_q = 1'd0;\n  reg rsp_req_q = 1'd0;\n  reg rsp_ack_q = 1'd0;\n  reg [15:0] rsp_data_q = 16'd0;\n  reg cfg_4phase_en_q = 1'd0;\n  reg cfg_stat_clr_q = 1'd0;\n  reg stat_busy_q = 1'd0;\n  reg stat_fwd_busy_q = 1'd0;\n  reg stat_bwd_busy_q = 1'd0;\n  reg [15:0] stat_fwd_beats_q = 16'd0;\n  reg [15:0] stat_fwd_pkts_q = 16'd0;\n  reg [15:0] stat_bwd_beats_q = 16'd0;\n\n  wire rose_src_clk = src_clk & ~src_clk_q;\n  reg [2:0] redges_src_clk = 3'd0;\n  wire rose_dst_clk = dst_clk & ~dst_clk_q;\n  reg [2:0] redges_dst_clk = 3'd0;\n  wire rose_cfg_clk = cfg_clk & ~cfg_clk_q;\n  reg [2:0] redges_cfg_clk = 3'd0;\n\n  async_2phase_handshake_bridge dut (.src_clk(src_clk), .src_rst_n(src_rst_n), .dst_clk(dst_clk), .dst_rst_n(dst_rst_n), .cfg_clk(cfg_clk), .cfg_rst_n(cfg_rst_n), .fwd_in_valid(fwd_in_valid), .fwd_in_ready(fwd_in_ready), .fwd_in_data(fwd_in_data), .fwd_in_last(fwd_in_last), .bwd_out_valid(bwd_out_valid), .bwd_out_ready(bwd_out_ready), .bwd_out_data(bwd_out_data), .dst_req(dst_req), .dst_ack(dst_ack), .dst_data(dst_data), .dst_last(dst_last), .rsp_req(rsp_req), .rsp_ack(rsp_ack), .rsp_data(rsp_data), .cfg_4phase_en(cfg_4phase_en), .cfg_stat_clr(cfg_stat_clr), .stat_busy(stat_busy), .stat_fwd_busy(stat_fwd_busy), .stat_bwd_busy(stat_bwd_busy), .stat_fwd_beats(stat_fwd_beats), .stat_fwd_pkts(stat_fwd_pkts), .stat_bwd_beats(stat_bwd_beats));\n\n  always @(posedge gclk) begin\n    if (step != 8'hff) step <= step + 8'd1;\n    src_clk_q <= src_clk;\n    src_rst_n_q <= src_rst_n;\n    dst_clk_q <= dst_clk;\n    dst_rst_n_q <= dst_rst_n;\n    cfg_clk_q <= cfg_clk;\n    cfg_rst_n_q <= cfg_rst_n;\n    fwd_in_valid_q <= fwd_in_valid;\n    fwd_in_ready_q <= fwd_in_ready;\n    fwd_in_data_q <= fwd_in_data;\n    fwd_in_last_q <= fwd_in_last;\n    bwd_out_valid_q <= bwd_out_valid;\n    bwd_out_ready_q <= bwd_out_ready;\n    bwd_out_data_q <= bwd_out_data;\n    dst_req_q <= dst_req;\n    dst_ack_q <= dst_ack;\n    dst_data_q <= dst_data;\n    dst_last_q <= dst_last;\n    rsp_req_q <= rsp_req;\n    rsp_ack_q <= rsp_ack;\n    rsp_data_q <= rsp_data;\n    cfg_4phase_en_q <= cfg_4phase_en;\n    cfg_stat_clr_q <= cfg_stat_clr;\n    stat_busy_q <= stat_busy;\n    stat_fwd_busy_q <= stat_fwd_busy;\n    stat_bwd_busy_q <= stat_bwd_busy;\n    stat_fwd_beats_q <= stat_fwd_beats;\n    stat_fwd_pkts_q <= stat_fwd_pkts;\n    stat_bwd_beats_q <= stat_bwd_beats;\n    if (rose_src_clk && !src_rst_n_q && redges_src_clk != 3'd7) redges_src_clk <= redges_src_clk + 3'd1;\n    if (rose_dst_clk && !dst_rst_n_q && redges_dst_clk != 3'd7) redges_dst_clk <= redges_dst_clk + 3'd1;\n    if (rose_cfg_clk && !cfg_rst_n_q && redges_cfg_clk != 3'd7) redges_cfg_clk <= redges_cfg_clk + 3'd1;\n  end\n\n  always @* begin\n    if (step == 0) assume (!src_clk && !src_rst_n && !dst_clk && !dst_rst_n && !cfg_clk && !cfg_rst_n);\n    if (step != 0 && src_rst_n_q) assume (src_rst_n);\n    if (step != 0 && !src_rst_n_q && src_rst_n) assume (rose_src_clk && redges_src_clk >= 3'd4);\n    if (step != 0 && dst_rst_n_q) assume (dst_rst_n);\n    if (step != 0 && !dst_rst_n_q && dst_rst_n) assume (rose_dst_clk && redges_dst_clk >= 3'd4);\n    if (step != 0 && cfg_rst_n_q) assume (cfg_rst_n);\n    if (step != 0 && !cfg_rst_n_q && cfg_rst_n) assume (rose_cfg_clk && redges_cfg_clk >= 3'd4);\n    if (!src_rst_n) assume (fwd_in_valid == 1'd0);\n    if (step != 0 && !rose_src_clk) assume (fwd_in_valid == fwd_in_valid_q && fwd_in_data == fwd_in_data_q && fwd_in_last == fwd_in_last_q && bwd_out_ready == bwd_out_ready_q);\n    if (!dst_rst_n) assume (dst_ack == 1'd0 && rsp_req == 1'd0);\n    if (step != 0 && !rose_dst_clk) assume (dst_ack == dst_ack_q && rsp_req == rsp_req_q && rsp_data == rsp_data_q);\n    if (!cfg_rst_n) assume (cfg_4phase_en == 1'd0 && cfg_stat_clr == 1'd0);\n    if (step != 0 && !rose_cfg_clk) assume (cfg_4phase_en == cfg_4phase_en_q && cfg_stat_clr == cfg_stat_clr_q);\n    if (!src_rst_n) t02_src_clk_quiet: assert (fwd_in_ready == 1'd0 && bwd_out_valid == 1'd0);\n    if (!dst_rst_n) t02_dst_clk_quiet: assert (dst_req == 1'd0 && rsp_ack == 1'd0);\n    if (!cfg_rst_n) t02_cfg_clk_quiet: assert (stat_busy == 1'd0 && stat_fwd_busy == 1'd0 && stat_bwd_busy == 1'd0 && stat_fwd_beats == 16'd0 && stat_fwd_pkts == 16'd0 && stat_bwd_beats == 16'd0);\n    if (src_rst_n) nonvacuous_reset_release: cover (1'b1);\n    if (step > 0 && src_rst_n && src_rst_n_q && !rose_src_clk) t01_src_clk_sync_out: assert (fwd_in_ready == fwd_in_ready_q && bwd_out_valid == bwd_out_valid_q && bwd_out_data == bwd_out_data_q);\n    if (step > 0 && dst_rst_n && dst_rst_n_q && !rose_dst_clk) t01_dst_clk_sync_out: assert (dst_req == dst_req_q && dst_data == dst_data_q && dst_last == dst_last_q && rsp_ack == rsp_ack_q);\n    if (step > 0 && cfg_rst_n && cfg_rst_n_q && !rose_cfg_clk) t01_cfg_clk_sync_out: assert (stat_busy == stat_busy_q && stat_fwd_busy == stat_fwd_busy_q && stat_bwd_busy == stat_bwd_busy_q && stat_fwd_beats == stat_fwd_beats_q && stat_fwd_pkts == stat_fwd_pkts_q && stat_bwd_beats == stat_bwd_beats_q);\n  end\nendmodule\n"


def harness_sv() -> str:
    return _HARNESS_SV


def sby_config(depth: int, timeout: int, mode: str = "bmc") -> str:
    engine = "smtbmc --keep-going bitwuzla" if mode == "bmc" else "smtbmc bitwuzla"
    return "\n".join((
        "[options]",
        f"mode {mode}",
        f"depth {depth}",
        "multiclock on",
        f"timeout {timeout}",
        "",
        "[engines]",
        engine,
        "",
        "[script]",
        "read_rtlil dut.il",
        "read_verilog -sv -formal harness.sv",
        f"prep -top {HARNESS}",
        "",
        "[files]",
        "dut.il",
        "harness.sv",
        "",
    ))
