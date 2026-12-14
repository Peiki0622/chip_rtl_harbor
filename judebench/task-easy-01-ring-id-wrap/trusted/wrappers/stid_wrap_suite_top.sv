//-----------------------------------------------------------------------------
// Dual-Scale Verification Wrapper: `STIDWrapSuite` (`stid_wrap_suite_top.sv`)
// Instantiates:
//   - `u_s12`: `SB_SIZE=12, RAW_ENTRIES=8,  TAG_W=16` (`s12_*`, `IDX_W=4`)
//   - `u_s20`: `SB_SIZE=20, RAW_ENTRIES=16, TAG_W=16` (`s20_*`, `IDX_W=5`)
// for single-binary Picker (`--sname STIDWrapSuite` -> `DUTSTIDWrapSuite`)
// + Verilator multi-parameter verification.
//-----------------------------------------------------------------------------

module STIDWrapSuite (
  input  wire        clk,
  input  wire        reset_i,

  //---------------------------------------------------------------------------
  // Instance 1: `u_s12` (`SB_SIZE=12, RAW_ENTRIES=8, TAG_W=16, IDX_W=4`)
  //---------------------------------------------------------------------------
  input  wire        s12_st0_req_vld_i,
  input  wire        s12_st1_req_vld_i,
  input  wire        s12_ext_st_stall_i,
  output wire        s12_st_fire_grant_o,
  output wire        s12_st_alloc_can_accept_o,
  output wire [3:0]  s12_st0_phys_idx_o,
  output wire [3:0]  s12_st1_phys_idx_o,

  input  wire [1:0]  s12_st_commit_cnt_i,
  output wire [1:0]  s12_st_l1d_done_cnt_o,

  input  wire        s12_ld_exec_vld_i,
  input  wire [15:0] s12_ld_exec_tag_i,
  output wire        s12_ld_raw_accept_o,
  output wire [7:0]  s12_ld_raw_slot_oh_o,
  output wire [7:0]  s12_raw_valid_mon_o,

  input  wire        s12_agu0_vld_i,
  input  wire [3:0]  s12_agu0_phys_idx_i,
  input  wire [15:0] s12_agu0_tag_i,
  output wire        s12_agu0_raw_hazard_o,
  output wire [7:0]  s12_agu0_hazard_mask_o,

  input  wire        s12_agu1_vld_i,
  input  wire [3:0]  s12_agu1_phys_idx_i,
  input  wire [15:0] s12_agu1_tag_i,
  output wire        s12_agu1_raw_hazard_o,
  output wire [7:0]  s12_agu1_hazard_mask_o,

  input  wire        s12_br_flush_vld_i,
  input  wire [4:0]  s12_br_keep_uncommitted_cnt_i,

  output wire        s12_err_stid_oob_o,
  output wire        s12_err_slot_collision_o,
  output wire        s12_err_capacity_violation_o,

  //---------------------------------------------------------------------------
  // Instance 2: `u_s20` (`SB_SIZE=20, RAW_ENTRIES=16, TAG_W=16, IDX_W=5`)
  //---------------------------------------------------------------------------
  input  wire        s20_st0_req_vld_i,
  input  wire        s20_st1_req_vld_i,
  input  wire        s20_ext_st_stall_i,
  output wire        s20_st_fire_grant_o,
  output wire        s20_st_alloc_can_accept_o,
  output wire [4:0]  s20_st0_phys_idx_o,
  output wire [4:0]  s20_st1_phys_idx_o,

  input  wire [1:0]  s20_st_commit_cnt_i,
  output wire [1:0]  s20_st_l1d_done_cnt_o,

  input  wire        s20_ld_exec_vld_i,
  input  wire [15:0] s20_ld_exec_tag_i,
  output wire        s20_ld_raw_accept_o,
  output wire [15:0] s20_ld_raw_slot_oh_o,
  output wire [15:0] s20_raw_valid_mon_o,

  input  wire        s20_agu0_vld_i,
  input  wire [4:0]  s20_agu0_phys_idx_i,
  input  wire [15:0] s20_agu0_tag_i,
  output wire        s20_agu0_raw_hazard_o,
  output wire [15:0] s20_agu0_hazard_mask_o,

  input  wire        s20_agu1_vld_i,
  input  wire [4:0]  s20_agu1_phys_idx_i,
  input  wire [15:0] s20_agu1_tag_i,
  output wire        s20_agu1_raw_hazard_o,
  output wire [15:0] s20_agu1_hazard_mask_o,

  input  wire        s20_br_flush_vld_i,
  input  wire [5:0]  s20_br_keep_uncommitted_cnt_i,

  output wire        s20_err_stid_oob_o,
  output wire        s20_err_slot_collision_o,
  output wire        s20_err_capacity_violation_o
);

  uarch_stid_wrap_parent #(
    .SB_SIZE     (12),
    .RAW_ENTRIES (8),
    .TAG_W       (16)
  ) u_s12 (
    .clk                       (clk),
    .reset_i                   (reset_i),
    .st0_req_vld_i             (s12_st0_req_vld_i),
    .st1_req_vld_i             (s12_st1_req_vld_i),
    .ext_st_stall_i            (s12_ext_st_stall_i),
    .st_fire_grant_o           (s12_st_fire_grant_o),
    .st_alloc_can_accept_o     (s12_st_alloc_can_accept_o),
    .st0_phys_idx_o            (s12_st0_phys_idx_o),
    .st1_phys_idx_o            (s12_st1_phys_idx_o),
    .st_commit_cnt_i           (s12_st_commit_cnt_i),
    .st_l1d_done_cnt_o         (s12_st_l1d_done_cnt_o),
    .ld_exec_vld_i             (s12_ld_exec_vld_i),
    .ld_exec_tag_i             (s12_ld_exec_tag_i),
    .ld_raw_accept_o           (s12_ld_raw_accept_o),
    .ld_raw_slot_oh_o          (s12_ld_raw_slot_oh_o),
    .raw_valid_mon_o           (s12_raw_valid_mon_o),
    .agu0_vld_i                (s12_agu0_vld_i),
    .agu0_phys_idx_i           (s12_agu0_phys_idx_i),
    .agu0_tag_i                (s12_agu0_tag_i),
    .agu0_raw_hazard_o         (s12_agu0_raw_hazard_o),
    .agu0_hazard_mask_o        (s12_agu0_hazard_mask_o),
    .agu1_vld_i                (s12_agu1_vld_i),
    .agu1_phys_idx_i           (s12_agu1_phys_idx_i),
    .agu1_tag_i                (s12_agu1_tag_i),
    .agu1_raw_hazard_o         (s12_agu1_raw_hazard_o),
    .agu1_hazard_mask_o        (s12_agu1_hazard_mask_o),
    .br_flush_vld_i            (s12_br_flush_vld_i),
    .br_keep_uncommitted_cnt_i (s12_br_keep_uncommitted_cnt_i),
    .err_stid_oob_o            (s12_err_stid_oob_o),
    .err_slot_collision_o      (s12_err_slot_collision_o),
    .err_capacity_violation_o  (s12_err_capacity_violation_o)
  );

  uarch_stid_wrap_parent #(
    .SB_SIZE     (20),
    .RAW_ENTRIES (16),
    .TAG_W       (16)
  ) u_s20 (
    .clk                       (clk),
    .reset_i                   (reset_i),
    .st0_req_vld_i             (s20_st0_req_vld_i),
    .st1_req_vld_i             (s20_st1_req_vld_i),
    .ext_st_stall_i            (s20_ext_st_stall_i),
    .st_fire_grant_o           (s20_st_fire_grant_o),
    .st_alloc_can_accept_o     (s20_st_alloc_can_accept_o),
    .st0_phys_idx_o            (s20_st0_phys_idx_o),
    .st1_phys_idx_o            (s20_st1_phys_idx_o),
    .st_commit_cnt_i           (s20_st_commit_cnt_i),
    .st_l1d_done_cnt_o         (s20_st_l1d_done_cnt_o),
    .ld_exec_vld_i             (s20_ld_exec_vld_i),
    .ld_exec_tag_i             (s20_ld_exec_tag_i),
    .ld_raw_accept_o           (s20_ld_raw_accept_o),
    .ld_raw_slot_oh_o          (s20_ld_raw_slot_oh_o),
    .raw_valid_mon_o           (s20_raw_valid_mon_o),
    .agu0_vld_i                (s20_agu0_vld_i),
    .agu0_phys_idx_i           (s20_agu0_phys_idx_i),
    .agu0_tag_i                (s20_agu0_tag_i),
    .agu0_raw_hazard_o         (s20_agu0_raw_hazard_o),
    .agu0_hazard_mask_o        (s20_agu0_hazard_mask_o),
    .agu1_vld_i                (s20_agu1_vld_i),
    .agu1_phys_idx_i           (s20_agu1_phys_idx_i),
    .agu1_tag_i                (s20_agu1_tag_i),
    .agu1_raw_hazard_o         (s20_agu1_raw_hazard_o),
    .agu1_hazard_mask_o        (s20_agu1_hazard_mask_o),
    .br_flush_vld_i            (s20_br_flush_vld_i),
    .br_keep_uncommitted_cnt_i (s20_br_keep_uncommitted_cnt_i),
    .err_stid_oob_o            (s20_err_stid_oob_o),
    .err_slot_collision_o      (s20_err_slot_collision_o),
    .err_capacity_violation_o  (s20_err_capacity_violation_o)
  );

endmodule
