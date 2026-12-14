//-----------------------------------------------------------------------------
// PPA Anti-Pattern Mutant #1: `mut_bloat_128b_bytemask`
// Brute-force dual-cacheline 128-bit byte-mask CAM (`6-bit base_line + 128-bit
// byte bitmap = 134 bits/slot` -> `c12 = 1,631 FFs`, `c24 = 3,251 FFs`, 6.6x
// flop bloat!) coupled with late-signal-first 128-bit mask gating and an O(N)
// serial priority chain on late `st*_pa_page_i` / `st*_older_mask_i`.
// Functionally & cycle-accurately 100% compliant (passes L2/L3/L4/L5.A),
// severely penalized on L5.B Area, Timing, Power & Flop Compactness!
//-----------------------------------------------------------------------------

`include "uarch_header.sv"

module uarch_raw_cam_core #(
  parameter integer RAW_ENTRIES = 24,
  parameter integer PA_W        = 12,
  parameter integer PC_W        = 10
) (
  input  wire                         clk,
  input  wire                         reset_i,

  input  wire [RAW_ENTRIES-1:0]       clear_mask_i,
  input  wire                         ld_fire_grant_i,

  input  wire                         ld0_req_vld_i,
  input  wire [11:0]                  ld0_page_off_i,
  input  wire [4:0]                   ld0_size_i,
  output wire                         ld0_accept_o,
  output wire [RAW_ENTRIES-1:0]       ld0_slot_oh_o,

  input  wire                         ld1_req_vld_i,
  input  wire [11:0]                  ld1_page_off_i,
  input  wire [4:0]                   ld1_size_i,
  output wire                         ld1_accept_o,
  output wire [RAW_ENTRIES-1:0]       ld1_slot_oh_o,

  input  wire [RAW_ENTRIES*PA_W-1:0]  raw_pa_flat_i,
  input  wire [RAW_ENTRIES*PC_W-1:0]  raw_pc_flat_i,

  output wire [RAW_ENTRIES-1:0]       raw_surviving_valid_o,
  output wire [RAW_ENTRIES-1:0]       raw_valid_q_o,

  input  wire                         st0_vld_i,
  input  wire [PA_W-1:0]              st0_pa_page_i,
  input  wire [11:0]                  st0_page_off_i,
  input  wire [4:0]                   st0_size_i,
  input  wire                         st0_page_split2_i,
  input  wire                         st0_tlb_hit_i,
  input  wire [RAW_ENTRIES-1:0]       st0_older_mask_i,
  output wire                         st0_raw_hazard_o,
  output wire [RAW_ENTRIES-1:0]       st0_hazard_mask_o,

  input  wire                         st1_vld_i,
  input  wire [PA_W-1:0]              st1_pa_page_i,
  input  wire [11:0]                  st1_page_off_i,
  input  wire [4:0]                   st1_size_i,
  input  wire                         st1_page_split2_i,
  input  wire                         st1_tlb_hit_i,
  input  wire [RAW_ENTRIES-1:0]       st1_older_mask_i,
  output wire                         st1_raw_hazard_o,
  output wire [RAW_ENTRIES-1:0]       st1_hazard_mask_o,

  output wire                         lpt_train_vld_a3_o,
  output wire [PC_W-1:0]              lpt_train_pc_a3_o
);

  wire [RAW_ENTRIES-1:0] valid_q;
  wire [RAW_ENTRIES-1:0] surviving_vld = valid_q & (~clear_mask_i);
  wire [RAW_ENTRIES-1:0] free_mask     = ~surviving_vld;

  assign raw_valid_q_o         = valid_q;
  assign raw_surviving_valid_o = surviving_vld;

  // Dual free-slot finder
  reg  [RAW_ENTRIES-1:0] first_free_oh;
  reg  [RAW_ENTRIES-1:0] last_free_oh;
  reg                    found_first;
  reg                    found_last;

  always_comb begin : u_alloc_scan
    integer k;
    first_free_oh = {RAW_ENTRIES{1'b0}};
    last_free_oh  = {RAW_ENTRIES{1'b0}};
    found_first   = 1'b0;
    found_last    = 1'b0;
    for (k = 0; k < RAW_ENTRIES; k = k + 1) begin
      if (free_mask[k] && !found_first) begin
        first_free_oh[k] = 1'b1;
        found_first      = 1'b1;
      end
    end
    for (k = RAW_ENTRIES - 1; k >= 0; k = k - 1) begin
      if (free_mask[k] && !found_last) begin
        last_free_oh[k] = 1'b1;
        found_last      = 1'b1;
      end
    end
  end

  wire two_or_more_free = |(first_free_oh ^ last_free_oh);
  assign ld0_accept_o   = ld0_req_vld_i & found_first;
  assign ld0_slot_oh_o  = ld0_accept_o ? first_free_oh : {RAW_ENTRIES{1'b0}};
  assign ld1_accept_o   = ld1_req_vld_i & (ld0_req_vld_i ? two_or_more_free : found_first);
  assign ld1_slot_oh_o  = ld1_accept_o ? last_free_oh : {RAW_ENTRIES{1'b0}};

  // Brute-force 128-bit dual-cacheline byte-mask expansion (`ld0`, `ld1`, `st0`, `st1`)
  wire [6:0]   ld0_end_sum   = {1'b0, ld0_page_off_i[5:0]} + {2'b00, ld0_size_i} - 7'd1;
  wire         ld0_cross     = ld0_end_sum[6];
  wire         ld0_odd_cross = ld0_page_off_i[6] & ld0_cross;
  wire [5:0]   ld0_base_line = ld0_odd_cross ? ld0_page_off_i[11:6] : {ld0_page_off_i[11:7], 1'b0};
  wire [6:0]   ld0_win_shift = {ld0_page_off_i[6] & (~ld0_cross), ld0_page_off_i[5:0]};
  wire [127:0] ld0_bmap_din  = ((128'd1 << ld0_size_i) - 128'd1) << ld0_win_shift;

  wire [6:0]   ld1_end_sum   = {1'b0, ld1_page_off_i[5:0]} + {2'b00, ld1_size_i} - 7'd1;
  wire         ld1_cross     = ld1_end_sum[6];
  wire         ld1_odd_cross = ld1_page_off_i[6] & ld1_cross;
  wire [5:0]   ld1_base_line = ld1_odd_cross ? ld1_page_off_i[11:6] : {ld1_page_off_i[11:7], 1'b0};
  wire [6:0]   ld1_win_shift = {ld1_page_off_i[6] & (~ld1_cross), ld1_page_off_i[5:0]};
  wire [127:0] ld1_bmap_din  = ((128'd1 << ld1_size_i) - 128'd1) << ld1_win_shift;

  wire [127:0] st0_port_bmap = ((128'd1 << st0_size_i) - 128'd1) << st0_page_off_i[5:0];
  wire [127:0] st1_port_bmap = ((128'd1 << st1_size_i) - 128'd1) << st1_page_off_i[5:0];

  wire [PC_W-1:0] slot_pc_masked [0:RAW_ENTRIES-1];

  genvar gs;
  generate
    for (gs = 0; gs < RAW_ENTRIES; gs = gs + 1) begin : g_bloat_slots
      reg         vld_r;
      reg [5:0]   base_line_r;
      reg [127:0] bmap_r;

      wire wr0      = ld_fire_grant_i & ld0_slot_oh_o[gs];
      wire wr1      = ld_fire_grant_i & ld1_slot_oh_o[gs];
      wire alloc_en = wr0 | wr1;

      always_ff @(posedge clk or posedge reset_i) begin : u_slot_reg
        if (reset_i == 1'b1) begin
          vld_r       <= 1'b0;
          base_line_r <= 6'd0;
          bmap_r      <= 128'd0;
        end else begin
          if (alloc_en) begin
            vld_r       <= 1'b1;
            base_line_r <= ld0_slot_oh_o[gs] ? ld0_base_line : ld1_base_line;
            bmap_r      <= ld0_slot_oh_o[gs] ? ld0_bmap_din  : ld1_bmap_din;
          end else if (clear_mask_i[gs]) begin
            vld_r       <= 1'b0;
          end
        end
      end

      assign valid_q[gs]        = vld_r;
      assign slot_pc_masked[gs] = {PC_W{vld_r}} & raw_pc_flat_i[gs*PC_W +: PC_W];

      wire [PA_W-1:0] s_pa = {PA_W{vld_r}} & raw_pa_flat_i[gs*PA_W +: PA_W];

      // Anti-pattern: late signals (`0.45 ns`) gate the 128-bit store mask BEFORE
      // 128-bit alignment and 128-bit bitwise-AND reduction!
      wire st0_late_ok = st0_vld_i & surviving_vld[gs] & st0_older_mask_i[gs]
                       & ((st0_tlb_hit_i & (s_pa == st0_pa_page_i)) | (st0_page_split2_i & (~st0_tlb_hit_i)));
      wire st1_late_ok = st1_vld_i & surviving_vld[gs] & st1_older_mask_i[gs]
                       & ((st1_tlb_hit_i & (s_pa == st1_pa_page_i)) | (st1_page_split2_i & (~st1_tlb_hit_i)));

      wire [5:0]   base_p1     = base_line_r + 6'd1;
      wire [5:0]   base_m1     = base_line_r - 6'd1;
      wire [127:0] st0_gated_b = {128{st0_late_ok}} & st0_port_bmap;
      wire [127:0] st0_aln_b   = (st0_page_off_i[11:6] == base_line_r)                     ? st0_gated_b :
                                 ((base_line_r != 6'd63) && (st0_page_off_i[11:6] == base_p1)) ? {st0_gated_b[63:0], 64'd0} :
                                 ((|base_line_r)         && (st0_page_off_i[11:6] == base_m1)) ? {64'd0, st0_gated_b[127:64]} : 128'd0;

      wire [127:0] st1_gated_b = {128{st1_late_ok}} & st1_port_bmap;
      wire [127:0] st1_aln_b   = (st1_page_off_i[11:6] == base_line_r)                     ? st1_gated_b :
                                 ((base_line_r != 6'd63) && (st1_page_off_i[11:6] == base_p1)) ? {st1_gated_b[63:0], 64'd0} :
                                 ((|base_line_r)         && (st1_page_off_i[11:6] == base_m1)) ? {64'd0, st1_gated_b[127:64]} : 128'd0;

      assign st0_hazard_mask_o[gs] = |(bmap_r & st0_aln_b);
      assign st1_hazard_mask_o[gs] = |(bmap_r & st1_aln_b);
    end
  endgenerate

  // Anti-pattern #2: Deep O(N) serial arithmetic/priority chain on late `st*_hazard_mask_o`
  wire [5:0]     st0_cnt_chain [0:RAW_ENTRIES];
  wire [5:0]     st1_cnt_chain [0:RAW_ENTRIES];
  wire [PC_W-1:0] st0_pc_chain [0:RAW_ENTRIES];
  wire [PC_W-1:0] st1_pc_chain [0:RAW_ENTRIES];

  assign st0_cnt_chain[0] = 6'd0;
  assign st1_cnt_chain[0] = 6'd0;
  assign st0_pc_chain[0]  = {PC_W{1'b0}};
  assign st1_pc_chain[0]  = {PC_W{1'b0}};

  genvar gk;
  generate
    for (gk = 0; gk < RAW_ENTRIES; gk = gk + 1) begin : g_serial_lpt
      assign st0_cnt_chain[gk+1] = st0_cnt_chain[gk] + {5'd0, st0_hazard_mask_o[gk]};
      assign st0_pc_chain[gk+1]  = (st0_hazard_mask_o[gk] && (st0_cnt_chain[gk] == 6'd0))
                                 ? slot_pc_masked[gk] : st0_pc_chain[gk];

      assign st1_cnt_chain[gk+1] = st1_cnt_chain[gk] + {5'd0, st1_hazard_mask_o[gk]};
      assign st1_pc_chain[gk+1]  = (st1_hazard_mask_o[gk] && (st1_cnt_chain[gk] == 6'd0))
                                 ? slot_pc_masked[gk] : st1_pc_chain[gk];
    end
  endgenerate

  assign st0_raw_hazard_o = (st0_cnt_chain[RAW_ENTRIES] != 6'd0);
  assign st1_raw_hazard_o = (st1_cnt_chain[RAW_ENTRIES] != 6'd0);

  wire            any_haz_a2 = st0_raw_hazard_o | st1_raw_hazard_o;
  wire [PC_W-1:0] sel_pc_a2  = st0_raw_hazard_o ? st0_pc_chain[RAW_ENTRIES] : st1_pc_chain[RAW_ENTRIES];

  reg             lpt_vld_a3_q;
  reg  [PC_W-1:0] lpt_pc_a3_q;

  always_ff @(posedge clk or posedge reset_i) begin : u_lpt_a3_reg
    if (reset_i == 1'b1) begin
      lpt_vld_a3_q <= 1'b0;
      lpt_pc_a3_q  <= {PC_W{1'b0}};
    end else begin
      lpt_vld_a3_q <= any_haz_a2;
      lpt_pc_a3_q  <= any_haz_a2 ? sel_pc_a2 : (~lpt_pc_a3_q);
    end
  end

  assign lpt_train_vld_a3_o = lpt_vld_a3_q;
  assign lpt_train_pc_a3_o  = lpt_vld_a3_q ? lpt_pc_a3_q : {PC_W{1'b0}};

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
