//-----------------------------------------------------------------------------
// Candidate Module Skeleton: `uarch_raw_cam_core`
// Implement the synthesizable Out-of-Order Speculative Load `RAW` Disambiguation
// Dual-Pipe Cross-Cacheline / 4KB Page-Split Reverse-CAM & LPT Training Core.
// Do NOT modify the module name, parameter list, or port declarations.
//-----------------------------------------------------------------------------

`include "uarch_header.sv"

module uarch_raw_cam_core #(
  parameter integer RAW_ENTRIES = 24,
  parameter integer PA_W        = 12,
  parameter integer PC_W        = 10
) (
  input  wire                         clk,
  input  wire                         reset_i,

  // Retire / Branch-Flush Sweep Clear Mask
  input  wire [RAW_ENTRIES-1:0]       clear_mask_i,

  // Cross-Boundary Commit Grant Feedback from Parent (`~ext_ld_stall_i & (ld0_accept_o | ld1_accept_o)`)
  input  wire                         ld_fire_grant_i,

  // Dual-Pipe Speculative Executed Load Registration (d4: ld0 is older than ld1)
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

  // Unreset Static Physical-Page Tag & LPT-PC Arrays from Parent
  input  wire [RAW_ENTRIES*PA_W-1:0]  raw_pa_flat_i,
  input  wire [RAW_ENTRIES*PC_W-1:0]  raw_pc_flat_i,

  // Resident Valid State Vectors back to Parent Monitors
  output wire [RAW_ENTRIES-1:0]       raw_surviving_valid_o,
  output wire [RAW_ENTRIES-1:0]       raw_valid_q_o,

  // Dual-Pipe Older Store Reverse-CAM Probe (a2: st0 is older than st1)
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

  // Registered LPT Offending-Load PC Training Output (a3: 1 cycle after a2 hazard)
  output wire                         lpt_train_vld_a3_o,
  output wire [PC_W-1:0]              lpt_train_pc_a3_o
);

  // TODO: Replace the skeleton default tie-offs below with your synthesizable
  // `uarch_raw_cam_core` implementation after completing Stage-1
  // `public/candidate_spec.md` and `public/arch_plan.json`.
  assign ld0_accept_o          = 1'b0;
  assign ld0_slot_oh_o         = {RAW_ENTRIES{1'b0}};
  assign ld1_accept_o          = 1'b0;
  assign ld1_slot_oh_o         = {RAW_ENTRIES{1'b0}};
  assign raw_surviving_valid_o = {RAW_ENTRIES{1'b0}};
  assign raw_valid_q_o         = {RAW_ENTRIES{1'b0}};
  assign st0_raw_hazard_o      = 1'b0;
  assign st0_hazard_mask_o     = {RAW_ENTRIES{1'b0}};
  assign st1_raw_hazard_o      = 1'b0;
  assign st1_hazard_mask_o     = {RAW_ENTRIES{1'b0}};
  assign lpt_train_vld_a3_o    = 1'b0;
  assign lpt_train_pc_a3_o     = {PC_W{1'b0}};

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
