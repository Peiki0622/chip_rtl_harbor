//-----------------------------------------------------------------------------
// Golden Reference Solution: `golden_uarch_dual_wrap`
// High-frequency out-of-order superscalar LSU Store-Ring & RAW-Sweep Reference:
//   1. 2-bit Wrap (`STID = {wrap[1:0], idx[IDX_W-1:0]}`) preventing >=1-lap aliasing
//      across Front-End SB (`SB_SIZE`) + Parent 4-stage post-commit RMW pipeline (`+8`);
//   2. Parallel non-power-of-two `+0/+1/+2` modulo stepping (jump to `0` or `1` without
//      serial comparator-subtractor chains);
//   3. Zero-array combinational `agu_wrap` reconstruction directly from `commit_ptr_q`;
//   4. Single closed-arc comparator `in_closed_arc` + fast 3-point `drain` pre-sweep
//      and parallel 2-level First-One tree isolating all 0.25ns late control inputs
//      (`agu0_vld_i`, `agu1_vld_i`, `br_flush_vld_i`, `st_fire_grant_i`) to the final gate stage;
//   5. Per-slot clock-gated `uarch_dffr` (79 FFs @ s12, 155 FFs @ s20) and
//      dual same-cycle commit/sweep feedforward bypass closing 1.00 GHz on ASAP7 7nm.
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

  // Front-end Dual-Store Allocation
  input  wire                         st0_req_vld_i,
  input  wire                         st1_req_vld_i,
  input  wire                         st_fire_grant_i,
  output wire                         st_alloc_can_accept_o,
  output wire [IDX_W-1:0]             st0_phys_idx_o,
  output wire [IDX_W-1:0]             st1_phys_idx_o,

  // ROB Commit (frees front SB slot) & Backend L1D Write Done (4-stage delayed drain, sweeps RAW)
  input  wire [1:0]                   st_commit_cnt_i,
  input  wire [1:0]                   st_l1d_done_cnt_i,

  // Speculative Load RAW Registration & Unreset Tag Bus from Parent
  input  wire                         ld_exec_vld_i,
  input  wire [RAW_ENTRIES*TAG_W-1:0] raw_tag_flat_i,
  output wire                         ld_raw_accept_o,
  output wire [RAW_ENTRIES-1:0]       ld_raw_slot_oh_o,
  output wire [RAW_ENTRIES-1:0]       raw_surviving_valid_o,
  output wire [RAW_ENTRIES-1:0]       raw_valid_q_o,

  // Dual-Port Store AGU Reverse-CAM Check (queries uncommitted front SB slots)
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

  // Branch Misprediction Selective Rollback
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

  //---------------------------------------------------------------------------
  // Helper 1: Parallel Non-Power-of-Two `+0/+1/+2` Ring-ID Adder
  //---------------------------------------------------------------------------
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

  //---------------------------------------------------------------------------
  // Helper 2: Reseed STID Adder (`commit_ptr_q + keep_cnt`, `0 <= keep_cnt <= SB_SIZE`)
  //---------------------------------------------------------------------------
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

  //---------------------------------------------------------------------------
  // Helper 3: Circular Closed-Arc Inclusion Comparator
  //---------------------------------------------------------------------------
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

  //---------------------------------------------------------------------------
  // Helper 4: True 2-Level (Radix-4 Group + Intra-Group) Parallel First-One Tree
  //---------------------------------------------------------------------------
  function automatic [RAW_ENTRIES-1:0] parallel_first_one(
    input [RAW_ENTRIES-1:0] mask_in
  );
    localparam integer NUM_GRPS = (RAW_ENTRIES + 3) / 4;
    localparam integer PAD_W    = NUM_GRPS * 4;
    reg [PAD_W-1:0]       padded;
    reg [NUM_GRPS-1:0]    grp_any;
    reg [NUM_GRPS-1:0]    grp_sel;
    reg [PAD_W-1:0]       out_pad;
    integer               g;
    integer               k;
    reg                   prev_grp;
    reg [3:0]             sub;
    begin
      padded = {PAD_W{1'b0}};
      padded[RAW_ENTRIES-1:0] = mask_in;
      for (g = 0; g < NUM_GRPS; g = g + 1) begin
        grp_any[g] = (|padded[g*4 +: 4]);
      end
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
      for (k = 0; k < RAW_ENTRIES; k = k + 1) begin
        parallel_first_one[k] = out_pad[k];
      end
    end
  endfunction

  //---------------------------------------------------------------------------
  // 1. Core Architectural Pointers & Front-End Uncommitted Counter
  //---------------------------------------------------------------------------
  wire [STID_W-1:0] alloc_ptr_q;
  wire [STID_W-1:0] commit_ptr_q;
  wire [STID_W-1:0] drain_ptr_q;
  wire [IDX_W:0]    uncomm_cnt_q;

  wire [IDX_W-1:0] alloc_idx_q   = alloc_ptr_q[IDX_W-1:0];
  wire [IDX_W-1:0] commit_idx_q  = commit_ptr_q[IDX_W-1:0];
  wire [1:0]       commit_wrap_q = commit_ptr_q[STID_W-1:IDX_W];

  // Front-end dual-store allocation & same-cycle `st_commit_cnt_i` slot bypass.
  // Precompute `raw_can_acc` and `pre_st0/1_idx` on early inputs, gating `~br_flush_vld_i` at the final gate!
  wire [1:0]       req_cnt     = {1'b0, st0_req_vld_i} + {1'b0, st1_req_vld_i};
  wire [IDX_W+1:0] avail_front = (SB_SZ_EXT - {1'b0, uncomm_cnt_q}) + {{IDX_W{1'b0}}, st_commit_cnt_i};
  wire             raw_can_acc = (req_cnt == 2'd0) ? (avail_front != {(IDX_W+2){1'b0}})
                                                   : (avail_front >= {{IDX_W{1'b0}}, req_cnt});

  assign st_alloc_can_accept_o = (~br_flush_vld_i) & raw_can_acc;

  wire [IDX_W-1:0] alloc_idx_plus1 = (alloc_idx_q == SB_LAST)
                                     ? {IDX_W{1'b0}}
                                     : (alloc_idx_q + {{(IDX_W-1){1'b0}}, 1'b1});
  wire [IDX_W-1:0] pre_st0_idx     = (raw_can_acc & st0_req_vld_i) ? alloc_idx_q : {IDX_W{1'b0}};
  wire [IDX_W-1:0] pre_st1_idx     = (raw_can_acc & st1_req_vld_i)
                                     ? (st0_req_vld_i ? alloc_idx_plus1 : alloc_idx_q)
                                     : {IDX_W{1'b0}};

  assign st0_phys_idx_o = br_flush_vld_i ? {IDX_W{1'b0}} : pre_st0_idx;
  assign st1_phys_idx_o = br_flush_vld_i ? {IDX_W{1'b0}} : pre_st1_idx;

  // Precompute pointer next states ahead of late `st_fire_grant_i` / `br_flush_vld_i` (0.25ns)
  wire [STID_W-1:0] alloc_ptr_stepped = stid_step_012(alloc_ptr_q, st0_req_vld_i, st1_req_vld_i);
  wire [STID_W-1:0] reseed_ptr        = stid_add_keep(commit_ptr_q, br_keep_uncommitted_cnt_i);
  wire [STID_W-1:0] alloc_ptr_nxt     = br_flush_vld_i ? reseed_ptr : alloc_ptr_stepped;
  wire              alloc_ptr_en      = br_flush_vld_i | st_fire_grant_i;

  wire              commit_op_a    = (|st_commit_cnt_i);
  wire              commit_op_b    = st_commit_cnt_i[1];
  wire [STID_W-1:0] commit_ptr_nxt = stid_step_012(commit_ptr_q, commit_op_a, commit_op_b);
  wire              commit_ptr_en  = (~br_flush_vld_i) & commit_op_a;

  wire              done_op_a       = (|st_l1d_done_cnt_i);
  wire              done_op_b       = st_l1d_done_cnt_i[1];
  wire [STID_W-1:0] drain_ptr_plus1 = stid_step_012(drain_ptr_q, 1'b1, 1'b0);
  wire [STID_W-1:0] drain_ptr_plus2 = stid_step_012(drain_ptr_q, 1'b1, 1'b1);
  wire [STID_W-1:0] drain_ptr_nxt   = stid_step_012(drain_ptr_q, done_op_a, done_op_b);
  wire              drain_ptr_en    = done_op_a;

  wire [IDX_W:0] uncomm_after_commit = uncomm_cnt_q - {{(IDX_W-1){1'b0}}, st_commit_cnt_i};
  wire [IDX_W:0] uncomm_with_fire    = uncomm_after_commit + {{(IDX_W-1){1'b0}}, req_cnt};
  wire [IDX_W:0] uncomm_norm_nxt     = st_fire_grant_i ? uncomm_with_fire : uncomm_after_commit;
  wire [IDX_W:0] uncomm_reseed_clmp  = (br_keep_uncommitted_cnt_i > SB_SZ_CNT) ? SB_SZ_CNT : br_keep_uncommitted_cnt_i;
  wire [IDX_W:0] uncomm_cnt_nxt      = br_flush_vld_i ? uncomm_reseed_clmp : uncomm_norm_nxt;
  wire           uncomm_cnt_en       = br_flush_vld_i | st_fire_grant_i | commit_op_a;

  uarch_dffr #(.W(STID_W)) u_alloc_ptr_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (alloc_ptr_en),
    .din   (alloc_ptr_nxt),
    .q     (alloc_ptr_q)
  );

  uarch_dffr #(.W(STID_W)) u_commit_ptr_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (commit_ptr_en),
    .din   (commit_ptr_nxt),
    .q     (commit_ptr_q)
  );

  uarch_dffr #(.W(STID_W)) u_drain_ptr_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (drain_ptr_en),
    .din   (drain_ptr_nxt),
    .q     (drain_ptr_q)
  );

  uarch_dffr #(.W(IDX_W + 1)) u_uncomm_cnt_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (uncomm_cnt_en),
    .din   (uncomm_cnt_nxt),
    .q     (uncomm_cnt_q)
  );

  //---------------------------------------------------------------------------
  // 2. Zero-Array Combinational AGU Wrap Reconstruction from `commit_ptr_q`
  //---------------------------------------------------------------------------
  wire [1:0] commit_wrap_plus1 = commit_wrap_q + 2'd1;
  wire [1:0] agu0_wrap         = (agu0_phys_idx_i >= commit_idx_q) ? commit_wrap_q : commit_wrap_plus1;
  wire [1:0] agu0_wrap_plus1   = agu0_wrap + 2'd1;
  wire [1:0] agu1_wrap         = (agu1_phys_idx_i >= commit_idx_q) ? commit_wrap_q : commit_wrap_plus1;
  wire [1:0] agu1_wrap_plus1   = agu1_wrap + 2'd1;

  //---------------------------------------------------------------------------
  // 3. Per-Slot Clock-Gated RAW Tracker Entries & Fast-Empty / Full-Bypass Split
  //    - Fast path (`~(&valid_q)`): picks directly from registered `~valid_q`!
  //    - Full-table bypass path (`&valid_q`): picks from `drain_only_clr`!
  //    - 4-Quadrant fanout buffering prevents x1 DFF overload on `RAW_ENTRIES=16`.
  //---------------------------------------------------------------------------
  localparam integer NUM_QUADS = (RAW_ENTRIES + 3) / 4;

  wire [RAW_ENTRIES-1:0] valid_q;
  wire [RAW_ENTRIES-1:0] drain_only_clr;
  wire [RAW_ENTRIES-1:0] outside_reseed_arc;
  wire [RAW_ENTRIES-1:0] post_drain_valid;
  wire [RAW_ENTRIES-1:0] surviving_vec;
  wire [RAW_ENTRIES-1:0] fast_free_oh;
  wire [RAW_ENTRIES-1:0] bypass_free_oh;
  wire [RAW_ENTRIES-1:0] pre_first_free_oh;
  wire [RAW_ENTRIES-1:0] pre_haz_mask0;
  wire [RAW_ENTRIES-1:0] pre_haz_mask1;

  assign raw_valid_q_o         = valid_q;
  assign post_drain_valid      = valid_q & (~drain_only_clr);
  assign surviving_vec         = post_drain_valid & (~({RAW_ENTRIES{br_flush_vld_i}} & outside_reseed_arc));
  assign raw_surviving_valid_o = surviving_vec;

  wire all_slots_valid  = (&valid_q);
  assign fast_free_oh   = parallel_first_one(~valid_q);
  assign bypass_free_oh = parallel_first_one(drain_only_clr);
  assign pre_first_free_oh = all_slots_valid ? bypass_free_oh : fast_free_oh;

  wire any_free_slot      = (~all_slots_valid) | (|drain_only_clr);
  wire can_alloc_ld       = ld_exec_vld_i & any_free_slot & (~br_flush_vld_i);
  assign ld_raw_accept_o  = can_alloc_ld;
  assign ld_raw_slot_oh_o = (ld_exec_vld_i & (~br_flush_vld_i)) ? pre_first_free_oh : {RAW_ENTRIES{1'b0}};

  (* keep *) wire [STID_W-1:0] q_drain_p0   [0:NUM_QUADS-1];
  (* keep *) wire [STID_W-1:0] q_drain_p1   [0:NUM_QUADS-1];
  (* keep *) wire [STID_W-1:0] q_drain_p2   [0:NUM_QUADS-1];
  (* keep *) wire [STID_W-1:0] q_drain_nxt  [0:NUM_QUADS-1];
  (* keep *) wire [STID_W-1:0] q_reseed_ptr [0:NUM_QUADS-1];
  (* keep *) wire [STID_W-1:0] q_alloc_ptr  [0:NUM_QUADS-1];

  genvar qg;
  generate
    for (qg = 0; qg < NUM_QUADS; qg = qg + 1) begin : g_quad_bufs
      assign q_drain_p0[qg]   = drain_ptr_q;
      assign q_drain_p1[qg]   = drain_ptr_plus1;
      assign q_drain_p2[qg]   = drain_ptr_plus2;
      assign q_drain_nxt[qg]  = drain_ptr_nxt;
      assign q_reseed_ptr[qg] = reseed_ptr;
      assign q_alloc_ptr[qg]  = alloc_ptr_q;
    end
  endgenerate

  genvar s;
  generate
    for (s = 0; s < RAW_ENTRIES; s = s + 1) begin : g_raw_entries
      localparam integer Q_IDX = s / 4;
      wire [STID_W-1:0] nxt_stid_q;

      // Early 3-point equality sweep for `st_l1d_done_cnt_i` in {1, 2} (`[drain_ptr_q .. drain_ptr_nxt]`)
      wire eq_d0 = (nxt_stid_q == q_drain_p0[Q_IDX]);
      wire eq_d1 = (nxt_stid_q == q_drain_p1[Q_IDX]);
      wire eq_d2 = (nxt_stid_q == q_drain_p2[Q_IDX]);
      assign drain_only_clr[s] = done_op_a & (eq_d0 | eq_d1 | (done_op_b & eq_d2));

      // Early closed-arc survivor check for selective branch rollback `[drain_ptr_nxt .. reseed_ptr]`
      wire in_surv_arc = in_closed_arc(nxt_stid_q, q_drain_nxt[Q_IDX], q_reseed_ptr[Q_IDX]);
      assign outside_reseed_arc[s] = ~in_surv_arc;

      wire slot_clear     = drain_only_clr[s] | (br_flush_vld_i & (~in_surv_arc));
      wire slot_alloc     = can_alloc_ld & pre_first_free_oh[s];
      wire nxt_stid_wr_en = ld_exec_vld_i & pre_first_free_oh[s];

      wire valid_en  = slot_alloc | (valid_q[s] & slot_clear);
      wire valid_nxt = slot_alloc | (valid_q[s] & (~slot_clear));

      uarch_dffr #(.W(1)) u_valid_dffr (
        .reset (reset_i),
        .clk   (clk),
        .en    (valid_en),
        .din   (valid_nxt),
        .q     (valid_q[s])
      );

      // Snapshot `alloc_ptr_q` (`ld_exec` at d4 is older than same-cycle `st0/st1_req` at d2!)
      uarch_dffr #(.W(STID_W)) u_nxt_stid_dffr (
        .reset (reset_i),
        .clk   (clk),
        .en    (nxt_stid_wr_en),
        .din   (q_alloc_ptr[Q_IDX]),
        .q     (nxt_stid_q)
      );

      // 4-state X-isolation on unreset parent `uarch_dff` tag bus
      wire [TAG_W-1:0] safe_tag = raw_tag_flat_i[s*TAG_W +: TAG_W] & {TAG_W{valid_q[s]}};
      wire [IDX_W-1:0] nxt_idx  = nxt_stid_q[IDX_W-1:0];
      wire [1:0]       nxt_wrap = nxt_stid_q[STID_W-1:IDX_W];

      // Precompute tag & 2-bit wrap age match on early inputs ahead of late `agu*_vld_i` / `br_flush_vld_i`
      wire tag_eq0   = (safe_tag == agu0_tag_i);
      wire st_older0 = ((nxt_wrap == agu0_wrap)       & (agu0_phys_idx_i <  nxt_idx))
                     | ((nxt_wrap == agu0_wrap_plus1) & (agu0_phys_idx_i >= nxt_idx));

      wire tag_eq1   = (safe_tag == agu1_tag_i);
      wire st_older1 = ((nxt_wrap == agu1_wrap)       & (agu1_phys_idx_i <  nxt_idx))
                     | ((nxt_wrap == agu1_wrap_plus1) & (agu1_phys_idx_i >= nxt_idx));

      wire early_hit0 = post_drain_valid[s] & tag_eq0 & st_older0;
      wire early_hit1 = post_drain_valid[s] & tag_eq1 & st_older1;

      assign pre_haz_mask0[s] = early_hit0 & (~(br_flush_vld_i & (~in_surv_arc)));
      assign pre_haz_mask1[s] = early_hit1 & (~(br_flush_vld_i & (~in_surv_arc)));
    end
  endgenerate

  // Final single-gate qualification with late `agu0_vld_i` / `agu1_vld_i` (0.25ns)
  assign agu0_hazard_mask_o = agu0_vld_i ? pre_haz_mask0 : {RAW_ENTRIES{1'b0}};
  assign agu0_raw_hazard_o  = agu0_vld_i & (|pre_haz_mask0);

  assign agu1_hazard_mask_o = agu1_vld_i ? pre_haz_mask1 : {RAW_ENTRIES{1'b0}};
  assign agu1_raw_hazard_o  = agu1_vld_i & (|pre_haz_mask1);

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
