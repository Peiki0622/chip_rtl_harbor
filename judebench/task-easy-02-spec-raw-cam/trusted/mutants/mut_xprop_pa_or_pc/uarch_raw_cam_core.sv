//-----------------------------------------------------------------------------
// 4-State X-Propagation Gate Mutant: `mut_xprop_pa_or_pc`
// Fails to mask Parent's unreset `uarch_dff` (`raw_pa_flat_i` & `raw_pc_flat_i`)
// and Core's unreset `lpt_pc_a3_q` with `valid_q` / `lpt_vld_a3_q`, leaking `'bx`
// across empty slots in 4-state `-DVAL_SENSITIZE` simulation (`L2` gate kill)!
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
  assign ld1_accept_o  = ld1_req_vld_i & (ld0_req_vld_i ? two_or_more_free : any_free);
  assign ld1_slot_oh_o = ld1_accept_o ? last_free_oh : {RAW_ENTRIES{1'b0}};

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

  wire [PA_W-1:0] slot_pa_unmasked [0:RAW_ENTRIES-1];
  wire [PC_W-1:0] slot_pc_unmasked [0:RAW_ENTRIES-1];

  genvar gs;
  generate
    for (gs = 0; gs < RAW_ENTRIES; gs = gs + 1) begin : g_cam_slots
      wire wr0      = ld_fire_grant_i & ld0_slot_oh_o[gs];
      wire wr1      = ld_fire_grant_i & ld1_slot_oh_o[gs];
      wire alloc_en = wr0 | wr1;

      wire vld_next   = alloc_en | (valid_q[gs] & (~clear_mask_i[gs]));
      wire vld_upd_en = alloc_en | (valid_q[gs] & clear_mask_i[gs]);

      uarch_dffr #(.W(1)) u_valid_dffr (
        .reset (reset_i), .clk (clk), .en (vld_upd_en), .din (vld_next), .q (valid_q[gs])
      );

      wire [18:0] entry_raw_q;
      uarch_dff #(.W(19)) u_interval_dff (
        .clk (clk), .en (alloc_en), .din (ld0_slot_oh_o[gs] ? ld0_pkt : ld1_pkt), .q (entry_raw_q)
      );

      // X-PROP DEFECT: forgot to mask unreset `entry_raw_q`, `raw_pa_flat_i`, and `raw_pc_flat_i` with `valid_q`!
      assign slot_pa_unmasked[gs] = raw_pa_flat_i[gs*PA_W +: PA_W];
      assign slot_pc_unmasked[gs] = raw_pc_flat_i[gs*PC_W +: PC_W];

      wire [5:0] slot_line  = entry_raw_q[5:0];
      wire [5:0] slot_start = entry_raw_q[11:6];
      wire [5:0] slot_end   = entry_raw_q[17:12];
      wire       slot_cross = entry_raw_q[18];

      wire st0_le = (slot_start <= st0_end);
      wire st0_ge = (slot_end   >= st0_start);
      wire st0_c0 = (slot_line == st0_line)      & (st0_cross  | st0_le) & (slot_cross | st0_ge);
      wire st0_c1 = st0_cross                    & (slot_line == st0_line_p1) & st0_le;
      wire st0_c2 = slot_cross & st0_line_nz     & (slot_line == st0_line_m1) & st0_ge;
      wire st0_pa_ok = (st0_tlb_hit_i & (slot_pa_unmasked[gs] == st0_pa_page_i)) | (st0_page_split2_i & (~st0_tlb_hit_i));
      assign st0_hazard_mask_o[gs] = st0_pa_ok ? (st0_vld_i & surviving_vld[gs] & st0_older_mask_i[gs] & (st0_c0 | st0_c1 | st0_c2)) : 1'b0;

      wire st1_le = (slot_start <= st1_end);
      wire st1_ge = (slot_end   >= st1_start);
      wire st1_c0 = (slot_line == st1_line)      & (st1_cross  | st1_le) & (slot_cross | st1_ge);
      wire st1_c1 = st1_cross                    & (slot_line == st1_line_p1) & st1_le;
      wire st1_c2 = slot_cross & st1_line_nz     & (slot_line == st1_line_m1) & st1_ge;
      wire st1_pa_ok = (st1_tlb_hit_i & (slot_pa_unmasked[gs] == st1_pa_page_i)) | (st1_page_split2_i & (~st1_tlb_hit_i));
      assign st1_hazard_mask_o[gs] = st1_pa_ok ? (st1_vld_i & surviving_vld[gs] & st1_older_mask_i[gs] & (st1_c0 | st1_c1 | st1_c2)) : 1'b0;
    end
  endgenerate

  assign st0_raw_hazard_o = |st0_hazard_mask_o;
  assign st1_raw_hazard_o = |st1_hazard_mask_o;

  // X-PROP DEFECT #2: ternary mux conditioned on unmasked `slot_pa_unmasked[k] == st0_pa_page_i`
  // plus unmasked unreset `lpt_pc_a3_q` driven directly onto `lpt_train_pc_a3_o`!
  wire [PC_W-1:0] st0_pc_chain [0:RAW_ENTRIES];
  wire [PC_W-1:0] st1_pc_chain [0:RAW_ENTRIES];
  assign st0_pc_chain[RAW_ENTRIES] = {PC_W{1'b0}};
  assign st1_pc_chain[RAW_ENTRIES] = {PC_W{1'b0}};

  genvar gk;
  generate
    for (gk = 0; gk < RAW_ENTRIES; gk = gk + 1) begin : g_xleaky_pc
      assign st0_pc_chain[gk] = ((slot_pa_unmasked[gk] == st0_pa_page_i) || st0_page_split2_i)
                              ? (st0_hazard_mask_o[gk] ? slot_pc_unmasked[gk] : st0_pc_chain[gk+1])
                              : st0_pc_chain[gk+1];
      assign st1_pc_chain[gk] = ((slot_pa_unmasked[gk] == st1_pa_page_i) || st1_page_split2_i)
                              ? (st1_hazard_mask_o[gk] ? slot_pc_unmasked[gk] : st1_pc_chain[gk+1])
                              : st1_pc_chain[gk+1];
    end
  endgenerate

  wire            any_haz_a2 = st0_raw_hazard_o | st1_raw_hazard_o;
  wire [PC_W-1:0] lpt_pc_a2  = st0_raw_hazard_o ? st0_pc_chain[0] : st1_pc_chain[0];

  wire            lpt_vld_a3_q;
  wire [PC_W-1:0] lpt_pc_a3_q;

  uarch_dffr #(.W(1)) u_lpt_vld_a3_dffr (
    .reset (reset_i), .clk (clk), .en (any_haz_a2 | lpt_vld_a3_q), .din (any_haz_a2), .q (lpt_vld_a3_q)
  );
  uarch_dff #(.W(PC_W)) u_lpt_pc_a3_dff (
    .clk (clk), .en (any_haz_a2), .din (lpt_pc_a2), .q (lpt_pc_a3_q)
  );

  assign lpt_train_vld_a3_o = lpt_vld_a3_q;
  assign lpt_train_pc_a3_o  = lpt_pc_a3_q; // Unmasked unreset `uarch_dff`!

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
