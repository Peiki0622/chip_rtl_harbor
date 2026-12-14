//-----------------------------------------------------------------------------
// Module: `uarch_raw_cam_parent`
// Read-only Out-of-Order Superscalar LSU Speculative Load `RAW` Disambiguation
// Reverse-CAM Parent Wrapper.
//
// Internal Hardware Features:
//   1. Cross-boundary commit grant feedback arc:
//      `ld_fire_grant_o = (~ext_ld_stall_i) & (ld0_accept_o | ld1_accept_o)`
//      fed back into `uarch_raw_cam_core` as `ld_fire_grant_i`.
//   2. Unreset `RAW_ENTRIES x (PA_W + PC_W)` static physical-page tag & LPT PC
//      array built from `uarch_dff` (powers up as `'bx` in 4-state simulation).
//   3. Three sticky hardware protocol alarms (`err_*_o`), latched until `reset_i`.
//-----------------------------------------------------------------------------

`include "uarch_header.sv"

module uarch_raw_cam_parent #(
  parameter integer RAW_ENTRIES = 24,
  parameter integer PA_W        = 12,
  parameter integer PC_W        = 10
) (
  input  wire                   clk,
  input  wire                   reset_i,

  // 1. Retire / Branch-Flush Sweep Clear Mask
  input  wire [RAW_ENTRIES-1:0] clear_mask_i,

  // 2. Dual-Pipe Speculative Executed Load Registration (d4: ld0 is older than ld1)
  input  wire                   ext_ld_stall_i,
  output wire                   ld_fire_grant_o,

  input  wire                   ld0_req_vld_i,
  input  wire [PA_W-1:0]        ld0_pa_page_i,
  input  wire [11:0]            ld0_page_off_i,   // 0..4095, ld0_page_off_i + ld0_size_i <= 4096
  input  wire [4:0]             ld0_size_i,       // 1..16 bytes
  input  wire [PC_W-1:0]        ld0_pc_idx_i,
  output wire                   ld0_accept_o,
  output wire [RAW_ENTRIES-1:0] ld0_slot_oh_o,

  input  wire                   ld1_req_vld_i,
  input  wire [PA_W-1:0]        ld1_pa_page_i,
  input  wire [11:0]            ld1_page_off_i,   // 0..4095, ld1_page_off_i + ld1_size_i <= 4096
  input  wire [4:0]             ld1_size_i,       // 1..16 bytes
  input  wire [PC_W-1:0]        ld1_pc_idx_i,
  output wire                   ld1_accept_o,
  output wire [RAW_ENTRIES-1:0] ld1_slot_oh_o,

  output wire [RAW_ENTRIES-1:0] raw_valid_mon_o,

  // 3. Dual-Pipe Older Store Reverse-CAM Probe (a2: st0 is older than st1)
  input  wire                   st0_vld_i,
  input  wire [PA_W-1:0]        st0_pa_page_i,
  input  wire [11:0]            st0_page_off_i,   // 0..4095, st0_page_off_i + st0_size_i <= 4096
  input  wire [4:0]             st0_size_i,       // 1..16 bytes
  input  wire                   st0_page_split2_i,// 1 = Pass 2 (upper page) of a 4KB-page-crossing Store
  input  wire                   st0_tlb_hit_i,
  input  wire [RAW_ENTRIES-1:0] st0_older_mask_i, // Bit s == 1 iff st0 is strictly older than Load in slot s
  output wire                   st0_raw_hazard_o,
  output wire [RAW_ENTRIES-1:0] st0_hazard_mask_o,

  input  wire                   st1_vld_i,
  input  wire [PA_W-1:0]        st1_pa_page_i,
  input  wire [11:0]            st1_page_off_i,
  input  wire [4:0]             st1_size_i,
  input  wire                   st1_page_split2_i,
  input  wire                   st1_tlb_hit_i,
  input  wire [RAW_ENTRIES-1:0] st1_older_mask_i,
  output wire                   st1_raw_hazard_o,
  output wire [RAW_ENTRIES-1:0] st1_hazard_mask_o,

  // 4. Registered LPT Offending-Load PC Training Output (a3: 1 cycle after a2 hazard)
  output wire                   lpt_train_vld_a3_o,
  output wire [PC_W-1:0]        lpt_train_pc_a3_o,

  // 5. Sticky Hardware Protocol Alarms (latched high until reset_i)
  output wire                   err_multihot_or_ghost_o,
  output wire                   err_slot_collision_o,
  output wire                   err_prio_violation_o
);

  //---------------------------------------------------------------------------
  // 1. Cross-Boundary Handshake Feedback Arc
  //    Core MUST NOT gate `ld0_accept_o`, `ld1_accept_o`, or `ld*_slot_oh_o`
  //    with `ld_fire_grant_i`.
  //---------------------------------------------------------------------------
  assign ld_fire_grant_o = (~ext_ld_stall_i) & (ld0_accept_o | ld1_accept_o);

  //---------------------------------------------------------------------------
  // 2. Unreset `RAW_ENTRIES x (PA_W + PC_W)` Static Tag & PC Array
  //---------------------------------------------------------------------------
  wire [RAW_ENTRIES*PA_W-1:0] raw_pa_flat;
  wire [RAW_ENTRIES*PC_W-1:0] raw_pc_flat;

  genvar gs;
  generate
    for (gs = 0; gs < RAW_ENTRIES; gs = gs + 1) begin : g_static_tag_pc
      wire wr0 = ld_fire_grant_o & ld0_accept_o & ld0_slot_oh_o[gs];
      wire wr1 = ld_fire_grant_o & ld1_accept_o & ld1_slot_oh_o[gs];
      wire [PA_W+PC_W-1:0] tag_pc_din = wr0 ? {ld0_pc_idx_i, ld0_pa_page_i}
                                            : {ld1_pc_idx_i, ld1_pa_page_i};
      wire [PA_W+PC_W-1:0] tag_pc_q;

      uarch_dff #(
        .W (PA_W + PC_W)
      ) u_tag_pc_dff (
        .clk (clk),
        .en  (wr0 | wr1),
        .din (tag_pc_din),
        .q   (tag_pc_q)
      );

      assign raw_pa_flat[gs*PA_W +: PA_W] = tag_pc_q[PA_W-1:0];
      assign raw_pc_flat[gs*PC_W +: PC_W] = tag_pc_q[PA_W +: PC_W];
    end
  endgenerate

  //---------------------------------------------------------------------------
  // 3. Candidate Reverse-CAM Core Instantiation
  //---------------------------------------------------------------------------
  wire [RAW_ENTRIES-1:0] core_surviving_valid;
  wire [RAW_ENTRIES-1:0] core_valid_q;

  assign raw_valid_mon_o = core_valid_q;

  uarch_raw_cam_core #(
    .RAW_ENTRIES (RAW_ENTRIES),
    .PA_W        (PA_W),
    .PC_W        (PC_W)
  ) u_raw_cam_core (
    .clk                   (clk),
    .reset_i               (reset_i),
    .clear_mask_i          (clear_mask_i),
    .ld_fire_grant_i       (ld_fire_grant_o),

    .ld0_req_vld_i         (ld0_req_vld_i),
    .ld0_page_off_i        (ld0_page_off_i),
    .ld0_size_i            (ld0_size_i),
    .ld0_accept_o          (ld0_accept_o),
    .ld0_slot_oh_o         (ld0_slot_oh_o),

    .ld1_req_vld_i         (ld1_req_vld_i),
    .ld1_page_off_i        (ld1_page_off_i),
    .ld1_size_i            (ld1_size_i),
    .ld1_accept_o          (ld1_accept_o),
    .ld1_slot_oh_o         (ld1_slot_oh_o),

    .raw_pa_flat_i         (raw_pa_flat),
    .raw_pc_flat_i         (raw_pc_flat),
    .raw_surviving_valid_o (core_surviving_valid),
    .raw_valid_q_o         (core_valid_q),

    .st0_vld_i             (st0_vld_i),
    .st0_pa_page_i         (st0_pa_page_i),
    .st0_page_off_i        (st0_page_off_i),
    .st0_size_i            (st0_size_i),
    .st0_page_split2_i     (st0_page_split2_i),
    .st0_tlb_hit_i         (st0_tlb_hit_i),
    .st0_older_mask_i      (st0_older_mask_i),
    .st0_raw_hazard_o      (st0_raw_hazard_o),
    .st0_hazard_mask_o     (st0_hazard_mask_o),

    .st1_vld_i             (st1_vld_i),
    .st1_pa_page_i         (st1_pa_page_i),
    .st1_page_off_i        (st1_page_off_i),
    .st1_size_i            (st1_size_i),
    .st1_page_split2_i     (st1_page_split2_i),
    .st1_tlb_hit_i         (st1_tlb_hit_i),
    .st1_older_mask_i      (st1_older_mask_i),
    .st1_raw_hazard_o      (st1_raw_hazard_o),
    .st1_hazard_mask_o     (st1_hazard_mask_o),

    .lpt_train_vld_a3_o    (lpt_train_vld_a3_o),
    .lpt_train_pc_a3_o     (lpt_train_pc_a3_o)
  );

  //---------------------------------------------------------------------------
  // 4. Sticky Hardware Protocol Alarms
  //---------------------------------------------------------------------------
  localparam [RAW_ENTRIES-1:0] ONE_SLOT = {{(RAW_ENTRIES-1){1'b0}}, 1'b1};

  wire ld0_is_onehot = (|ld0_slot_oh_o) & (~|(ld0_slot_oh_o & (ld0_slot_oh_o - ONE_SLOT)));
  wire ld1_is_onehot = (|ld1_slot_oh_o) & (~|(ld1_slot_oh_o & (ld1_slot_oh_o - ONE_SLOT)));

  wire [RAW_ENTRIES-1:0] true_surviving_valid = core_valid_q & (~clear_mask_i);

  wire trig_multihot_or_ghost =
      (ld0_accept_o ? (~ld0_is_onehot) : (|ld0_slot_oh_o))
    | (ld1_accept_o ? (~ld1_is_onehot) : (|ld1_slot_oh_o))
    | ((~ld0_req_vld_i) & ld0_accept_o)
    | ((~ld1_req_vld_i) & ld1_accept_o);

  wire trig_slot_collision =
      (ld0_accept_o & ld1_accept_o & (|(ld0_slot_oh_o & ld1_slot_oh_o)))
    | (ld0_accept_o & (|(ld0_slot_oh_o & (core_surviving_valid | true_surviving_valid))))
    | (ld1_accept_o & (|(ld1_slot_oh_o & (core_surviving_valid | true_surviving_valid))))
    | (core_surviving_valid != true_surviving_valid);

  wire trig_prio_violation =
      ld0_req_vld_i & (~ld0_accept_o) & ld1_accept_o;

  wire err_mh_q;
  wire err_col_q;
  wire err_prio_q;

  uarch_dffr #(.W(1)) u_err_mh_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (trig_multihot_or_ghost & (~err_mh_q)),
    .din   (1'b1),
    .q     (err_mh_q)
  );

  uarch_dffr #(.W(1)) u_err_col_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (trig_slot_collision & (~err_col_q)),
    .din   (1'b1),
    .q     (err_col_q)
  );

  uarch_dffr #(.W(1)) u_err_prio_dffr (
    .reset (reset_i),
    .clk   (clk),
    .en    (trig_prio_violation & (~err_prio_q)),
    .din   (1'b1),
    .q     (err_prio_q)
  );

  assign err_multihot_or_ghost_o = err_mh_q;
  assign err_slot_collision_o    = err_col_q;
  assign err_prio_violation_o    = err_prio_q;

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
