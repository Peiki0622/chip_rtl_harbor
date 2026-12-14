//-----------------------------------------------------------------------------
// PPA Anti-Pattern Mutant #2: `mut_coarse_clkgate`
// Bypasses `shared/uarch_dff.sv` and `uarch_dffr.sv` (`dff_instances = 0`,
// `dffr_instances = 0`), stores redundant un-compressed `{start_12b, end_12b,
// size_5b}` with a reset-heavy coarse free-running toggle across all 24 slots,
// and toggles `lpt_pc_a3_q` EVERY clock cycle without hazard clock-gating!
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

  reg  [RAW_ENTRIES-1:0] valid_q;
  reg  [11:0]            slot_start_q [0:RAW_ENTRIES-1];
  reg  [11:0]            slot_end_q   [0:RAW_ENTRIES-1];
  reg  [4:0]             slot_size_q  [0:RAW_ENTRIES-1];
  reg                    toggle_salt_q;
  reg                    lpt_vld_a3_q;
  reg  [PC_W-1:0]        lpt_pc_a3_q;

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
    for (gl = 0; gl < PREF_STAGES; gl = gl + 1) begin : g_free_pref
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
  assign ld1_accept_o  = ld1_req_vld_i & (ld0_req_vld_i ? two_or_more_free : any_free);
  assign ld1_slot_oh_o = ld1_accept_o ? last_free_oh : {RAW_ENTRIES{1'b0}};

  wire [11:0] ld0_end_12b = ld0_page_off_i + {7'd0, ld0_size_i} - 12'd1;
  wire [11:0] ld1_end_12b = ld1_page_off_i + {7'd0, ld1_size_i} - 12'd1;

  // Coarse / un-gated reset-heavy flop array: empty slots & LPT PC toggle every cycle!
  integer si;
  always_ff @(posedge clk or posedge reset_i) begin : u_coarse_regs
    if (reset_i == 1'b1) begin
      valid_q       <= {RAW_ENTRIES{1'b0}};
      toggle_salt_q <= 1'b0;
      for (si = 0; si < RAW_ENTRIES; si = si + 1) begin
        slot_start_q[si] <= 12'd0;
        slot_end_q[si]   <= 12'd0;
        slot_size_q[si]  <= 5'd0;
      end
    end else begin
      toggle_salt_q <= ~toggle_salt_q;
      for (si = 0; si < RAW_ENTRIES; si = si + 1) begin
        if (ld_fire_grant_i && ld0_slot_oh_o[si]) begin
          valid_q[si]      <= 1'b1;
          slot_start_q[si] <= ld0_page_off_i;
          slot_end_q[si]   <= ld0_end_12b;
          slot_size_q[si]  <= ld0_size_i;
        end else if (ld_fire_grant_i && ld1_slot_oh_o[si]) begin
          valid_q[si]      <= 1'b1;
          slot_start_q[si] <= ld1_page_off_i;
          slot_end_q[si]   <= ld1_end_12b;
          slot_size_q[si]  <= ld1_size_i;
        end else if (clear_mask_i[si] || !valid_q[si]) begin
          valid_q[si]      <= 1'b0;
          slot_start_q[si] <= ld0_page_off_i ^ {12{toggle_salt_q}};
          slot_end_q[si]   <= st0_page_off_i ^ {12{~toggle_salt_q}};
          slot_size_q[si]  <= ld0_size_i     ^ {5{toggle_salt_q}};
        end
      end
    end
  end

  wire [11:0]     st0_end_12b = st0_page_off_i + {7'd0, st0_size_i} - 12'd1;
  wire [11:0]     st1_end_12b = st1_page_off_i + {7'd0, st1_size_i} - 12'd1;
  wire [PC_W-1:0] slot_pc_masked [0:RAW_ENTRIES-1];

  genvar gs;
  generate
    for (gs = 0; gs < RAW_ENTRIES; gs = gs + 1) begin : g_cmp
      wire [PA_W-1:0] slot_pa_masked = {PA_W{valid_q[gs]}} & raw_pa_flat_i[gs*PA_W +: PA_W];
      assign          slot_pc_masked[gs] = {PC_W{valid_q[gs]}} & raw_pc_flat_i[gs*PC_W +: PC_W];

      wire [11:0] eff_end = (|slot_size_q[gs]) ? slot_end_q[gs] : (slot_start_q[gs] + {7'd0, slot_size_q[gs]});

      wire st0_ovlp  = (slot_start_q[gs] <= st0_end_12b) & (eff_end >= st0_page_off_i);
      wire st0_pa_ok = (st0_tlb_hit_i & (slot_pa_masked == st0_pa_page_i))
                     | (st0_page_split2_i & (~st0_tlb_hit_i));
      assign st0_hazard_mask_o[gs] = st0_vld_i & surviving_vld[gs] & st0_ovlp & st0_older_mask_i[gs] & st0_pa_ok;

      wire st1_ovlp  = (slot_start_q[gs] <= st1_end_12b) & (eff_end >= st1_page_off_i);
      wire st1_pa_ok = (st1_tlb_hit_i & (slot_pa_masked == st1_pa_page_i))
                     | (st1_page_split2_i & (~st1_tlb_hit_i));
      assign st1_hazard_mask_o[gs] = st1_vld_i & surviving_vld[gs] & st1_ovlp & st1_older_mask_i[gs] & st1_pa_ok;
    end
  endgenerate

  assign st0_raw_hazard_o = |st0_hazard_mask_o;
  assign st1_raw_hazard_o = |st1_hazard_mask_o;

  wire [RAW_ENTRIES-1:0] sel_mask = st0_raw_hazard_o ? st0_hazard_mask_o : st1_hazard_mask_o;
  wire [RAW_ENTRIES-1:0] lpt_pref_lo [0:PREF_STAGES];
  assign lpt_pref_lo[0] = sel_mask;

  generate
    for (gl = 0; gl < PREF_STAGES; gl = gl + 1) begin : g_lpt_pref
      localparam integer STEP = (1 << gl);
      assign lpt_pref_lo[gl+1] = lpt_pref_lo[gl] | (lpt_pref_lo[gl] << STEP);
    end
  endgenerate

  wire [RAW_ENTRIES-1:0] lpt_oh = sel_mask & (~(lpt_pref_lo[PREF_STAGES] << 1));
  wire [PC_W-1:0]        lpt_pc_a2;

  genvar gb, gk;
  generate
    for (gb = 0; gb < PC_W; gb = gb + 1) begin : g_pc_b
      wire [RAW_ENTRIES-1:0] terms;
      for (gk = 0; gk < RAW_ENTRIES; gk = gk + 1) begin : g_pc_k
        assign terms[gk] = lpt_oh[gk] & slot_pc_masked[gk][gb];
      end
      assign lpt_pc_a2[gb] = |terms;
    end
  endgenerate

  wire any_haz_a2 = st0_raw_hazard_o | st1_raw_hazard_o;

  always_ff @(posedge clk or posedge reset_i) begin : u_free_running_lpt
    if (reset_i == 1'b1) begin
      lpt_vld_a3_q <= 1'b0;
      lpt_pc_a3_q  <= {PC_W{1'b0}};
    end else begin
      lpt_vld_a3_q <= any_haz_a2;
      // Constant free-running toggle on idle cycles (zero clock-gating!)
      lpt_pc_a3_q  <= any_haz_a2 ? lpt_pc_a2 : (~lpt_pc_a3_q ^ st0_page_off_i[PC_W-1:0]);
    end
  end

  assign lpt_train_vld_a3_o = lpt_vld_a3_q;
  assign lpt_train_pc_a3_o  = lpt_vld_a3_q ? lpt_pc_a3_q : {PC_W{1'b0}};

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
