//-----------------------------------------------------------------------------
// Reference Solution (Heterogeneous Alt): `uarch_raw_cam_core`
// (`alt_12bit_fullpage_cmp`)
// Microarchitectural alternative to Golden's 19-bit 64B-folded interval CAM:
//   1. Stores full 12-bit 4KB page offsets `{end_12b[11:0], start_12b[11:0]}`
//      (`24 bits` per slot in unreset `uarch_dff` -> `c12=311 FFs, c24=611 FFs`)
//      and evaluates direct 12-bit `[0..4095]` closed-interval comparisons.
//   2. Uses two-stage `first_free` + masked `second_first_free` dual-Load slot
//      allocation and highest-index (`bot1`) LPT slot selection for both `st0`
//      and `st1` (verifying zero false rejection of valid equivalence-class designs).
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
  // 1. Two-Stage `first_free` + `second_first_free` Dual Slot Allocator
  //---------------------------------------------------------------------------
  wire [RAW_ENTRIES-1:0] valid_q;
  wire [RAW_ENTRIES-1:0] surviving_vld = valid_q & (~clear_mask_i);
  wire [RAW_ENTRIES-1:0] free_mask     = ~surviving_vld;

  assign raw_valid_q_o         = valid_q;
  assign raw_surviving_valid_o = surviving_vld;

  wire [RAW_ENTRIES-1:0] pref1 [0:PREF_STAGES];
  assign pref1[0] = free_mask;

  genvar gl;
  generate
    for (gl = 0; gl < PREF_STAGES; gl = gl + 1) begin : g_pref1
      localparam integer STEP = (1 << gl);
      assign pref1[gl+1] = pref1[gl] | (pref1[gl] << STEP);
    end
  endgenerate

  wire [RAW_ENTRIES-1:0] first_free_oh = free_mask & (~(pref1[PREF_STAGES] << 1));
  wire                   any_free      = pref1[PREF_STAGES][RAW_ENTRIES-1];
  wire [RAW_ENTRIES-1:0] rem_free_mask = free_mask & (~first_free_oh);

  wire [RAW_ENTRIES-1:0] pref2 [0:PREF_STAGES];
  assign pref2[0] = rem_free_mask;

  generate
    for (gl = 0; gl < PREF_STAGES; gl = gl + 1) begin : g_pref2
      localparam integer STEP = (1 << gl);
      assign pref2[gl+1] = pref2[gl] | (pref2[gl] << STEP);
    end
  endgenerate

  wire [RAW_ENTRIES-1:0] second_free_oh = rem_free_mask & (~(pref2[PREF_STAGES] << 1));
  wire                   has_second     = pref2[PREF_STAGES][RAW_ENTRIES-1];

  assign ld0_accept_o  = ld0_req_vld_i & any_free;
  assign ld0_slot_oh_o = ld0_accept_o ? first_free_oh : {RAW_ENTRIES{1'b0}};

  assign ld1_accept_o  = ld1_req_vld_i & (ld0_req_vld_i ? has_second : any_free);
  assign ld1_slot_oh_o = ld1_accept_o  ? (ld0_req_vld_i ? second_free_oh : first_free_oh)
                                       : {RAW_ENTRIES{1'b0}};

  //---------------------------------------------------------------------------
  // 2. Full-Page 12-bit `[start_12b .. end_12b]` Range Calculation
  //---------------------------------------------------------------------------
  wire [11:0] ld0_end_12b = ld0_page_off_i + {7'd0, ld0_size_i} - 12'd1;
  wire [23:0] ld0_pkt_24b = {ld0_end_12b, ld0_page_off_i};

  wire [11:0] ld1_end_12b = ld1_page_off_i + {7'd0, ld1_size_i} - 12'd1;
  wire [23:0] ld1_pkt_24b = {ld1_end_12b, ld1_page_off_i};

  wire [11:0] st0_start_12b = st0_page_off_i;
  wire [11:0] st0_end_12b   = st0_page_off_i + {7'd0, st0_size_i} - 12'd1;

  wire [11:0] st1_start_12b = st1_page_off_i;
  wire [11:0] st1_end_12b   = st1_page_off_i + {7'd0, st1_size_i} - 12'd1;

  //---------------------------------------------------------------------------
  // 3. Per-Slot 24-bit Unreset `uarch_dff` + Full 12-bit Interval CAM
  //---------------------------------------------------------------------------
  wire [PC_W-1:0] slot_pc_masked [0:RAW_ENTRIES-1];

  genvar gs;
  generate
    for (gs = 0; gs < RAW_ENTRIES; gs = gs + 1) begin : g_fullpage_slots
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

      wire [23:0] range_raw_q;
      uarch_dff #(
        .W (24)
      ) u_range24_dff (
        .clk (clk),
        .en  (alloc_en),
        .din (wr0 ? ld0_pkt_24b : ld1_pkt_24b),
        .q   (range_raw_q)
      );

      wire [23:0]     range_q        = {24{valid_q[gs]}}   & range_raw_q;
      wire [PA_W-1:0] slot_pa_masked = {PA_W{valid_q[gs]}} & raw_pa_flat_i[gs*PA_W +: PA_W];
      assign          slot_pc_masked[gs] = {PC_W{valid_q[gs]}} & raw_pc_flat_i[gs*PC_W +: PC_W];

      wire [11:0] slot_start_12b = range_q[11:0];
      wire [11:0] slot_end_12b   = range_q[23:12];

      wire st0_ovlp  = (slot_start_12b <= st0_end_12b) & (slot_end_12b >= st0_start_12b);
      wire st0_early = st0_vld_i & surviving_vld[gs] & st0_ovlp;
      wire st0_pa_ok = (st0_tlb_hit_i & (slot_pa_masked == st0_pa_page_i))
                     | (st0_page_split2_i & (~st0_tlb_hit_i));
      assign st0_hazard_mask_o[gs] = st0_early & st0_older_mask_i[gs] & st0_pa_ok;

      wire st1_ovlp  = (slot_start_12b <= st1_end_12b) & (slot_end_12b >= st1_start_12b);
      wire st1_early = st1_vld_i & surviving_vld[gs] & st1_ovlp;
      wire st1_pa_ok = (st1_tlb_hit_i & (slot_pa_masked == st1_pa_page_i))
                     | (st1_page_split2_i & (~st1_tlb_hit_i));
      assign st1_hazard_mask_o[gs] = st1_early & st1_older_mask_i[gs] & st1_pa_ok;
    end
  endgenerate

  //---------------------------------------------------------------------------
  // 4. Highest-Slot (`bot1`) LPT One-Hot Arbiters & `a3` Output
  //---------------------------------------------------------------------------
  assign st0_raw_hazard_o = |st0_hazard_mask_o;
  assign st1_raw_hazard_o = |st1_hazard_mask_o;

  wire [RAW_ENTRIES-1:0] sel_mask = st0_raw_hazard_o ? st0_hazard_mask_o : st1_hazard_mask_o;
  wire [RAW_ENTRIES-1:0] lpt_pref_hi [0:PREF_STAGES];
  assign lpt_pref_hi[0] = sel_mask;

  generate
    for (gl = 0; gl < PREF_STAGES; gl = gl + 1) begin : g_lpt_hi
      localparam integer STEP = (1 << gl);
      assign lpt_pref_hi[gl+1] = lpt_pref_hi[gl] | (lpt_pref_hi[gl] >> STEP);
    end
  endgenerate

  wire [RAW_ENTRIES-1:0] lpt_sel_oh = sel_mask & (~(lpt_pref_hi[PREF_STAGES] >> 1));
  wire [PC_W-1:0]        lpt_pc_a2;

  genvar gb, gk;
  generate
    for (gb = 0; gb < PC_W; gb = gb + 1) begin : g_pc_bits
      wire [RAW_ENTRIES-1:0] terms;
      for (gk = 0; gk < RAW_ENTRIES; gk = gk + 1) begin : g_pc_k
        assign terms[gk] = lpt_sel_oh[gk] & slot_pc_masked[gk][gb];
      end
      assign lpt_pc_a2[gb] = |terms;
    end
  endgenerate

  wire            any_haz_a2 = st0_raw_hazard_o | st1_raw_hazard_o;
  wire            lpt_vld_a3_q;
  wire [PC_W-1:0] lpt_pc_a3_q;

  uarch_dffr #(
    .W (1)
  ) u_lpt_vld_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (any_haz_a2 | lpt_vld_a3_q),
    .din   (any_haz_a2),
    .q     (lpt_vld_a3_q)
  );

  uarch_dff #(
    .W (PC_W)
  ) u_lpt_pc_dff (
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
