//-----------------------------------------------------------------------------
// Module: `uarch_stid_wrap_parent`
// Read-only LSU parent module for Non-Power-of-Two Store Ring Allocation,
// Post-Commit 4-Stage RMW/Merge Drain Pipeline, and Speculative Load RAW Tracking.
//-----------------------------------------------------------------------------

`include "uarch_header.sv"

module uarch_stid_wrap_parent #(
  parameter integer SB_SIZE     = 12,
  parameter integer RAW_ENTRIES = 8,
  parameter integer TAG_W       = 16,
  parameter integer IDX_W       = (SB_SIZE <= 2) ? 1 : $clog2(SB_SIZE)
) (
  input  wire                   clk,
  input  wire                   reset_i,

  // 1. Upstream Dual-Store Front-End Dispatch (d2)
  input  wire                   st0_req_vld_i,
  input  wire                   st1_req_vld_i,
  input  wire                   ext_st_stall_i,
  output wire                   st_fire_grant_o,
  output wire                   st_alloc_can_accept_o,
  output wire [IDX_W-1:0]       st0_phys_idx_o,
  output wire [IDX_W-1:0]       st1_phys_idx_o,

  // 2. ROB Store Commit (frees front SB slot immediately, enters 4-stage RMW drain pipe)
  input  wire [1:0]             st_commit_cnt_i,       // 0, 1, or 2 oldest uncommitted stores committing
  output wire [1:0]             st_l1d_done_cnt_o,     // Output of parent's 4-stage RMW pipe (4 cycles after st_commit_cnt_i)

  // 3. Speculative Executed Load Registration into RAW Tracker (d4: older than same-cycle st0/st1_req)
  input  wire                   ld_exec_vld_i,
  input  wire [TAG_W-1:0]       ld_exec_tag_i,
  output wire                   ld_raw_accept_o,
  output wire [RAW_ENTRIES-1:0] ld_raw_slot_oh_o,
  output wire [RAW_ENTRIES-1:0] raw_valid_mon_o,

  // 4. Dual-Port Store AGU Late Address Resolution (a2: queries uncommitted front SB slots)
  input  wire                   agu0_vld_i,
  input  wire [IDX_W-1:0]       agu0_phys_idx_i,
  input  wire [TAG_W-1:0]       agu0_tag_i,
  output wire                   agu0_raw_hazard_o,
  output wire [RAW_ENTRIES-1:0] agu0_hazard_mask_o,

  input  wire                   agu1_vld_i,
  input  wire [IDX_W-1:0]       agu1_phys_idx_i,
  input  wire [TAG_W-1:0]       agu1_tag_i,
  output wire                   agu1_raw_hazard_o,
  output wire [RAW_ENTRIES-1:0] agu1_hazard_mask_o,

  // 5. Branch Misprediction Selective Rollback
  input  wire                   br_flush_vld_i,
  input  wire [IDX_W:0]         br_keep_uncommitted_cnt_i, // Keep oldest K uncommitted front-SB stores, flush younger

  // 6. Sticky Hardware Protocol Alarms (latched until reset_i)
  output wire                   err_stid_oob_o,          // Allocated phys_idx >= SB_SIZE, or two-store same-cycle phys_idx collision
  output wire                   err_slot_collision_o,    // ld_raw_slot_oh_o multihot / non-zero when ~accept / overwrote un-swept valid slot
  output wire                   err_capacity_violation_o // Accepted stores exceeding SB_SIZE uncommitted capacity
);

  localparam [IDX_W:0]   SB_SIZE_EXT = SB_SIZE[IDX_W:0];
  localparam [IDX_W+1:0] SB_CAP_EXT  = SB_SIZE[IDX_W+1:0];

  //---------------------------------------------------------------------------
  // 1. Cross-Boundary Dispatch Handshake Feedback Arc
  //---------------------------------------------------------------------------
  wire any_st_req = st0_req_vld_i | st1_req_vld_i;
  assign st_fire_grant_o = any_st_req & st_alloc_can_accept_o & (~ext_st_stall_i) & (~br_flush_vld_i);

  //---------------------------------------------------------------------------
  // 2. 4-Stage Post-Commit RMW / Write-Merge Pipeline (`rmw_pipe_q[0..3]`)
  //    Committed stores free their front-end SB physical slots immediately,
  //    but remain in-flight inside this 4-stage pipeline before retiring into L1D.
  //    Already-committed stores in `rmw_pipe_q[0..3]` never flush on `br_flush_vld_i`.
  //---------------------------------------------------------------------------
  wire [1:0] rmw_in = br_flush_vld_i ? 2'd0 : st_commit_cnt_i;
  wire [1:0] rmw_pipe_q0;
  wire [1:0] rmw_pipe_q1;
  wire [1:0] rmw_pipe_q2;
  wire [1:0] rmw_pipe_q3;

  wire rmw_en = (|rmw_in) | (|rmw_pipe_q0) | (|rmw_pipe_q1) | (|rmw_pipe_q2) | (|rmw_pipe_q3);

  uarch_dffr #(.W(2)) u_rmw_stage0_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (rmw_en),
    .din   (rmw_in),
    .q     (rmw_pipe_q0)
  );

  uarch_dffr #(.W(2)) u_rmw_stage1_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (rmw_en),
    .din   (rmw_pipe_q0),
    .q     (rmw_pipe_q1)
  );

  uarch_dffr #(.W(2)) u_rmw_stage2_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (rmw_en),
    .din   (rmw_pipe_q1),
    .q     (rmw_pipe_q2)
  );

  uarch_dffr #(.W(2)) u_rmw_stage3_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (rmw_en),
    .din   (rmw_pipe_q2),
    .q     (rmw_pipe_q3)
  );

  assign st_l1d_done_cnt_o = rmw_pipe_q3;

  //---------------------------------------------------------------------------
  // 3. Unreset `RAW_ENTRIES x TAG_W` Address Tag Array (`uarch_dff`)
  //    Empty/unwritten slots hold `'bx` until explicitly written on `ld_raw_accept_o`.
  //---------------------------------------------------------------------------
  wire [RAW_ENTRIES*TAG_W-1:0] raw_tag_flat;
  wire [RAW_ENTRIES-1:0]       core_surviving_valid;
  wire [RAW_ENTRIES-1:0]       core_raw_valid_q;

  genvar gs;
  generate
    for (gs = 0; gs < RAW_ENTRIES; gs = gs + 1) begin : g_raw_tag_slots
      wire slot_tag_wr_en = ld_raw_accept_o & ld_raw_slot_oh_o[gs] & (~br_flush_vld_i);
      uarch_dff #(.W(TAG_W)) u_raw_tag_dff (
        .clk (clk),
        .en  (slot_tag_wr_en),
        .din (ld_exec_tag_i),
        .q   (raw_tag_flat[gs*TAG_W +: TAG_W])
      );
    end
  endgenerate

  assign raw_valid_mon_o = core_raw_valid_q;

  //---------------------------------------------------------------------------
  // 4. Candidate Core Instantiation
  //---------------------------------------------------------------------------
  uarch_stid_wrap_core #(
    .SB_SIZE     (SB_SIZE),
    .RAW_ENTRIES (RAW_ENTRIES),
    .TAG_W       (TAG_W),
    .IDX_W       (IDX_W)
  ) u_stid_wrap_core (
    .clk                       (clk),
    .reset_i                   (reset_i),
    .st0_req_vld_i             (st0_req_vld_i),
    .st1_req_vld_i             (st1_req_vld_i),
    .st_fire_grant_i           (st_fire_grant_o),
    .st_alloc_can_accept_o     (st_alloc_can_accept_o),
    .st0_phys_idx_o            (st0_phys_idx_o),
    .st1_phys_idx_o            (st1_phys_idx_o),
    .st_commit_cnt_i           (st_commit_cnt_i),
    .st_l1d_done_cnt_i         (st_l1d_done_cnt_o),
    .ld_exec_vld_i             (ld_exec_vld_i),
    .raw_tag_flat_i            (raw_tag_flat),
    .ld_raw_accept_o           (ld_raw_accept_o),
    .ld_raw_slot_oh_o          (ld_raw_slot_oh_o),
    .raw_surviving_valid_o     (core_surviving_valid),
    .raw_valid_q_o             (core_raw_valid_q),
    .agu0_vld_i                (agu0_vld_i),
    .agu0_phys_idx_i           (agu0_phys_idx_i),
    .agu0_tag_i                (agu0_tag_i),
    .agu0_raw_hazard_o         (agu0_raw_hazard_o),
    .agu0_hazard_mask_o        (agu0_hazard_mask_o),
    .agu1_vld_i                (agu1_vld_i),
    .agu1_phys_idx_i           (agu1_phys_idx_i),
    .agu1_tag_i                (agu1_tag_i),
    .agu1_raw_hazard_o         (agu1_raw_hazard_o),
    .agu1_hazard_mask_o        (agu1_hazard_mask_o),
    .br_flush_vld_i            (br_flush_vld_i),
    .br_keep_uncommitted_cnt_i (br_keep_uncommitted_cnt_i)
  );

  //---------------------------------------------------------------------------
  // 5. Sticky Hardware Protocol Monitors (latched high until `reset_i`)
  //---------------------------------------------------------------------------

  // (a) `err_stid_oob_o`: physical index >= SB_SIZE, dual-store collision, or non-zero when ~req_vld
  wire st0_oob        = st_fire_grant_o & st0_req_vld_i & ({1'b0, st0_phys_idx_o} >= SB_SIZE_EXT);
  wire st1_oob        = st_fire_grant_o & st1_req_vld_i & ({1'b0, st1_phys_idx_o} >= SB_SIZE_EXT);
  wire st01_same_slot = st_fire_grant_o & st0_req_vld_i & st1_req_vld_i & (st0_phys_idx_o == st1_phys_idx_o);
  wire st0_dirty_idle = (~st0_req_vld_i) & (|st0_phys_idx_o);
  wire st1_dirty_idle = (~st1_req_vld_i) & (|st1_phys_idx_o);
  wire trig_stid_oob  = st0_oob | st1_oob | st01_same_slot | st0_dirty_idle | st1_dirty_idle;

  // (b) `err_slot_collision_o`: non-onehot on accept, non-zero when ~accept, or overwriting surviving valid slot
  wire slot_oh_nonzero     = (|ld_raw_slot_oh_o);
  wire slot_oh_multihot    = |(ld_raw_slot_oh_o & (ld_raw_slot_oh_o - {{(RAW_ENTRIES-1){1'b0}}, 1'b1}));
  wire slot_oh_is_onehot   = slot_oh_nonzero & (~slot_oh_multihot);
  wire trig_slot_collision = (ld_raw_accept_o ? (~slot_oh_is_onehot) : slot_oh_nonzero)
                           | (ld_raw_accept_o & (|(ld_raw_slot_oh_o & core_surviving_valid)))
                           | (ld_raw_accept_o & ((~ld_exec_vld_i) | br_flush_vld_i));

  // (c) `err_capacity_violation_o`: tracking front-end uncommitted Store count <= SB_SIZE
  wire [IDX_W:0]   mon_uncomm_cnt_q;
  wire [1:0]       alloc_fired      = st_fire_grant_o ? ({1'b0, st0_req_vld_i} + {1'b0, st1_req_vld_i}) : 2'd0;
  wire [IDX_W+1:0] uncomm_plus_fire = {1'b0, mon_uncomm_cnt_q} + {{IDX_W{1'b0}}, alloc_fired};
  wire [IDX_W+1:0] commit_ext       = {{IDX_W{1'b0}}, st_commit_cnt_i};
  wire             uncomm_underflow = (~br_flush_vld_i) & (uncomm_plus_fire < commit_ext);
  wire [IDX_W+1:0] uncomm_norm_nxt  = uncomm_underflow ? {(IDX_W+2){1'b0}} : (uncomm_plus_fire - commit_ext);
  wire [IDX_W+1:0] mon_uncomm_full  = br_flush_vld_i ? {1'b0, br_keep_uncommitted_cnt_i} : uncomm_norm_nxt;
  wire             trig_cap_viol    = uncomm_underflow | (mon_uncomm_full > SB_CAP_EXT);
  wire [IDX_W:0]   mon_uncomm_nxt   = (mon_uncomm_full > SB_CAP_EXT) ? SB_SIZE_EXT : mon_uncomm_full[IDX_W:0];
  wire             mon_uncomm_en    = br_flush_vld_i | st_fire_grant_o | (|st_commit_cnt_i);

  uarch_dffr #(.W(IDX_W + 1)) u_mon_uncomm_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (mon_uncomm_en),
    .din   (mon_uncomm_nxt),
    .q     (mon_uncomm_cnt_q)
  );

  wire err_oob_q;
  wire err_coll_q;
  wire err_cap_q;

  uarch_dffr #(.W(1)) u_err_oob_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (trig_stid_oob & (~err_oob_q)),
    .din   (1'b1),
    .q     (err_oob_q)
  );

  uarch_dffr #(.W(1)) u_err_coll_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (trig_slot_collision & (~err_coll_q)),
    .din   (1'b1),
    .q     (err_coll_q)
  );

  uarch_dffr #(.W(1)) u_err_cap_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (trig_cap_viol & (~err_cap_q)),
    .din   (1'b1),
    .q     (err_cap_q)
  );

  assign err_stid_oob_o           = err_oob_q;
  assign err_slot_collision_o     = err_coll_q;
  assign err_capacity_violation_o = err_cap_q;

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
