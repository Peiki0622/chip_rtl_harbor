//-----------------------------------------------------------------------------
// PPA Clock-Gating & Power Anti-Pattern Mutant: `mut_coarse_clkgate`
// Functionally & cycle-performance 100% identical to Golden, EXCEPT:
//   - Drops per-slot fine-grained `uarch_dffr` clock-gating primitives;
//   - Uses monolithic always-enabled (`en = 1'b1`) `always_ff` blocks refreshing
//     every RAW slot's `nxt_stid_q` and redundant un-gated shadow mirror registers
//     every single clock cycle regardless of activity.
//-----------------------------------------------------------------------------

`include "uarch_header.sv"

module uarch_stid_wrap_core #(
  parameter integer SB_SIZE     = 12,
  parameter integer RAW_ENTRIES = 8,
  parameter integer TAG_W       = 16,
  parameter integer IDX_W       = (SB_SIZE <= 2) ? 1 : $clog2(SB_SIZE)
) (
  input  wire                         clk,
  input  wire                         reset_i,
  input  wire                         st0_req_vld_i,
  input  wire                         st1_req_vld_i,
  input  wire                         st_fire_grant_i,
  output wire                         st_alloc_can_accept_o,
  output wire [IDX_W-1:0]             st0_phys_idx_o,
  output wire [IDX_W-1:0]             st1_phys_idx_o,
  input  wire [1:0]                   st_commit_cnt_i,
  input  wire [1:0]                   st_l1d_done_cnt_i,
  input  wire                         ld_exec_vld_i,
  input  wire [RAW_ENTRIES*TAG_W-1:0] raw_tag_flat_i,
  output wire                         ld_raw_accept_o,
  output wire [RAW_ENTRIES-1:0]       ld_raw_slot_oh_o,
  output wire [RAW_ENTRIES-1:0]       raw_surviving_valid_o,
  output wire [RAW_ENTRIES-1:0]       raw_valid_q_o,
  input  wire                         agu0_vld_i,
  input  wire [IDX_W-1:0]             agu0_phys_idx_i,
  input  wire [TAG_W-1:0]             agu0_tag_i,
  output wire                         agu0_raw_hazard_o,
  output wire [RAW_ENTRIES-1:0]       agu0_hazard_mask_o,
  input  wire                         agu1_vld_i,
  input  wire [IDX_W-1:0]             agu1_phys_idx_i,
  input  wire [TAG_W-1:0]             agu1_tag_i,
  output wire                         agu1_raw_hazard_o,
  output wire [RAW_ENTRIES-1:0]       agu1_hazard_mask_o,
  input  wire                         br_flush_vld_i,
  input  wire [IDX_W:0]               br_keep_uncommitted_cnt_i
);

  localparam integer STID_W        = IDX_W + 2;
  localparam integer SB_M1_INT     = SB_SIZE - 1;
  localparam integer SB_M2_INT     = SB_SIZE - 2;
  localparam [IDX_W-1:0] SB_LAST   = SB_M1_INT[IDX_W-1:0];
  localparam [IDX_W-1:0] SB_PENULT = SB_M2_INT[IDX_W-1:0];
  localparam [IDX_W:0]   SB_SZ_CNT = SB_SIZE[IDX_W:0];
  localparam [IDX_W+1:0] SB_SZ_EXT = SB_SIZE[IDX_W+1:0];

  function automatic [STID_W-1:0] stid_step_012(
    input [STID_W-1:0] stid_in,
    input              op_a,
    input              op_b
  );
    reg [IDX_W-1:0] idx_in;
    reg [1:0]       wrap_in;
    reg [IDX_W-1:0] idx_sum;
    reg             wrap_to_one;
    reg             wrap_any;
    reg [IDX_W-1:0] idx_out;
    reg [1:0]       wrap_out;
    begin
      idx_in        = stid_in[IDX_W-1:0];
      wrap_in       = stid_in[STID_W-1:IDX_W];
      idx_sum       = idx_in + {{(IDX_W-1){1'b0}}, op_a} + {{(IDX_W-1){1'b0}}, op_b};
      wrap_to_one   = (idx_in == SB_LAST) & (op_a & op_b);
      wrap_any      = ((idx_in == SB_LAST) & (op_a | op_b)) | ((idx_in == SB_PENULT) & (op_a & op_b));
      idx_out       = wrap_any ? {{(IDX_W-1){1'b0}}, wrap_to_one} : idx_sum;
      wrap_out      = wrap_in + {1'b0, wrap_any};
      stid_step_012 = {wrap_out, idx_out};
    end
  endfunction

  function automatic [STID_W-1:0] stid_add_keep(
    input [STID_W-1:0] base_stid,
    input [IDX_W:0]    keep_cnt
  );
    reg [IDX_W-1:0] base_idx;
    reg [1:0]       base_wrap;
    reg [IDX_W+1:0] sum_full;
    reg             cross_lap;
    reg [IDX_W-1:0] wrapped_idx;
    begin
      base_idx      = base_stid[IDX_W-1:0];
      base_wrap     = base_stid[STID_W-1:IDX_W];
      sum_full      = {2'b00, base_idx} + {1'b0, keep_cnt};
      cross_lap     = (sum_full >= SB_SZ_EXT);
      wrapped_idx   = sum_full[IDX_W-1:0] - SB_SZ_EXT[IDX_W-1:0];
      stid_add_keep = {
        base_wrap + {1'b0, cross_lap},
        cross_lap ? wrapped_idx : sum_full[IDX_W-1:0]
      };
    end
  endfunction

  function automatic in_closed_arc(
    input [STID_W-1:0] x,
    input [STID_W-1:0] lo,
    input [STID_W-1:0] hi
  );
    reg lo_le_x;
    reg x_le_hi;
    reg hi_lt_lo;
    begin
      lo_le_x       = (lo <= x);
      x_le_hi       = (x <= hi);
      hi_lt_lo      = (hi < lo);
      in_closed_arc = hi_lt_lo ? (lo_le_x | x_le_hi) : (lo_le_x & x_le_hi);
    end
  endfunction

  function automatic [RAW_ENTRIES-1:0] parallel_first_one(
    input [RAW_ENTRIES-1:0] mask_in
  );
    localparam integer NUM_GRPS = (RAW_ENTRIES + 3) / 4;
    localparam integer PAD_W    = NUM_GRPS * 4;
    reg [PAD_W-1:0]    padded;
    reg [NUM_GRPS-1:0] grp_any;
    reg [NUM_GRPS-1:0] grp_sel;
    reg [PAD_W-1:0]    out_pad;
    integer            g;
    integer            k;
    reg                prev_grp;
    reg [3:0]          sub;
    begin
      padded = {PAD_W{1'b0}};
      padded[RAW_ENTRIES-1:0] = mask_in;
      for (g = 0; g < NUM_GRPS; g = g + 1) grp_any[g] = (|padded[g*4 +: 4]);
      prev_grp = 1'b0;
      for (g = 0; g < NUM_GRPS; g = g + 1) begin
        grp_sel[g] = grp_any[g] & (~prev_grp);
        prev_grp   = prev_grp | grp_any[g];
      end
      for (g = 0; g < NUM_GRPS; g = g + 1) begin
        sub = padded[g*4 +: 4];
        out_pad[g*4 + 0] = grp_sel[g] & sub[0];
        out_pad[g*4 + 1] = grp_sel[g] & (~sub[0]) & sub[1];
        out_pad[g*4 + 2] = grp_sel[g] & (~sub[0]) & (~sub[1]) & sub[2];
        out_pad[g*4 + 3] = grp_sel[g] & (~sub[0]) & (~sub[1]) & (~sub[2]) & sub[3];
      end
      for (k = 0; k < RAW_ENTRIES; k = k + 1) parallel_first_one[k] = out_pad[k];
    end
  endfunction

  // Monolithic ungated registers (zero `uarch_dffr` instances + continuous toggling)
  reg [STID_W-1:0]               alloc_ptr_q;
  reg [STID_W-1:0]               commit_ptr_q;
  reg [STID_W-1:0]               drain_ptr_q;
  reg [IDX_W:0]                  uncomm_cnt_q;
  reg [RAW_ENTRIES-1:0]          valid_q;
  reg [RAW_ENTRIES*STID_W-1:0]   nxt_stid_flat_q;
  reg [RAW_ENTRIES*TAG_W-1:0]    ungated_tag_shadow_q;
  reg                            free_toggle_q;

  wire [IDX_W-1:0] alloc_idx_q   = alloc_ptr_q[IDX_W-1:0];
  wire [IDX_W-1:0] commit_idx_q  = commit_ptr_q[IDX_W-1:0];
  wire [1:0]       commit_wrap_q = commit_ptr_q[STID_W-1:IDX_W];

  wire [1:0]       req_cnt     = {1'b0, st0_req_vld_i} + {1'b0, st1_req_vld_i};
  wire [IDX_W+1:0] avail_front = (SB_SZ_EXT - {1'b0, uncomm_cnt_q}) + {{IDX_W{1'b0}}, st_commit_cnt_i};
  wire             raw_can_acc = (req_cnt == 2'd0) ? (avail_front != {(IDX_W+2){1'b0}})
                                                   : (avail_front >= {{IDX_W{1'b0}}, req_cnt});

  assign st_alloc_can_accept_o = (~br_flush_vld_i) & raw_can_acc;

  wire [IDX_W-1:0] alloc_idx_plus1 = (alloc_idx_q == SB_LAST) ? {IDX_W{1'b0}} : (alloc_idx_q + {{(IDX_W-1){1'b0}}, 1'b1});
  assign st0_phys_idx_o = (st_alloc_can_accept_o & st0_req_vld_i) ? alloc_idx_q : {IDX_W{1'b0}};
  assign st1_phys_idx_o = (st_alloc_can_accept_o & st1_req_vld_i)
                          ? (st0_req_vld_i ? alloc_idx_plus1 : alloc_idx_q)
                          : {IDX_W{1'b0}};

  wire [STID_W-1:0] alloc_ptr_stepped = stid_step_012(alloc_ptr_q, st0_req_vld_i, st1_req_vld_i);
  wire [STID_W-1:0] reseed_ptr        = stid_add_keep(commit_ptr_q, br_keep_uncommitted_cnt_i);
  wire [STID_W-1:0] alloc_ptr_nxt     = br_flush_vld_i ? reseed_ptr : (st_fire_grant_i ? alloc_ptr_stepped : alloc_ptr_q);

  wire              commit_op_a    = (|st_commit_cnt_i);
  wire              commit_op_b    = st_commit_cnt_i[1];
  wire [STID_W-1:0] commit_ptr_nxt = ((~br_flush_vld_i) & commit_op_a)
                                     ? stid_step_012(commit_ptr_q, commit_op_a, commit_op_b)
                                     : commit_ptr_q;

  wire              done_op_a       = (|st_l1d_done_cnt_i);
  wire              done_op_b       = st_l1d_done_cnt_i[1];
  wire [STID_W-1:0] drain_ptr_plus1 = stid_step_012(drain_ptr_q, 1'b1, 1'b0);
  wire [STID_W-1:0] drain_ptr_plus2 = stid_step_012(drain_ptr_q, 1'b1, 1'b1);
  wire [STID_W-1:0] drain_ptr_nxt   = done_op_a ? stid_step_012(drain_ptr_q, done_op_a, done_op_b) : drain_ptr_q;

  wire [IDX_W:0] uncomm_after_commit = uncomm_cnt_q - {{(IDX_W-1){1'b0}}, st_commit_cnt_i};
  wire [IDX_W:0] uncomm_with_fire    = uncomm_after_commit + {{(IDX_W-1){1'b0}}, req_cnt};
  wire [IDX_W:0] uncomm_reseed_clmp  = (br_keep_uncommitted_cnt_i > SB_SZ_CNT) ? SB_SZ_CNT : br_keep_uncommitted_cnt_i;
  wire [IDX_W:0] uncomm_cnt_nxt      = br_flush_vld_i ? uncomm_reseed_clmp
                                                      : (st_fire_grant_i ? uncomm_with_fire : uncomm_after_commit);

  wire [1:0] commit_wrap_plus1 = commit_wrap_q + 2'd1;
  wire [1:0] agu0_wrap         = (agu0_phys_idx_i >= commit_idx_q) ? commit_wrap_q : commit_wrap_plus1;
  wire [1:0] agu0_wrap_plus1   = agu0_wrap + 2'd1;
  wire [1:0] agu1_wrap         = (agu1_phys_idx_i >= commit_idx_q) ? commit_wrap_q : commit_wrap_plus1;
  wire [1:0] agu1_wrap_plus1   = agu1_wrap + 2'd1;

  wire [RAW_ENTRIES-1:0]        drain_only_clr;
  wire [RAW_ENTRIES-1:0]        outside_reseed_arc;
  wire [RAW_ENTRIES-1:0]        post_drain_valid;
  wire [RAW_ENTRIES-1:0]        surviving_vec;
  wire [RAW_ENTRIES-1:0]        pre_first_free_oh;
  wire [RAW_ENTRIES-1:0]        valid_nxt_vec;
  wire [RAW_ENTRIES*STID_W-1:0] nxt_stid_flat_nxt;
  wire [RAW_ENTRIES*TAG_W-1:0]  shadow_tag_nxt;
  wire [RAW_ENTRIES-1:0]        pre_haz_mask0;
  wire [RAW_ENTRIES-1:0]        pre_haz_mask1;

  assign raw_valid_q_o         = valid_q;
  assign post_drain_valid      = valid_q & (~drain_only_clr);
  assign surviving_vec         = post_drain_valid & (~({RAW_ENTRIES{br_flush_vld_i}} & outside_reseed_arc));
  assign raw_surviving_valid_o = surviving_vec;

  wire all_slots_valid     = (&valid_q);
  assign pre_first_free_oh = all_slots_valid ? parallel_first_one(drain_only_clr) : parallel_first_one(~valid_q);
  wire can_alloc_ld        = ld_exec_vld_i & ((~all_slots_valid) | (|drain_only_clr)) & (~br_flush_vld_i);
  assign ld_raw_accept_o   = can_alloc_ld;
  assign ld_raw_slot_oh_o  = (ld_exec_vld_i & (~br_flush_vld_i)) ? pre_first_free_oh : {RAW_ENTRIES{1'b0}};

  genvar s;
  generate
    for (s = 0; s < RAW_ENTRIES; s = s + 1) begin : g_raw_entries
      wire [STID_W-1:0] nxt_stid_q = nxt_stid_flat_q[s*STID_W +: STID_W];
      wire eq_d0 = (nxt_stid_q == drain_ptr_q);
      wire eq_d1 = (nxt_stid_q == drain_ptr_plus1);
      wire eq_d2 = (nxt_stid_q == drain_ptr_plus2);
      assign drain_only_clr[s] = done_op_a & (eq_d0 | eq_d1 | (done_op_b & eq_d2));

      wire in_surv_arc = in_closed_arc(nxt_stid_q, drain_ptr_nxt, reseed_ptr);
      assign outside_reseed_arc[s] = ~in_surv_arc;

      wire slot_clear = drain_only_clr[s] | (br_flush_vld_i & (~in_surv_arc));
      wire slot_alloc = can_alloc_ld & pre_first_free_oh[s];

      assign valid_nxt_vec[s]                   = slot_alloc | (valid_q[s] & (~slot_clear));
      assign nxt_stid_flat_nxt[s*STID_W +: STID_W] = slot_alloc ? alloc_ptr_q : nxt_stid_q;

      // Coarse ungated shadow register toggling every clock on empty slots (`~valid_q[s]`)
      wire [TAG_W-1:0] safe_tag = raw_tag_flat_i[s*TAG_W +: TAG_W] & {TAG_W{valid_q[s]}};
      assign shadow_tag_nxt[s*TAG_W +: TAG_W] = valid_q[s] ? safe_tag : (~ungated_tag_shadow_q[s*TAG_W +: TAG_W] ^ {TAG_W{free_toggle_q}});

      wire [TAG_W-1:0] eff_tag = valid_q[s] ? safe_tag : (ungated_tag_shadow_q[s*TAG_W +: TAG_W] & {TAG_W{valid_q[s]}});
      wire [IDX_W-1:0] nxt_idx  = nxt_stid_q[IDX_W-1:0];
      wire [1:0]       nxt_wrap = nxt_stid_q[STID_W-1:IDX_W];

      wire st_older0 = ((nxt_wrap == agu0_wrap)       & (agu0_phys_idx_i <  nxt_idx))
                     | ((nxt_wrap == agu0_wrap_plus1) & (agu0_phys_idx_i >= nxt_idx));
      wire st_older1 = ((nxt_wrap == agu1_wrap)       & (agu1_phys_idx_i <  nxt_idx))
                     | ((nxt_wrap == agu1_wrap_plus1) & (agu1_phys_idx_i >= nxt_idx));

      assign pre_haz_mask0[s] = surviving_vec[s] & (eff_tag == agu0_tag_i) & st_older0;
      assign pre_haz_mask1[s] = surviving_vec[s] & (eff_tag == agu1_tag_i) & st_older1;
    end
  endgenerate

  // Single coarse ungated sequential block (0 `uarch_dffr` cells, continuous switching)
  always_ff @(posedge clk or posedge reset_i) begin
    if (reset_i) begin
      alloc_ptr_q          <= {STID_W{1'b0}};
      commit_ptr_q         <= {STID_W{1'b0}};
      drain_ptr_q          <= {STID_W{1'b0}};
      uncomm_cnt_q         <= {(IDX_W+1){1'b0}};
      valid_q              <= {RAW_ENTRIES{1'b0}};
      nxt_stid_flat_q      <= {(RAW_ENTRIES*STID_W){1'b0}};
      ungated_tag_shadow_q <= {(RAW_ENTRIES*TAG_W){1'b0}};
      free_toggle_q        <= 1'b0;
    end else begin
      alloc_ptr_q          <= alloc_ptr_nxt;
      commit_ptr_q         <= commit_ptr_nxt;
      drain_ptr_q          <= drain_ptr_nxt;
      uncomm_cnt_q         <= uncomm_cnt_nxt;
      valid_q              <= valid_nxt_vec;
      nxt_stid_flat_q      <= nxt_stid_flat_nxt;
      ungated_tag_shadow_q <= shadow_tag_nxt;
      free_toggle_q        <= ~free_toggle_q;
    end
  end

  assign agu0_hazard_mask_o = agu0_vld_i ? pre_haz_mask0 : {RAW_ENTRIES{1'b0}};
  assign agu0_raw_hazard_o  = agu0_vld_i & (|pre_haz_mask0);
  assign agu1_hazard_mask_o = agu1_vld_i ? pre_haz_mask1 : {RAW_ENTRIES{1'b0}};
  assign agu1_raw_hazard_o  = agu1_vld_i & (|pre_haz_mask1);

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
