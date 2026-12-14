//-----------------------------------------------------------------------------
// Reference Solution (Golden): `uarch_raw_cam_core` (`golden_uarch_range_cam`)
// High-Frequency Speculative Load-Store Memory Disambiguation Range CAM:
//   1. Parallel-prefix `top1 + bot1` dual free-slot allocator with same-cycle
//      `~clear_mask_i` sweep bypass reuse & single-slot cross-cacheline support.
//   2. Shared 7-bit entry-port overflow adders + 19-bit per-slot unreset
//      `uarch_dff` (`{cross_cl, end_byte[5:0], start_byte[5:0], line_idx[5:0]}`)
//      + per-slot gated 1-bit `uarch_dffr` `valid_q` (`c12=251 FFs`, `c24=491 FFs`).
//   3. Early (`0.05 ns`) 3-clause 6-bit intra-page / cross-cacheline spatial
//      overlap precomputation split ahead of late (`0.45 ns`) TLB `PA` /
//      `tlb_hit` / `older_mask` final 1-stage qualification + 4KB `page_split2`
//      TLB-miss conservative hazard reporting.
//   4. Parallel-prefix `find_first` (`st0`) & `find_last` (`st1`) one-hot LPT
//      slot arbiters + X-safe flat AOI PC mux into activity-gated `a3` flop.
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

  localparam integer PREF_STAGES = (RAW_ENTRIES <= 2) ? 1 : $clog2(RAW_ENTRIES);

  //---------------------------------------------------------------------------
  // 1. Surviving Valid & Parallel-Prefix `top1 + bot1` Dual Slot Allocator
  //    (Strictly independent of `ld_fire_grant_i` to prevent SCC loops)
  //---------------------------------------------------------------------------
  wire [RAW_ENTRIES-1:0] valid_q;
  wire [RAW_ENTRIES-1:0] surviving_vld = valid_q & (~clear_mask_i);
  wire [RAW_ENTRIES-1:0] free_mask     = ~surviving_vld;

  assign raw_valid_q_o         = valid_q;
  assign raw_surviving_valid_o = surviving_vld;

  wire [RAW_ENTRIES-1:0] free_pref_lo [0:PREF_STAGES];
  wire [RAW_ENTRIES-1:0] free_pref_hi [0:PREF_STAGES];
  assign free_pref_lo[0] = free_mask;
  assign free_pref_hi[0] = free_mask;

  genvar gl;
  generate
    for (gl = 0; gl < PREF_STAGES; gl = gl + 1) begin : g_free_prefix
      localparam integer STEP = (1 << gl);
      assign free_pref_lo[gl+1] = free_pref_lo[gl] | (free_pref_lo[gl] << STEP);
      assign free_pref_hi[gl+1] = free_pref_hi[gl] | (free_pref_hi[gl] >> STEP);
    end
  endgenerate

  wire [RAW_ENTRIES-1:0] first_free_oh    = free_mask & (~(free_pref_lo[PREF_STAGES] << 1));
  wire [RAW_ENTRIES-1:0] last_free_oh     = free_mask & (~(free_pref_hi[PREF_STAGES] >> 1));
  wire                   any_free         = free_pref_lo[PREF_STAGES][RAW_ENTRIES-1];
  wire                   two_or_more_free = |(first_free_oh ^ last_free_oh);

  assign ld0_accept_o  = ld0_req_vld_i & any_free;
  assign ld0_slot_oh_o = ld0_accept_o ? first_free_oh : {RAW_ENTRIES{1'b0}};

  wire ld1_can_alloc   = ld0_req_vld_i ? two_or_more_free : any_free;
  assign ld1_accept_o  = ld1_req_vld_i & ld1_can_alloc;
  assign ld1_slot_oh_o = ld1_accept_o ? last_free_oh : {RAW_ENTRIES{1'b0}};

  //---------------------------------------------------------------------------
  // 2. Shared Entry-Port 7-bit Overflow Adders (Load d4 & Store a2)
  //---------------------------------------------------------------------------
  wire [6:0]  ld0_end_sum = {1'b0, ld0_page_off_i[5:0]} + {2'b00, ld0_size_i} - 7'd1;
  wire [18:0] ld0_pkt     = {ld0_end_sum[6], ld0_end_sum[5:0], ld0_page_off_i[5:0], ld0_page_off_i[11:6]};

  wire [6:0]  ld1_end_sum = {1'b0, ld1_page_off_i[5:0]} + {2'b00, ld1_size_i} - 7'd1;
  wire [18:0] ld1_pkt     = {ld1_end_sum[6], ld1_end_sum[5:0], ld1_page_off_i[5:0], ld1_page_off_i[11:6]};

  wire [6:0]  st0_end_sum = {1'b0, st0_page_off_i[5:0]} + {2'b00, st0_size_i} - 7'd1;
  wire [5:0]  st0_line    = st0_page_off_i[11:6];
  wire [5:0]  st0_start   = st0_page_off_i[5:0];
  wire [5:0]  st0_end     = st0_end_sum[5:0];
  wire        st0_cross   = st0_end_sum[6];
  wire [5:0]  st0_line_p1 = st0_line + 6'd1;
  wire [5:0]  st0_line_m1 = st0_line - 6'd1;
  wire        st0_line_nz = |st0_line;

  wire [6:0]  st1_end_sum = {1'b0, st1_page_off_i[5:0]} + {2'b00, st1_size_i} - 7'd1;
  wire [5:0]  st1_line    = st1_page_off_i[11:6];
  wire [5:0]  st1_start   = st1_page_off_i[5:0];
  wire [5:0]  st1_end     = st1_end_sum[5:0];
  wire        st1_cross   = st1_end_sum[6];
  wire [5:0]  st1_line_p1 = st1_line + 6'd1;
  wire [5:0]  st1_line_m1 = st1_line - 6'd1;
  wire        st1_line_nz = |st1_line;

  //---------------------------------------------------------------------------
  // 3. Per-Slot 19-bit Unreset `uarch_dff` + Gated `valid_q` + Fast-Slow CAM
  //---------------------------------------------------------------------------
  wire [PC_W-1:0] slot_pc_masked [0:RAW_ENTRIES-1];

  genvar gs;
  generate
    for (gs = 0; gs < RAW_ENTRIES; gs = gs + 1) begin : g_cam_slots
      wire wr0      = ld_fire_grant_i & ld0_slot_oh_o[gs];
      wire wr1      = ld_fire_grant_i & ld1_slot_oh_o[gs];
      wire alloc_en = wr0 | wr1;

      wire vld_next   = alloc_en | (valid_q[gs] & (~clear_mask_i[gs]));
      wire vld_upd_en = alloc_en | (valid_q[gs] & clear_mask_i[gs]);

      uarch_dffr #(
        .W (1)
      ) u_valid_dffr (
        .reset (reset_i),
        .clk   (clk),
        .en    (vld_upd_en),
        .din   (vld_next),
        .q     (valid_q[gs])
      );

      wire [18:0] entry_din = ld0_slot_oh_o[gs] ? ld0_pkt : ld1_pkt;
      wire [18:0] entry_raw_q;

      uarch_dff #(
        .W (19)
      ) u_interval_dff (
        .clk (clk),
        .en  (alloc_en),
        .din (entry_din),
        .q   (entry_raw_q)
      );

      // X-safe masking of unreset `uarch_dff` arrays using registered `valid_q`
      wire [18:0]     entry_q        = {19{valid_q[gs]}}   & entry_raw_q;
      wire [PA_W-1:0] slot_pa_masked = {PA_W{valid_q[gs]}} & raw_pa_flat_i[gs*PA_W +: PA_W];
      assign          slot_pc_masked[gs] = {PC_W{valid_q[gs]}} & raw_pc_flat_i[gs*PC_W +: PC_W];

      wire [5:0] slot_line  = entry_q[5:0];
      wire [5:0] slot_start = entry_q[11:6];
      wire [5:0] slot_end   = entry_q[17:12];
      wire       slot_cross = entry_q[18];

      // Early (`0.05 ns`) 3-clause 6-bit intra-page / cross-cacheline overlap (`st0`)
      wire st0_le = (slot_start <= st0_end);
      wire st0_ge = (slot_end   >= st0_start);
      wire st0_c0 = (slot_line == st0_line)         & (st0_cross  | st0_le) & (slot_cross | st0_ge);
      wire st0_c1 = st0_cross                       & (slot_line == st0_line_p1) & st0_le;
      wire st0_c2 = slot_cross & st0_line_nz        & (slot_line == st0_line_m1) & st0_ge;
      wire st0_early_hit = st0_vld_i & surviving_vld[gs] & (st0_c0 | st0_c1 | st0_c2);

      // Late (`0.45 ns`) TLB PA / `tlb_hit` / `older_mask` final 1-stage join (`st0`)
      wire st0_pa_eq = (slot_pa_masked == st0_pa_page_i);
      wire st0_pa_ok = (st0_tlb_hit_i & st0_pa_eq) | (st0_page_split2_i & (~st0_tlb_hit_i));
      assign st0_hazard_mask_o[gs] = st0_early_hit & st0_older_mask_i[gs] & st0_pa_ok;

      // Early (`0.05 ns`) 3-clause 6-bit intra-page / cross-cacheline overlap (`st1`)
      wire st1_le = (slot_start <= st1_end);
      wire st1_ge = (slot_end   >= st1_start);
      wire st1_c0 = (slot_line == st1_line)         & (st1_cross  | st1_le) & (slot_cross | st1_ge);
      wire st1_c1 = st1_cross                       & (slot_line == st1_line_p1) & st1_le;
      wire st1_c2 = slot_cross & st1_line_nz        & (slot_line == st1_line_m1) & st1_ge;
      wire st1_early_hit = st1_vld_i & surviving_vld[gs] & (st1_c0 | st1_c1 | st1_c2);

      // Late (`0.45 ns`) TLB PA / `tlb_hit` / `older_mask` final 1-stage join (`st1`)
      wire st1_pa_eq = (slot_pa_masked == st1_pa_page_i);
      wire st1_pa_ok = (st1_tlb_hit_i & st1_pa_eq) | (st1_page_split2_i & (~st1_tlb_hit_i));
      assign st1_hazard_mask_o[gs] = st1_early_hit & st1_older_mask_i[gs] & st1_pa_ok;
    end
  endgenerate

  //---------------------------------------------------------------------------
  // 4. Parallel-Prefix `a2` LPT One-Hot Arbiters & Activity-Gated `a3` Output
  //---------------------------------------------------------------------------
  wire [RAW_ENTRIES-1:0] st0_pref_lo [0:PREF_STAGES];
  wire [RAW_ENTRIES-1:0] st1_pref_hi [0:PREF_STAGES];
  assign st0_pref_lo[0] = st0_hazard_mask_o;
  assign st1_pref_hi[0] = st1_hazard_mask_o;

  generate
    for (gl = 0; gl < PREF_STAGES; gl = gl + 1) begin : g_lpt_prefix
      localparam integer STEP = (1 << gl);
      assign st0_pref_lo[gl+1] = st0_pref_lo[gl] | (st0_pref_lo[gl] << STEP);
      assign st1_pref_hi[gl+1] = st1_pref_hi[gl] | (st1_pref_hi[gl] >> STEP);
    end
  endgenerate

  wire [RAW_ENTRIES-1:0] st0_lpt_oh = st0_hazard_mask_o & (~(st0_pref_lo[PREF_STAGES] << 1));
  wire [RAW_ENTRIES-1:0] st1_lpt_oh = st1_hazard_mask_o & (~(st1_pref_hi[PREF_STAGES] >> 1));

  assign st0_raw_hazard_o = st0_pref_lo[PREF_STAGES][RAW_ENTRIES-1];
  assign st1_raw_hazard_o = st1_pref_hi[PREF_STAGES][0];

  wire [PC_W-1:0] st0_pc_mux;
  wire [PC_W-1:0] st1_pc_mux;

  genvar gb, gk;
  generate
    for (gb = 0; gb < PC_W; gb = gb + 1) begin : g_lpt_pc_bits
      wire [RAW_ENTRIES-1:0] st0_terms;
      wire [RAW_ENTRIES-1:0] st1_terms;
      for (gk = 0; gk < RAW_ENTRIES; gk = gk + 1) begin : g_lpt_pc_terms
        assign st0_terms[gk] = st0_lpt_oh[gk] & slot_pc_masked[gk][gb];
        assign st1_terms[gk] = st1_lpt_oh[gk] & slot_pc_masked[gk][gb];
      end
      assign st0_pc_mux[gb] = |st0_terms;
      assign st1_pc_mux[gb] = |st1_terms;
    end
  endgenerate

  wire            any_haz_a2 = st0_raw_hazard_o | st1_raw_hazard_o;
  wire [PC_W-1:0] lpt_pc_a2  = st0_raw_hazard_o ? st0_pc_mux : st1_pc_mux;

  wire            lpt_vld_a3_q;
  wire [PC_W-1:0] lpt_pc_a3_q;

  uarch_dffr #(
    .W (1)
  ) u_lpt_vld_a3_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (any_haz_a2 | lpt_vld_a3_q),
    .din   (any_haz_a2),
    .q     (lpt_vld_a3_q)
  );

  uarch_dff #(
    .W (PC_W)
  ) u_lpt_pc_a3_dff (
    .clk (clk),
    .en  (any_haz_a2),
    .din (lpt_pc_a2),
    .q   (lpt_pc_a3_q)
  );

  assign lpt_train_vld_a3_o = lpt_vld_a3_q;
  assign lpt_train_pc_a3_o  = {PC_W{lpt_vld_a3_q}} & lpt_pc_a3_q;

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
