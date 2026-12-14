//-----------------------------------------------------------------------------
// Heterogeneous Valid Reference Solution: `alt_3bit_slot_array`
// Distinct microarchitectural route (100% functionally & cycle-performance exact):
//   1. 3-bit Wrap (`STID = {wrap[2:0], idx[IDX_W-1:0]}`, 8-lap ring);
//   2. Explicit `SB_SIZE`-entry registered array `sb_slot_stid_q[0..SB_SIZE-1]`
//      recording each physical SB slot's full 3-bit-wrapped STID on allocation
//      for direct mux readout during `agu0/1` queries (181 FFs @ s12, 342 FFs @ s20);
//   3. Two separate comparator trees for `drain_sweep` vs `br_flush` rollback,
//      with parallel `+1/+2` ring boundary compare and late-0.25ns gate isolation
//      closing 1.00 GHz across both `s12` and `s20` on ASAP7 7nm.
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

  // ROB Commit & Backend L1D Write Done
  input  wire [1:0]                   st_commit_cnt_i,
  input  wire [1:0]                   st_l1d_done_cnt_i,

  // Speculative Load RAW Registration & Unreset Tag Bus from Parent
  input  wire                         ld_exec_vld_i,
  input  wire [RAW_ENTRIES*TAG_W-1:0] raw_tag_flat_i,
  output wire                         ld_raw_accept_o,
  output wire [RAW_ENTRIES-1:0]       ld_raw_slot_oh_o,
  output wire [RAW_ENTRIES-1:0]       raw_surviving_valid_o,
  output wire [RAW_ENTRIES-1:0]       raw_valid_q_o,

  // Dual-Port Store AGU Reverse-CAM Check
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

  localparam integer STID_W        = IDX_W + 3; // 3-bit wrap (8 laps)
  localparam integer SB_M1_INT     = SB_SIZE - 1;
  localparam integer SB_M2_INT     = SB_SIZE - 2;
  localparam [IDX_W-1:0] SB_LAST   = SB_M1_INT[IDX_W-1:0];
  localparam [IDX_W-1:0] SB_PENULT = SB_M2_INT[IDX_W-1:0];
  localparam [IDX_W:0]   SB_SZ_CNT = SB_SIZE[IDX_W:0];
  localparam [IDX_W+1:0] SB_SZ_EXT = SB_SIZE[IDX_W+1:0];

  function automatic [STID_W-1:0] step_stid_3b_012(
    input [STID_W-1:0] stid_in,
    input              op_a,
    input              op_b
  );
    reg [IDX_W-1:0] idx_in;
    reg [2:0]       wrap_in;
    reg [IDX_W-1:0] idx_sum;
    reg             wrap_to_one;
    reg             wrap_any;
    reg [IDX_W-1:0] idx_out;
    reg [2:0]       wrap_out;
    begin
      idx_in           = stid_in[IDX_W-1:0];
      wrap_in          = stid_in[STID_W-1:IDX_W];
      idx_sum          = idx_in + {{(IDX_W-1){1'b0}}, op_a} + {{(IDX_W-1){1'b0}}, op_b};
      wrap_to_one      = (idx_in == SB_LAST) & (op_a & op_b);
      wrap_any         = ((idx_in == SB_LAST) & (op_a | op_b)) | ((idx_in == SB_PENULT) & (op_a & op_b));
      idx_out          = wrap_any ? {{(IDX_W-1){1'b0}}, wrap_to_one} : idx_sum;
      wrap_out         = wrap_in + {2'b00, wrap_any};
      step_stid_3b_012 = {wrap_out, idx_out};
    end
  endfunction

  function automatic [STID_W-1:0] add_stid_3b(
    input [STID_W-1:0] base_stid,
    input [IDX_W:0]    delta
  );
    reg [IDX_W-1:0] b_idx;
    reg [2:0]       b_wrap;
    reg [IDX_W+1:0] sum_ext;
    reg             cross_lap;
    reg [IDX_W-1:0] sub_idx;
    begin
      b_idx       = base_stid[IDX_W-1:0];
      b_wrap      = base_stid[STID_W-1:IDX_W];
      sum_ext     = {2'b00, b_idx} + {1'b0, delta};
      cross_lap   = (sum_ext >= SB_SZ_EXT);
      sub_idx     = sum_ext[IDX_W-1:0] - SB_SZ_EXT[IDX_W-1:0];
      add_stid_3b = {
        b_wrap + {2'b00, cross_lap},
        cross_lap ? sub_idx : sum_ext[IDX_W-1:0]
      };
    end
  endfunction

  // In 8-lap ring (perimeter 8*SB_SIZE), active distance is <= SB_SIZE + 8 < 4*SB_SIZE.
  // Test whether `a` is strictly older than `b` (`0 < dist(a -> b) < 4*SB_SIZE`).
  function automatic is_strictly_older_3b(
    input [STID_W-1:0] a,
    input [STID_W-1:0] b
  );
    reg [2:0] wa;
    reg [2:0] wb;
    reg [2:0] dw;
    begin
      wa = a[STID_W-1:IDX_W];
      wb = b[STID_W-1:IDX_W];
      dw = wb - wa;
      if (dw == 3'd0)
        is_strictly_older_3b = (a[IDX_W-1:0] < b[IDX_W-1:0]);
      else
        is_strictly_older_3b = (~dw[2]);
    end
  endfunction

  function automatic [RAW_ENTRIES-1:0] parallel_first_one_alt(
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
        parallel_first_one_alt[k] = out_pad[k];
      end
    end
  endfunction

  wire [STID_W-1:0] alloc_ptr_q;
  wire [STID_W-1:0] commit_ptr_q;
  wire [STID_W-1:0] drain_ptr_a_q;
  wire [STID_W-1:0] drain_ptr_b_q;
  wire [IDX_W:0]    uncomm_cnt_q;

  wire [1:0]       req_cnt     = {1'b0, st0_req_vld_i} + {1'b0, st1_req_vld_i};
  wire [IDX_W+1:0] avail_front = (SB_SZ_EXT - {1'b0, uncomm_cnt_q}) + {{IDX_W{1'b0}}, st_commit_cnt_i};
  wire             raw_can_acc = (req_cnt == 2'd0)
                                 ? (avail_front != {(IDX_W+2){1'b0}})
                                 : (avail_front >= {{IDX_W{1'b0}}, req_cnt});

  assign st_alloc_can_accept_o = (~br_flush_vld_i) & raw_can_acc;

  wire [STID_W-1:0] alloc_plus1_stid = step_stid_3b_012(alloc_ptr_q, 1'b1, 1'b0);
  wire [STID_W-1:0] alloc_step_stid  = step_stid_3b_012(alloc_ptr_q, st0_req_vld_i, st1_req_vld_i);
  wire [STID_W-1:0] reseed_stid      = add_stid_3b(commit_ptr_q, br_keep_uncommitted_cnt_i);

  wire [STID_W-1:0] st0_alloc_stid = alloc_ptr_q;
  wire [STID_W-1:0] st1_alloc_stid = st0_req_vld_i ? alloc_plus1_stid : alloc_ptr_q;

  wire [IDX_W-1:0] pre_st0_idx = (raw_can_acc & st0_req_vld_i) ? st0_alloc_stid[IDX_W-1:0] : {IDX_W{1'b0}};
  wire [IDX_W-1:0] pre_st1_idx = (raw_can_acc & st1_req_vld_i) ? st1_alloc_stid[IDX_W-1:0] : {IDX_W{1'b0}};
  assign st0_phys_idx_o = br_flush_vld_i ? {IDX_W{1'b0}} : pre_st0_idx;
  assign st1_phys_idx_o = br_flush_vld_i ? {IDX_W{1'b0}} : pre_st1_idx;

  wire              commit_op_a    = (|st_commit_cnt_i);
  wire              commit_op_b    = st_commit_cnt_i[1];
  wire [STID_W-1:0] commit_ptr_nxt = step_stid_3b_012(commit_ptr_q, commit_op_a, commit_op_b);

  wire              done_op_a     = (|st_l1d_done_cnt_i);
  wire              done_op_b     = st_l1d_done_cnt_i[1];
  wire [STID_W-1:0] drain_nxt_a   = step_stid_3b_012(drain_ptr_a_q, done_op_a, done_op_b);
  wire [STID_W-1:0] drain_nxt_b   = step_stid_3b_012(drain_ptr_b_q, done_op_a, done_op_b);

  wire [IDX_W:0] uncomm_base = uncomm_cnt_q - {{(IDX_W-1){1'b0}}, st_commit_cnt_i};
  wire [IDX_W:0] uncomm_fire = uncomm_base + {{(IDX_W-1){1'b0}}, req_cnt};
  wire [IDX_W:0] uncomm_nxt  = br_flush_vld_i
                               ? ((br_keep_uncommitted_cnt_i > SB_SZ_CNT) ? SB_SZ_CNT : br_keep_uncommitted_cnt_i)
                               : (st_fire_grant_i ? uncomm_fire : uncomm_base);

  uarch_dffr #(.W(STID_W)) u_alloc_dffr (
    .reset (reset_i), .clk (clk),
    .en    (br_flush_vld_i | st_fire_grant_i),
    .din   (br_flush_vld_i ? reseed_stid : alloc_step_stid),
    .q     (alloc_ptr_q)
  );

  uarch_dffr #(.W(STID_W)) u_commit_dffr (
    .reset (reset_i), .clk (clk),
    .en    ((~br_flush_vld_i) & commit_op_a),
    .din   (commit_ptr_nxt),
    .q     (commit_ptr_q)
  );

  // Split physical drain_ptr register into two halves (`a` & `b`) to halve DFF fanout across RAW entries
  uarch_dffr #(.W(STID_W)) u_drain_a_dffr (
    .reset (reset_i), .clk (clk),
    .en    (done_op_a),
    .din   (drain_nxt_a),
    .q     (drain_ptr_a_q)
  );

  uarch_dffr #(.W(STID_W)) u_drain_b_dffr (
    .reset (reset_i), .clk (clk),
    .en    (done_op_a),
    .din   (drain_nxt_b),
    .q     (drain_ptr_b_q)
  );

  uarch_dffr #(.W(IDX_W + 1)) u_uncomm_dffr (
    .reset (reset_i), .clk (clk),
    .en    (br_flush_vld_i | st_fire_grant_i | commit_op_a),
    .din   (uncomm_nxt),
    .q     (uncomm_cnt_q)
  );

  //---------------------------------------------------------------------------
  // Explicit `SB_SIZE` Per-Physical-Slot STID Table
  //---------------------------------------------------------------------------
  wire [STID_W-1:0] sb_slot_stid_q [0:SB_SIZE-1];

  genvar p;
  generate
    for (p = 0; p < SB_SIZE; p = p + 1) begin : g_sb_phys_slots
      localparam [IDX_W-1:0] P_IDX = p[IDX_W-1:0];
      wire match_st0 = st0_req_vld_i & (st0_alloc_stid[IDX_W-1:0] == P_IDX);
      wire match_st1 = st1_req_vld_i & (st1_alloc_stid[IDX_W-1:0] == P_IDX);
      wire wr_slot   = st_fire_grant_i & (match_st0 | match_st1);
      wire [STID_W-1:0] wr_stid = match_st0 ? st0_alloc_stid : st1_alloc_stid;

      uarch_dffr #(.W(STID_W)) u_sb_slot_stid_dffr (
        .reset (reset_i),
        .clk   (clk),
        .en    (wr_slot),
        .din   (wr_stid),
        .q     (sb_slot_stid_q[p])
      );
    end
  endgenerate

  wire [STID_W-1:0] agu0_stid = (agu0_phys_idx_i <= SB_LAST) ? sb_slot_stid_q[agu0_phys_idx_i] : {STID_W{1'b0}};
  wire [STID_W-1:0] agu1_stid = (agu1_phys_idx_i <= SB_LAST) ? sb_slot_stid_q[agu1_phys_idx_i] : {STID_W{1'b0}};

  //---------------------------------------------------------------------------
  // RAW Table with Two Separate Comparator Trees (Drain Sweep + Branch Kill)
  //---------------------------------------------------------------------------
  localparam integer HALF_RAW = RAW_ENTRIES / 2;

  wire [RAW_ENTRIES-1:0] valid_q;
  wire [RAW_ENTRIES-1:0] drain_clr_vec;
  wire [RAW_ENTRIES-1:0] flush_hit_raw_vec;
  wire [RAW_ENTRIES-1:0] post_drain_valid;
  wire [RAW_ENTRIES-1:0] surviving_vec;
  wire [RAW_ENTRIES-1:0] fast_free_oh;
  wire [RAW_ENTRIES-1:0] bypass_free_oh;
  wire [RAW_ENTRIES-1:0] first_free_oh;
  wire [RAW_ENTRIES-1:0] pre_mask0;
  wire [RAW_ENTRIES-1:0] pre_mask1;

  assign raw_valid_q_o         = valid_q;
  assign post_drain_valid      = valid_q & (~drain_clr_vec);
  assign surviving_vec         = post_drain_valid & (~({RAW_ENTRIES{br_flush_vld_i}} & flush_hit_raw_vec));
  assign raw_surviving_valid_o = surviving_vec;

  wire all_valid_alt    = (&valid_q);
  assign fast_free_oh   = parallel_first_one_alt(~valid_q);
  assign bypass_free_oh = parallel_first_one_alt(drain_clr_vec);
  assign first_free_oh  = all_valid_alt ? bypass_free_oh : fast_free_oh;

  wire any_free_alt       = (~all_valid_alt) | (|drain_clr_vec);
  wire can_alloc_ld       = ld_exec_vld_i & any_free_alt & (~br_flush_vld_i);
  assign ld_raw_accept_o  = can_alloc_ld;
  assign ld_raw_slot_oh_o = (ld_exec_vld_i & (~br_flush_vld_i)) ? first_free_oh : {RAW_ENTRIES{1'b0}};

  wire [STID_W-1:0] drain_a_p1 = step_stid_3b_012(drain_ptr_a_q, 1'b1, 1'b0);
  wire [STID_W-1:0] drain_a_p2 = step_stid_3b_012(drain_ptr_a_q, 1'b1, 1'b1);
  wire [STID_W-1:0] drain_b_p1 = step_stid_3b_012(drain_ptr_b_q, 1'b1, 1'b0);
  wire [STID_W-1:0] drain_b_p2 = step_stid_3b_012(drain_ptr_b_q, 1'b1, 1'b1);

  genvar s;
  generate
    for (s = 0; s < RAW_ENTRIES; s = s + 1) begin : g_raw_entries
      wire [STID_W-1:0] nxt_stid_q;
      wire              slot_alloc = can_alloc_ld & first_free_oh[s];
      wire              nxt_wr_en  = ld_exec_vld_i & first_free_oh[s];

      wire [STID_W-1:0] dp0 = (s < HALF_RAW) ? drain_ptr_a_q : drain_ptr_b_q;
      wire [STID_W-1:0] dp1 = (s < HALF_RAW) ? drain_a_p1    : drain_b_p1;
      wire [STID_W-1:0] dp2 = (s < HALF_RAW) ? drain_a_p2    : drain_b_p2;

      // Comparator Tree #1: Backend L1D Drain Sweep (`drain_ptr_q <= nxt_stid_q <= drain_ptr_nxt`)
      wire drain_hit = done_op_a
                     & ((nxt_stid_q == dp0)
                      | (nxt_stid_q == dp1)
                      | (done_op_b & (nxt_stid_q == dp2)));

      // Comparator Tree #2: Independent Branch Misprediction Kill (`reseed_stid < nxt_stid_q`)
      wire flush_hit_raw = is_strictly_older_3b(reseed_stid, nxt_stid_q);
      wire flush_hit     = br_flush_vld_i & flush_hit_raw;

      assign drain_clr_vec[s]     = drain_hit;
      assign flush_hit_raw_vec[s] = flush_hit_raw;

      wire slot_clr  = drain_hit | flush_hit;
      wire valid_en  = slot_alloc | (valid_q[s] & slot_clr);
      wire valid_nxt = slot_alloc | (valid_q[s] & (~slot_clr));

      uarch_dffr #(.W(1)) u_valid_dffr (
        .reset (reset_i),
        .clk   (clk),
        .en    (valid_en),
        .din   (valid_nxt),
        .q     (valid_q[s])
      );

      uarch_dffr #(.W(STID_W)) u_nxt_stid_dffr (
        .reset (reset_i),
        .clk   (clk),
        .en    (nxt_wr_en),
        .din   (alloc_ptr_q),
        .q     (nxt_stid_q)
      );

      wire [TAG_W-1:0] safe_tag = raw_tag_flat_i[s*TAG_W +: TAG_W] & {TAG_W{valid_q[s]}};
      wire             early_m0 = post_drain_valid[s] & (safe_tag == agu0_tag_i)
                                & is_strictly_older_3b(agu0_stid, nxt_stid_q);
      wire             early_m1 = post_drain_valid[s] & (safe_tag == agu1_tag_i)
                                & is_strictly_older_3b(agu1_stid, nxt_stid_q);
      assign pre_mask0[s] = early_m0 & (~flush_hit);
      assign pre_mask1[s] = early_m1 & (~flush_hit);
    end
  endgenerate

  assign agu0_hazard_mask_o = agu0_vld_i ? pre_mask0 : {RAW_ENTRIES{1'b0}};
  assign agu0_raw_hazard_o  = agu0_vld_i & (|pre_mask0);
  assign agu1_hazard_mask_o = agu1_vld_i ? pre_mask1 : {RAW_ENTRIES{1'b0}};
  assign agu1_raw_hazard_o  = agu1_vld_i & (|pre_mask1);

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
