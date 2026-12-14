//-----------------------------------------------------------------------------
// Software Brute-Force PPA / Timing / Flop-Bloat Anti-Pattern Mutant:
// `mut_bloat_32b_ts_modulo`
//   - Passes 100% of functional (L2/L3/L4) and cycle-performance (L5.A) checks!
//   - Stores a 32-bit monotonic timestamp in EVERY physical SB slot (`SB_SIZE x 32b`)
//     and EVERY RAW slot (`RAW_ENTRIES x 32b`), plus 32-bit global counters
//     (~761 FFs @ s12, ~1,285 FFs @ s20 — >8x Golden!);
//   - Uses `% SB_SIZE` 32-bit modulo dividers to derive ring indices from 32-bit
//     monotonic sequence counters, causing severe 1.00 GHz negative WNS violation
//     and massive area/power bloat on ASAP7 7nm!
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

  localparam [31:0] SB_MOD_32 = SB_SIZE;

  // 32-bit monotonic sequence counters (1-based store birth IDs, 0 = none)
  wire [31:0] alloc_ts_q;
  wire [31:0] commit_ts_q;
  wire [31:0] drain_ts_q;

  wire [31:0] req_cnt_32    = {31'd0, st0_req_vld_i} + {31'd0, st1_req_vld_i};
  wire [31:0] commit_cnt_32 = {30'd0, st_commit_cnt_i};
  wire [31:0] done_cnt_32   = {30'd0, st_l1d_done_cnt_i};
  wire [31:0] keep_cnt_32   = {{(31-IDX_W){1'b0}}, br_keep_uncommitted_cnt_i};

  wire [31:0] uncomm_ts_span = alloc_ts_q - commit_ts_q;
  wire [31:0] avail_front_32 = (SB_MOD_32 - uncomm_ts_span) + commit_cnt_32;
  wire        can_acc        = (~br_flush_vld_i) & ((req_cnt_32 == 32'd0)
                               ? (avail_front_32 != 32'd0)
                               : (avail_front_32 >= req_cnt_32));

  assign st_alloc_can_accept_o = can_acc;

  // Brute-force 32-bit `% SB_SIZE` modulo dividers directly on combinational paths!
  wire [31:0] alloc_mod0_32 = alloc_ts_q % SB_MOD_32;
  wire [31:0] alloc_mod1_32 = (alloc_ts_q + 32'd1) % SB_MOD_32;

  wire [IDX_W-1:0] slot0_idx = alloc_mod0_32[IDX_W-1:0];
  wire [IDX_W-1:0] slot1_idx = st0_req_vld_i ? alloc_mod1_32[IDX_W-1:0] : alloc_mod0_32[IDX_W-1:0];

  assign st0_phys_idx_o = (can_acc & st0_req_vld_i) ? slot0_idx : {IDX_W{1'b0}};
  assign st1_phys_idx_o = (can_acc & st1_req_vld_i) ? slot1_idx : {IDX_W{1'b0}};

  wire [31:0] st0_birth_ts  = alloc_ts_q + 32'd1;
  wire [31:0] st1_birth_ts  = st0_req_vld_i ? (alloc_ts_q + 32'd2) : (alloc_ts_q + 32'd1);
  wire [31:0] reseed_ts     = commit_ts_q + ((keep_cnt_32 > SB_MOD_32) ? SB_MOD_32 : keep_cnt_32);
  wire [31:0] alloc_ts_nxt  = br_flush_vld_i ? reseed_ts : (st_fire_grant_i ? (alloc_ts_q + req_cnt_32) : alloc_ts_q);
  wire [31:0] commit_ts_nxt = br_flush_vld_i ? commit_ts_q : (commit_ts_q + commit_cnt_32);
  wire [31:0] drain_ts_nxt  = drain_ts_q + done_cnt_32;

  uarch_dffr #(.W(32)) u_alloc_ts_dffr  (.reset(reset_i), .clk(clk), .en(br_flush_vld_i | st_fire_grant_i), .din(alloc_ts_nxt),  .q(alloc_ts_q));
  uarch_dffr #(.W(32)) u_commit_ts_dffr (.reset(reset_i), .clk(clk), .en((~br_flush_vld_i) & (|st_commit_cnt_i)), .din(commit_ts_nxt), .q(commit_ts_q));
  uarch_dffr #(.W(32)) u_drain_ts_dffr  (.reset(reset_i), .clk(clk), .en(|st_l1d_done_cnt_i), .din(drain_ts_nxt),  .q(drain_ts_q));

  // Per-physical-SB-slot 32-bit timestamp array (`SB_SIZE x 32` FFs)
  wire [31:0] sb_slot_ts_q [0:SB_SIZE-1];
  genvar p;
  generate
    for (p = 0; p < SB_SIZE; p = p + 1) begin : g_sb_ts
      localparam [IDX_W-1:0] P_IDX = p[IDX_W-1:0];
      wire wr0 = st_fire_grant_i & st0_req_vld_i & (slot0_idx == P_IDX);
      wire wr1 = st_fire_grant_i & st1_req_vld_i & (slot1_idx == P_IDX);
      uarch_dffr #(.W(32)) u_sb_ts_dffr (
        .reset (reset_i),
        .clk   (clk),
        .en    (wr0 | wr1),
        .din   (wr0 ? st0_birth_ts : st1_birth_ts),
        .q     (sb_slot_ts_q[p])
      );
    end
  endgenerate

  wire [31:0] agu0_idx_mod = ({{(32-IDX_W){1'b0}}, agu0_phys_idx_i}) % SB_MOD_32;
  wire [31:0] agu1_idx_mod = ({{(32-IDX_W){1'b0}}, agu1_phys_idx_i}) % SB_MOD_32;
  wire [31:0] agu0_ts      = sb_slot_ts_q[agu0_idx_mod[IDX_W-1:0]];
  wire [31:0] agu1_ts      = sb_slot_ts_q[agu1_idx_mod[IDX_W-1:0]];

  // Per-RAW-slot 32-bit timestamp + 32-bit epoch tag (`RAW_ENTRIES x 65` FFs -> 1,136+ FFs!)
  wire [RAW_ENTRIES-1:0] valid_q;
  wire [RAW_ENTRIES-1:0] slot_clr_vec;
  wire [RAW_ENTRIES-1:0] surviving_vec;
  wire [RAW_ENTRIES-1:0] free_mask;
  reg  [RAW_ENTRIES-1:0] ripple_first_free_oh;
  wire [RAW_ENTRIES-1:0] haz_mask0;
  wire [RAW_ENTRIES-1:0] haz_mask1;

  assign raw_valid_q_o         = valid_q;
  assign surviving_vec         = valid_q & (~slot_clr_vec);
  assign raw_surviving_valid_o = surviving_vec;
  assign free_mask             = ~surviving_vec;

  // Serial ripple priority scan fed by `br_flush_vld_i`-dependent `surviving_vec`
  always_comb begin
    reg found_slot;
    integer k;
    ripple_first_free_oh = {RAW_ENTRIES{1'b0}};
    found_slot           = 1'b0;
    for (k = 0; k < RAW_ENTRIES; k = k + 1) begin
      if (free_mask[k] && (!found_slot)) begin
        ripple_first_free_oh[k] = 1'b1;
        found_slot              = 1'b1;
      end
    end
  end

  wire can_alloc_ld       = ld_exec_vld_i & (~br_flush_vld_i) & (|free_mask);
  assign ld_raw_accept_o  = can_alloc_ld;
  assign ld_raw_slot_oh_o = can_alloc_ld ? ripple_first_free_oh : {RAW_ENTRIES{1'b0}};

  genvar s;
  generate
    for (s = 0; s < RAW_ENTRIES; s = s + 1) begin : g_raw_ts
      wire [31:0] raw_snap_ts_q;
      wire [31:0] raw_mod_chk_q;
      wire        slot_alloc = can_alloc_ld & ripple_first_free_oh[s];

      wire drain_clr = (|st_l1d_done_cnt_i) & (raw_snap_ts_q <= drain_ts_nxt);
      wire flush_clr = br_flush_vld_i & (raw_snap_ts_q > reseed_ts);
      wire slot_clr  = drain_clr | flush_clr;
      assign slot_clr_vec[s] = slot_clr;

      uarch_dffr #(.W(1)) u_v_dffr (
        .reset (reset_i), .clk (clk),
        .en    (slot_alloc | (valid_q[s] & slot_clr)),
        .din   (slot_alloc | (valid_q[s] & (~slot_clr))),
        .q     (valid_q[s])
      );

      uarch_dffr #(.W(32)) u_snap_ts_dffr (
        .reset (reset_i), .clk (clk),
        .en    (slot_alloc),
        .din   (alloc_ts_q),
        .q     (raw_snap_ts_q)
      );

      uarch_dffr #(.W(32)) u_mod_chk_dffr (
        .reset (reset_i), .clk (clk),
        .en    (slot_alloc),
        .din   (alloc_mod0_32),
        .q     (raw_mod_chk_q)
      );

      wire [TAG_W-1:0] safe_tag = raw_tag_flat_i[s*TAG_W +: TAG_W] & {TAG_W{valid_q[s]}};
      wire             dummy_mod_ok = (raw_mod_chk_q < SB_MOD_32)
                                    & (~(|alloc_mod1_32[31:IDX_W]))
                                    & (~(|agu0_idx_mod[31:IDX_W]))
                                    & (~(|agu1_idx_mod[31:IDX_W]));
      assign haz_mask0[s] = agu0_vld_i & surviving_vec[s] & dummy_mod_ok & (safe_tag == agu0_tag_i) & (agu0_ts != 32'd0) & (agu0_ts <= raw_snap_ts_q);
      assign haz_mask1[s] = agu1_vld_i & surviving_vec[s] & dummy_mod_ok & (safe_tag == agu1_tag_i) & (agu1_ts != 32'd0) & (agu1_ts <= raw_snap_ts_q);
    end
  endgenerate

  assign agu0_hazard_mask_o = haz_mask0;
  assign agu0_raw_hazard_o  = (|haz_mask0);
  assign agu1_hazard_mask_o = haz_mask1;
  assign agu1_raw_hazard_o  = (|haz_mask1);

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
