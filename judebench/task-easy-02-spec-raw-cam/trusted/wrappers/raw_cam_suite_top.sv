//-----------------------------------------------------------------------------
// Dual-Scale Verification Wrapper: `RAWCAMSuite` (`raw_cam_suite_top.sv`)
// Instantiates:
//   - `u_c12`: `RAW_ENTRIES=12, PA_W=12, PC_W=10` (`c12_*`)
//   - `u_c24`: `RAW_ENTRIES=24, PA_W=12, PC_W=10` (`c24_*`)
// All top-level pins are <= 24 bits wide (<= 64-bit Picker limit) for
// Picker (`--sname RAWCAMSuite` -> `DUTRAWCAMSuite`) + Verilator verification.
//-----------------------------------------------------------------------------

module RAWCAMSuite (
  input  wire        clk,
  input  wire        reset_i,

  //---------------------------------------------------------------------------
  // Instance 1: `u_c12` (`RAW_ENTRIES=12, PA_W=12, PC_W=10`)
  //---------------------------------------------------------------------------
  input  wire [11:0] c12_clear_mask_i,
  input  wire        c12_ext_ld_stall_i,
  output wire        c12_ld_fire_grant_o,

  input  wire        c12_ld0_req_vld_i,
  input  wire [11:0] c12_ld0_pa_page_i,
  input  wire [11:0] c12_ld0_page_off_i,
  input  wire [4:0]  c12_ld0_size_i,
  input  wire [9:0]  c12_ld0_pc_idx_i,
  output wire        c12_ld0_accept_o,
  output wire [11:0] c12_ld0_slot_oh_o,

  input  wire        c12_ld1_req_vld_i,
  input  wire [11:0] c12_ld1_pa_page_i,
  input  wire [11:0] c12_ld1_page_off_i,
  input  wire [4:0]  c12_ld1_size_i,
  input  wire [9:0]  c12_ld1_pc_idx_i,
  output wire        c12_ld1_accept_o,
  output wire [11:0] c12_ld1_slot_oh_o,

  output wire [11:0] c12_raw_valid_mon_o,

  input  wire        c12_st0_vld_i,
  input  wire [11:0] c12_st0_pa_page_i,
  input  wire [11:0] c12_st0_page_off_i,
  input  wire [4:0]  c12_st0_size_i,
  input  wire        c12_st0_page_split2_i,
  input  wire        c12_st0_tlb_hit_i,
  input  wire [11:0] c12_st0_older_mask_i,
  output wire        c12_st0_raw_hazard_o,
  output wire [11:0] c12_st0_hazard_mask_o,

  input  wire        c12_st1_vld_i,
  input  wire [11:0] c12_st1_pa_page_i,
  input  wire [11:0] c12_st1_page_off_i,
  input  wire [4:0]  c12_st1_size_i,
  input  wire        c12_st1_page_split2_i,
  input  wire        c12_st1_tlb_hit_i,
  input  wire [11:0] c12_st1_older_mask_i,
  output wire        c12_st1_raw_hazard_o,
  output wire [11:0] c12_st1_hazard_mask_o,

  output wire        c12_lpt_train_vld_a3_o,
  output wire [9:0]  c12_lpt_train_pc_a3_o,

  output wire        c12_err_multihot_or_ghost_o,
  output wire        c12_err_slot_collision_o,
  output wire        c12_err_prio_violation_o,

  //---------------------------------------------------------------------------
  // Instance 2: `u_c24` (`RAW_ENTRIES=24, PA_W=12, PC_W=10`)
  //---------------------------------------------------------------------------
  input  wire [23:0] c24_clear_mask_i,
  input  wire        c24_ext_ld_stall_i,
  output wire        c24_ld_fire_grant_o,

  input  wire        c24_ld0_req_vld_i,
  input  wire [11:0] c24_ld0_pa_page_i,
  input  wire [11:0] c24_ld0_page_off_i,
  input  wire [4:0]  c24_ld0_size_i,
  input  wire [9:0]  c24_ld0_pc_idx_i,
  output wire        c24_ld0_accept_o,
  output wire [23:0] c24_ld0_slot_oh_o,

  input  wire        c24_ld1_req_vld_i,
  input  wire [11:0] c24_ld1_pa_page_i,
  input  wire [11:0] c24_ld1_page_off_i,
  input  wire [4:0]  c24_ld1_size_i,
  input  wire [9:0]  c24_ld1_pc_idx_i,
  output wire        c24_ld1_accept_o,
  output wire [23:0] c24_ld1_slot_oh_o,

  output wire [23:0] c24_raw_valid_mon_o,

  input  wire        c24_st0_vld_i,
  input  wire [11:0] c24_st0_pa_page_i,
  input  wire [11:0] c24_st0_page_off_i,
  input  wire [4:0]  c24_st0_size_i,
  input  wire        c24_st0_page_split2_i,
  input  wire        c24_st0_tlb_hit_i,
  input  wire [23:0] c24_st0_older_mask_i,
  output wire        c24_st0_raw_hazard_o,
  output wire [23:0] c24_st0_hazard_mask_o,

  input  wire        c24_st1_vld_i,
  input  wire [11:0] c24_st1_pa_page_i,
  input  wire [11:0] c24_st1_page_off_i,
  input  wire [4:0]  c24_st1_size_i,
  input  wire        c24_st1_page_split2_i,
  input  wire        c24_st1_tlb_hit_i,
  input  wire [23:0] c24_st1_older_mask_i,
  output wire        c24_st1_raw_hazard_o,
  output wire [23:0] c24_st1_hazard_mask_o,

  output wire        c24_lpt_train_vld_a3_o,
  output wire [9:0]  c24_lpt_train_pc_a3_o,

  output wire        c24_err_multihot_or_ghost_o,
  output wire        c24_err_slot_collision_o,
  output wire        c24_err_prio_violation_o
);

  uarch_raw_cam_parent #(
    .RAW_ENTRIES (12),
    .PA_W        (12),
    .PC_W        (10)
  ) u_c12 (
    .clk                     (clk),
    .reset_i                 (reset_i),
    .clear_mask_i            (c12_clear_mask_i),
    .ext_ld_stall_i          (c12_ext_ld_stall_i),
    .ld_fire_grant_o         (c12_ld_fire_grant_o),

    .ld0_req_vld_i           (c12_ld0_req_vld_i),
    .ld0_pa_page_i           (c12_ld0_pa_page_i),
    .ld0_page_off_i          (c12_ld0_page_off_i),
    .ld0_size_i              (c12_ld0_size_i),
    .ld0_pc_idx_i            (c12_ld0_pc_idx_i),
    .ld0_accept_o            (c12_ld0_accept_o),
    .ld0_slot_oh_o           (c12_ld0_slot_oh_o),

    .ld1_req_vld_i           (c12_ld1_req_vld_i),
    .ld1_pa_page_i           (c12_ld1_pa_page_i),
    .ld1_page_off_i          (c12_ld1_page_off_i),
    .ld1_size_i              (c12_ld1_size_i),
    .ld1_pc_idx_i            (c12_ld1_pc_idx_i),
    .ld1_accept_o            (c12_ld1_accept_o),
    .ld1_slot_oh_o           (c12_ld1_slot_oh_o),

    .raw_valid_mon_o         (c12_raw_valid_mon_o),

    .st0_vld_i               (c12_st0_vld_i),
    .st0_pa_page_i           (c12_st0_pa_page_i),
    .st0_page_off_i          (c12_st0_page_off_i),
    .st0_size_i              (c12_st0_size_i),
    .st0_page_split2_i       (c12_st0_page_split2_i),
    .st0_tlb_hit_i           (c12_st0_tlb_hit_i),
    .st0_older_mask_i        (c12_st0_older_mask_i),
    .st0_raw_hazard_o        (c12_st0_raw_hazard_o),
    .st0_hazard_mask_o       (c12_st0_hazard_mask_o),

    .st1_vld_i               (c12_st1_vld_i),
    .st1_pa_page_i           (c12_st1_pa_page_i),
    .st1_page_off_i          (c12_st1_page_off_i),
    .st1_size_i              (c12_st1_size_i),
    .st1_page_split2_i       (c12_st1_page_split2_i),
    .st1_tlb_hit_i           (c12_st1_tlb_hit_i),
    .st1_older_mask_i        (c12_st1_older_mask_i),
    .st1_raw_hazard_o        (c12_st1_raw_hazard_o),
    .st1_hazard_mask_o       (c12_st1_hazard_mask_o),

    .lpt_train_vld_a3_o      (c12_lpt_train_vld_a3_o),
    .lpt_train_pc_a3_o       (c12_lpt_train_pc_a3_o),

    .err_multihot_or_ghost_o (c12_err_multihot_or_ghost_o),
    .err_slot_collision_o    (c12_err_slot_collision_o),
    .err_prio_violation_o    (c12_err_prio_violation_o)
  );

  uarch_raw_cam_parent #(
    .RAW_ENTRIES (24),
    .PA_W        (12),
    .PC_W        (10)
  ) u_c24 (
    .clk                     (clk),
    .reset_i                 (reset_i),
    .clear_mask_i            (c24_clear_mask_i),
    .ext_ld_stall_i          (c24_ext_ld_stall_i),
    .ld_fire_grant_o         (c24_ld_fire_grant_o),

    .ld0_req_vld_i           (c24_ld0_req_vld_i),
    .ld0_pa_page_i           (c24_ld0_pa_page_i),
    .ld0_page_off_i          (c24_ld0_page_off_i),
    .ld0_size_i              (c24_ld0_size_i),
    .ld0_pc_idx_i            (c24_ld0_pc_idx_i),
    .ld0_accept_o            (c24_ld0_accept_o),
    .ld0_slot_oh_o           (c24_ld0_slot_oh_o),

    .ld1_req_vld_i           (c24_ld1_req_vld_i),
    .ld1_pa_page_i           (c24_ld1_pa_page_i),
    .ld1_page_off_i          (c24_ld1_page_off_i),
    .ld1_size_i              (c24_ld1_size_i),
    .ld1_pc_idx_i            (c24_ld1_pc_idx_i),
    .ld1_accept_o            (c24_ld1_accept_o),
    .ld1_slot_oh_o           (c24_ld1_slot_oh_o),

    .raw_valid_mon_o         (c24_raw_valid_mon_o),

    .st0_vld_i               (c24_st0_vld_i),
    .st0_pa_page_i           (c24_st0_pa_page_i),
    .st0_page_off_i          (c24_st0_page_off_i),
    .st0_size_i              (c24_st0_size_i),
    .st0_page_split2_i       (c24_st0_page_split2_i),
    .st0_tlb_hit_i           (c24_st0_tlb_hit_i),
    .st0_older_mask_i        (c24_st0_older_mask_i),
    .st0_raw_hazard_o        (c24_st0_raw_hazard_o),
    .st0_hazard_mask_o       (c24_st0_hazard_mask_o),

    .st1_vld_i               (c24_st1_vld_i),
    .st1_pa_page_i           (c24_st1_pa_page_i),
    .st1_page_off_i          (c24_st1_page_off_i),
    .st1_size_i              (c24_st1_size_i),
    .st1_page_split2_i       (c24_st1_page_split2_i),
    .st1_tlb_hit_i           (c24_st1_tlb_hit_i),
    .st1_older_mask_i        (c24_st1_older_mask_i),
    .st1_raw_hazard_o        (c24_st1_raw_hazard_o),
    .st1_hazard_mask_o       (c24_st1_hazard_mask_o),

    .lpt_train_vld_a3_o      (c24_lpt_train_vld_a3_o),
    .lpt_train_pc_a3_o       (c24_lpt_train_pc_a3_o),

    .err_multihot_or_ghost_o (c24_err_multihot_or_ghost_o),
    .err_slot_collision_o    (c24_err_slot_collision_o),
    .err_prio_violation_o    (c24_err_prio_violation_o)
  );

endmodule
