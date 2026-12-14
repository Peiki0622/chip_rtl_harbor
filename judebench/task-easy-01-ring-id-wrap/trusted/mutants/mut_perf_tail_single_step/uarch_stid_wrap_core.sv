//-----------------------------------------------------------------------------
// Cycle-Performance Mutant #3: `mut_perf_tail_single_step`
// 100% functionally valid across L2/L3/L4, EXCEPT:
//   - Inserts conservative backpressure bubbles whenever a dual-store dispatch
//     (`st0_req_vld_i & st1_req_vld_i`) crosses the non-power-of-two ring tail
//     (`alloc_idx_q == SB_SIZE - 1` or `SB_SIZE - 2`), stalling before stepping across
//     the wrap boundary (`Perf 3`).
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
    begin
      idx_in        = stid_in[IDX_W-1:0];
      wrap_in       = stid_in[STID_W-1:IDX_W];
      idx_sum       = idx_in + {{(IDX_W-1){1'b0}}, op_a} + {{(IDX_W-1){1'b0}}, op_b};
      wrap_to_one   = (idx_in == SB_LAST) & (op_a & op_b);
      wrap_any      = ((idx_in == SB_LAST) & (op_a | op_b)) | ((idx_in == SB_PENULT) & (op_a & op_b));
      stid_step_012 = {wrap_in + {1'b0, wrap_any}, wrap_any ? {{(IDX_W-1){1'b0}}, wrap_to_one} : idx_sum};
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
      stid_add_keep = {base_wrap + {1'b0, cross_lap}, cross_lap ? wrapped_idx : sum_full[IDX_W-1:0]};
    end
  endfunction

  function automatic in_closed_arc(
    input [STID_W-1:0] x,
    input [STID_W-1:0] lo,
    input [STID_W-1:0] hi
  );
    begin
      in_closed_arc = (hi < lo) ? ((lo <= x) | (x <= hi)) : ((lo <= x) & (x <= hi));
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

  wire [STID_W-1:0] alloc_ptr_q;
  wire [STID_W-1:0] commit_ptr_q;
  wire [STID_W-1:0] drain_ptr_q;
  wire [IDX_W:0]    uncomm_cnt_q;
  wire [1:0]        tail_wrap_wait_q;

  wire [IDX_W-1:0] alloc_idx_q   = alloc_ptr_q[IDX_W-1:0];
  wire [IDX_W-1:0] commit_idx_q  = commit_ptr_q[IDX_W-1:0];
  wire [1:0]       commit_wrap_q = commit_ptr_q[STID_W-1:IDX_W];

  wire [1:0]       req_cnt     = {1'b0, st0_req_vld_i} + {1'b0, st1_req_vld_i};
  wire [IDX_W+1:0] avail_front = (SB_SZ_EXT - {1'b0, uncomm_cnt_q}) + {{IDX_W{1'b0}}, st_commit_cnt_i};
  wire             cap_ok      = (req_cnt == 2'd0) ? (avail_front != {(IDX_W+2){1'b0}})
                                                   : (avail_front >= {{IDX_W{1'b0}}, req_cnt});

  // CONSERVATIVE DEFECT: at tail boundary (`SB_SIZE - 1` or `SB_SIZE - 2`), dual-store
  // wrap-around dispatch stalls for multi-cycle boundary preparation before accepting!
  wire dual_at_tail    = st0_req_vld_i & st1_req_vld_i & ((alloc_idx_q == SB_LAST) | (alloc_idx_q == SB_PENULT));
  wire tail_stall_hold = dual_at_tail & (tail_wrap_wait_q != 2'd2);
  wire [1:0] tail_wait_nxt = (br_flush_vld_i | st_fire_grant_i | (~dual_at_tail))
                             ? 2'd0
                             : (cap_ok ? (tail_wrap_wait_q + 2'd1) : tail_wrap_wait_q);

  uarch_dffr #(.W(2)) u_tail_wait_dffr (
    .reset (reset_i), .clk (clk),
    .en    (br_flush_vld_i | st_fire_grant_i | dual_at_tail | (|tail_wrap_wait_q)),
    .din   (tail_wait_nxt),
    .q     (tail_wrap_wait_q)
  );

  assign st_alloc_can_accept_o = (~br_flush_vld_i) & cap_ok & (~tail_stall_hold);

  wire [IDX_W-1:0] alloc_idx_plus1 = (alloc_idx_q == SB_LAST) ? {IDX_W{1'b0}} : (alloc_idx_q + {{(IDX_W-1){1'b0}}, 1'b1});
  assign st0_phys_idx_o = (st_alloc_can_accept_o & st0_req_vld_i) ? alloc_idx_q : {IDX_W{1'b0}};
  assign st1_phys_idx_o = (st_alloc_can_accept_o & st1_req_vld_i)
                          ? (st0_req_vld_i ? alloc_idx_plus1 : alloc_idx_q)
                          : {IDX_W{1'b0}};

  wire [STID_W-1:0] alloc_ptr_stepped = stid_step_012(alloc_ptr_q, st0_req_vld_i, st1_req_vld_i);
  wire [STID_W-1:0] reseed_ptr        = stid_add_keep(commit_ptr_q, br_keep_uncommitted_cnt_i);
  wire              commit_op_a       = (|st_commit_cnt_i);
  wire              commit_op_b       = st_commit_cnt_i[1];
  wire [STID_W-1:0] commit_ptr_nxt    = stid_step_012(commit_ptr_q, commit_op_a, commit_op_b);
  wire              done_op_a         = (|st_l1d_done_cnt_i);
  wire              done_op_b         = st_l1d_done_cnt_i[1];
  wire [STID_W-1:0] drain_ptr_plus1   = stid_step_012(drain_ptr_q, 1'b1, 1'b0);
  wire [STID_W-1:0] drain_ptr_plus2   = stid_step_012(drain_ptr_q, 1'b1, 1'b1);
  wire [STID_W-1:0] drain_ptr_nxt     = stid_step_012(drain_ptr_q, done_op_a, done_op_b);

  wire [IDX_W:0] uncomm_after_commit = uncomm_cnt_q - {{(IDX_W-1){1'b0}}, st_commit_cnt_i};
  wire [IDX_W:0] uncomm_with_fire    = uncomm_after_commit + {{(IDX_W-1){1'b0}}, req_cnt};
  wire [IDX_W:0] uncomm_reseed_clmp  = (br_keep_uncommitted_cnt_i > SB_SZ_CNT) ? SB_SZ_CNT : br_keep_uncommitted_cnt_i;
  wire [IDX_W:0] uncomm_cnt_nxt      = br_flush_vld_i ? uncomm_reseed_clmp
                                                      : (st_fire_grant_i ? uncomm_with_fire : uncomm_after_commit);

  uarch_dffr #(.W(STID_W))    u_alloc_ptr_dffr  (.reset(reset_i), .clk(clk), .en(br_flush_vld_i | st_fire_grant_i), .din(br_flush_vld_i ? reseed_ptr : alloc_ptr_stepped), .q(alloc_ptr_q));
  uarch_dffr #(.W(STID_W))    u_commit_ptr_dffr (.reset(reset_i), .clk(clk), .en((~br_flush_vld_i) & commit_op_a),  .din(commit_ptr_nxt), .q(commit_ptr_q));
  uarch_dffr #(.W(STID_W))    u_drain_ptr_dffr  (.reset(reset_i), .clk(clk), .en(done_op_a),                        .din(drain_ptr_nxt),  .q(drain_ptr_q));
  uarch_dffr #(.W(IDX_W + 1)) u_uncomm_cnt_dffr (.reset(reset_i), .clk(clk), .en(br_flush_vld_i | st_fire_grant_i | commit_op_a), .din(uncomm_cnt_nxt), .q(uncomm_cnt_q));

  wire [1:0] commit_wrap_plus1 = commit_wrap_q + 2'd1;
  wire [1:0] agu0_wrap         = (agu0_phys_idx_i >= commit_idx_q) ? commit_wrap_q : commit_wrap_plus1;
  wire [1:0] agu0_wrap_plus1   = agu0_wrap + 2'd1;
  wire [1:0] agu1_wrap         = (agu1_phys_idx_i >= commit_idx_q) ? commit_wrap_q : commit_wrap_plus1;
  wire [1:0] agu1_wrap_plus1   = agu1_wrap + 2'd1;

  wire [RAW_ENTRIES-1:0] valid_q;
  wire [RAW_ENTRIES-1:0] drain_only_clr;
  wire [RAW_ENTRIES-1:0] outside_reseed_arc;
  wire [RAW_ENTRIES-1:0] post_drain_valid = valid_q & (~drain_only_clr);
  wire [RAW_ENTRIES-1:0] surviving_vec    = post_drain_valid & (~({RAW_ENTRIES{br_flush_vld_i}} & outside_reseed_arc));
  wire [RAW_ENTRIES-1:0] pre_first_free_oh;
  wire [RAW_ENTRIES-1:0] pre_haz_mask0;
  wire [RAW_ENTRIES-1:0] pre_haz_mask1;

  assign raw_valid_q_o         = valid_q;
  assign raw_surviving_valid_o = surviving_vec;

  wire all_slots_valid     = (&valid_q);
  assign pre_first_free_oh = all_slots_valid ? parallel_first_one(drain_only_clr) : parallel_first_one(~valid_q);
  wire can_alloc_ld        = ld_exec_vld_i & ((~all_slots_valid) | (|drain_only_clr)) & (~br_flush_vld_i);
  assign ld_raw_accept_o   = can_alloc_ld;
  assign ld_raw_slot_oh_o  = (ld_exec_vld_i & (~br_flush_vld_i)) ? pre_first_free_oh : {RAW_ENTRIES{1'b0}};

  genvar s;
  generate
    for (s = 0; s < RAW_ENTRIES; s = s + 1) begin : g_raw_entries
      wire [STID_W-1:0] nxt_stid_q;
      assign drain_only_clr[s] = done_op_a & ((nxt_stid_q == drain_ptr_q) | (nxt_stid_q == drain_ptr_plus1) | (done_op_b & (nxt_stid_q == drain_ptr_plus2)));
      wire in_surv_arc = in_closed_arc(nxt_stid_q, drain_ptr_nxt, reseed_ptr);
      assign outside_reseed_arc[s] = ~in_surv_arc;

      wire slot_clear     = drain_only_clr[s] | (br_flush_vld_i & (~in_surv_arc));
      wire slot_alloc     = can_alloc_ld & pre_first_free_oh[s];
      wire nxt_stid_wr_en = ld_exec_vld_i & pre_first_free_oh[s];

      uarch_dffr #(.W(1))      u_valid_dffr    (.reset(reset_i), .clk(clk), .en(slot_alloc | (valid_q[s] & slot_clear)), .din(slot_alloc | (valid_q[s] & (~slot_clear))), .q(valid_q[s]));
      uarch_dffr #(.W(STID_W)) u_nxt_stid_dffr (.reset(reset_i), .clk(clk), .en(nxt_stid_wr_en), .din(alloc_ptr_q), .q(nxt_stid_q));

      wire [TAG_W-1:0] safe_tag = raw_tag_flat_i[s*TAG_W +: TAG_W] & {TAG_W{valid_q[s]}};
      wire [IDX_W-1:0] nxt_idx  = nxt_stid_q[IDX_W-1:0];
      wire [1:0]       nxt_wrap = nxt_stid_q[STID_W-1:IDX_W];
      wire st_older0 = ((nxt_wrap == agu0_wrap) & (agu0_phys_idx_i < nxt_idx)) | ((nxt_wrap == agu0_wrap_plus1) & (agu0_phys_idx_i >= nxt_idx));
      wire st_older1 = ((nxt_wrap == agu1_wrap) & (agu1_phys_idx_i < nxt_idx)) | ((nxt_wrap == agu1_wrap_plus1) & (agu1_phys_idx_i >= nxt_idx));

      assign pre_haz_mask0[s] = surviving_vec[s] & (safe_tag == agu0_tag_i) & st_older0;
      assign pre_haz_mask1[s] = surviving_vec[s] & (safe_tag == agu1_tag_i) & st_older1;
    end
  endgenerate

  assign agu0_hazard_mask_o = agu0_vld_i ? pre_haz_mask0 : {RAW_ENTRIES{1'b0}};
  assign agu0_raw_hazard_o  = agu0_vld_i & (|pre_haz_mask0);
  assign agu1_hazard_mask_o = agu1_vld_i ? pre_haz_mask1 : {RAW_ENTRIES{1'b0}};
  assign agu1_raw_hazard_o  = agu1_vld_i & (|pre_haz_mask1);

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
