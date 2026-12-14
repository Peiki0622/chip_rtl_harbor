`timescale 1ns/1ps

//-----------------------------------------------------------------------------
// Upgraded V2 Four-State (0/1/X/Z) Uninitialized Unreset `uarch_dff`
// (`pa_page` & `pc_idx`) X-Isolation & Asynchronous Reset Testbench.
//
// Reset Policy (V2):
//   - While `reset_i == 1`, ready/accept outputs (`ld*_accept_o`, `ld_fire_grant_o`)
//     are permitted to be either `0` or `1` (neither polarity is treated as an
//     error during reset assertion).
//   - After `reset_i` deasserts (`1 -> 0`), verifies deterministic clearing of
//     `raw_valid_mon_o`, `lpt_train_vld_a3_o`, `lpt_train_pc_a3_o`, and normal
//     post-reset recovery.
// Compile with: `iverilog -g2012 -DVAL_SENSITIZE ...`
//-----------------------------------------------------------------------------

module tb_raw_cam_four_state #(
  parameter integer RAW_ENTRIES = 24,
  parameter integer PA_W        = 12,
  parameter integer PC_W        = 10
);

  reg                    clk               = 1'b0;
  reg                    reset_i           = 1'b0;
  reg  [RAW_ENTRIES-1:0] clear_mask_i      = {RAW_ENTRIES{1'b0}};
  reg                    ext_ld_stall_i    = 1'b0;

  reg                    ld0_req_vld_i     = 1'b0;
  reg  [PA_W-1:0]        ld0_pa_page_i     = {PA_W{1'b0}};
  reg  [11:0]            ld0_page_off_i    = 12'd0;
  reg  [4:0]             ld0_size_i        = 5'd1;
  reg  [PC_W-1:0]        ld0_pc_idx_i      = {PC_W{1'b0}};

  reg                    ld1_req_vld_i     = 1'b0;
  reg  [PA_W-1:0]        ld1_pa_page_i     = {PA_W{1'b0}};
  reg  [11:0]            ld1_page_off_i    = 12'd0;
  reg  [4:0]             ld1_size_i        = 5'd1;
  reg  [PC_W-1:0]        ld1_pc_idx_i      = {PC_W{1'b0}};

  reg                    st0_vld_i         = 1'b0;
  reg  [PA_W-1:0]        st0_pa_page_i     = {PA_W{1'b0}};
  reg  [11:0]            st0_page_off_i    = 12'd0;
  reg  [4:0]             st0_size_i        = 5'd1;
  reg                    st0_page_split2_i = 1'b0;
  reg                    st0_tlb_hit_i     = 1'b0;
  reg  [RAW_ENTRIES-1:0] st0_older_mask_i  = {RAW_ENTRIES{1'b0}};

  reg                    st1_vld_i         = 1'b0;
  reg  [PA_W-1:0]        st1_pa_page_i     = {PA_W{1'b0}};
  reg  [11:0]            st1_page_off_i    = 12'd0;
  reg  [4:0]             st1_size_i        = 5'd1;
  reg                    st1_page_split2_i = 1'b0;
  reg                    st1_tlb_hit_i     = 1'b0;
  reg  [RAW_ENTRIES-1:0] st1_older_mask_i  = {RAW_ENTRIES{1'b0}};

  wire                   ld_fire_grant_o;
  wire                   ld0_accept_o;
  wire [RAW_ENTRIES-1:0] ld0_slot_oh_o;
  wire                   ld1_accept_o;
  wire [RAW_ENTRIES-1:0] ld1_slot_oh_o;
  wire [RAW_ENTRIES-1:0] raw_valid_mon_o;

  wire                   st0_raw_hazard_o;
  wire [RAW_ENTRIES-1:0] st0_hazard_mask_o;
  wire                   st1_raw_hazard_o;
  wire [RAW_ENTRIES-1:0] st1_hazard_mask_o;

  wire                   lpt_train_vld_a3_o;
  wire [PC_W-1:0]        lpt_train_pc_a3_o;

  wire                   err_multihot_or_ghost_o;
  wire                   err_slot_collision_o;
  wire                   err_prio_violation_o;

  uarch_raw_cam_parent #(
    .RAW_ENTRIES (RAW_ENTRIES),
    .PA_W        (PA_W),
    .PC_W        (PC_W)
  ) dut (
    .clk                     (clk),
    .reset_i                 (reset_i),
    .clear_mask_i            (clear_mask_i),
    .ext_ld_stall_i          (ext_ld_stall_i),
    .ld_fire_grant_o         (ld_fire_grant_o),

    .ld0_req_vld_i           (ld0_req_vld_i),
    .ld0_pa_page_i           (ld0_pa_page_i),
    .ld0_page_off_i          (ld0_page_off_i),
    .ld0_size_i              (ld0_size_i),
    .ld0_pc_idx_i            (ld0_pc_idx_i),
    .ld0_accept_o            (ld0_accept_o),
    .ld0_slot_oh_o           (ld0_slot_oh_o),

    .ld1_req_vld_i           (ld1_req_vld_i),
    .ld1_pa_page_i           (ld1_pa_page_i),
    .ld1_page_off_i          (ld1_page_off_i),
    .ld1_size_i              (ld1_size_i),
    .ld1_pc_idx_i            (ld1_pc_idx_i),
    .ld1_accept_o            (ld1_accept_o),
    .ld1_slot_oh_o           (ld1_slot_oh_o),

    .raw_valid_mon_o         (raw_valid_mon_o),

    .st0_vld_i               (st0_vld_i),
    .st0_pa_page_i           (st0_pa_page_i),
    .st0_page_off_i          (st0_page_off_i),
    .st0_size_i              (st0_size_i),
    .st0_page_split2_i       (st0_page_split2_i),
    .st0_tlb_hit_i           (st0_tlb_hit_i),
    .st0_older_mask_i        (st0_older_mask_i),
    .st0_raw_hazard_o        (st0_raw_hazard_o),
    .st0_hazard_mask_o       (st0_hazard_mask_o),

    .st1_vld_i               (st1_vld_i),
    .st1_pa_page_i           (st1_pa_page_i),
    .st1_page_off_i          (st1_page_off_i),
    .st1_size_i              (st1_size_i),
    .st1_page_split2_i       (st1_page_split2_i),
    .st1_tlb_hit_i           (st1_tlb_hit_i),
    .st1_older_mask_i        (st1_older_mask_i),
    .st1_raw_hazard_o        (st1_raw_hazard_o),
    .st1_hazard_mask_o       (st1_hazard_mask_o),

    .lpt_train_vld_a3_o      (lpt_train_vld_a3_o),
    .lpt_train_pc_a3_o       (lpt_train_pc_a3_o),

    .err_multihot_or_ghost_o (err_multihot_or_ghost_o),
    .err_slot_collision_o    (err_slot_collision_o),
    .err_prio_violation_o    (err_prio_violation_o)
  );

  wire [5*RAW_ENTRIES + PC_W + 8 : 0] obs_bus = {
    ld_fire_grant_o,
    ld0_accept_o,
    ld0_slot_oh_o,
    ld1_accept_o,
    ld1_slot_oh_o,
    raw_valid_mon_o,
    st0_raw_hazard_o,
    st0_hazard_mask_o,
    st1_raw_hazard_o,
    st1_hazard_mask_o,
    lpt_train_vld_a3_o,
    lpt_train_pc_a3_o,
    err_multihot_or_ghost_o,
    err_slot_collision_o,
    err_prio_violation_o
  };

  wire any_err_high = (err_multihot_or_ghost_o !== 1'b0) ||
                      (err_slot_collision_o    !== 1'b0) ||
                      (err_prio_violation_o    !== 1'b0);

  task automatic check_no_x_or_err(input [127:0] tag);
    begin
      if (reset_i === 1'b0) begin
        if ((^obs_bus === 1'bx) || any_err_high) begin
          $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d %0s]: X-leak or protocol alarm: vld=%b lpt={%b,%h} st_haz={%b,%b} err={%b,%b,%b}",
                   RAW_ENTRIES, tag, raw_valid_mon_o,
                   lpt_train_vld_a3_o, lpt_train_pc_a3_o,
                   st0_raw_hazard_o, st1_raw_hazard_o,
                   err_multihot_or_ghost_o, err_slot_collision_o, err_prio_violation_o);
          $finish_and_return(1);
        end
      end else begin
        // During `reset_i == 1`, `ld*_accept_o` / `ld_fire_grant_o` may legally be 0 or 1
        if ((ld0_accept_o !== 1'b0 && ld0_accept_o !== 1'b1) ||
            (ld1_accept_o !== 1'b0 && ld1_accept_o !== 1'b1)) begin
          $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d %0s]: X/Z on accept outputs during reset_i=1: acc0=%b acc1=%b",
                   RAW_ENTRIES, tag, ld0_accept_o, ld1_accept_o);
          $finish_and_return(1);
        end
      end
    end
  endtask

  task automatic tick(input [127:0] tag);
    begin
      #1;
      check_no_x_or_err(tag);
      #4 clk = 1'b1;
      #5 clk = 1'b0;
      #1;
      check_no_x_or_err(tag);
    end
  endtask

  task automatic clear_inputs;
    begin
      clear_mask_i      = {RAW_ENTRIES{1'b0}};
      ext_ld_stall_i    = 1'b0;
      ld0_req_vld_i     = 1'b0;
      ld0_pa_page_i     = {PA_W{1'b0}};
      ld0_page_off_i    = 12'd0;
      ld0_size_i        = 5'd1;
      ld0_pc_idx_i      = {PC_W{1'b0}};
      ld1_req_vld_i     = 1'b0;
      ld1_pa_page_i     = {PA_W{1'b0}};
      ld1_page_off_i    = 12'd0;
      ld1_size_i        = 5'd1;
      ld1_pc_idx_i      = {PC_W{1'b0}};
      st0_vld_i         = 1'b0;
      st0_pa_page_i     = {PA_W{1'b0}};
      st0_page_off_i    = 12'd0;
      st0_size_i        = 5'd1;
      st0_page_split2_i = 1'b0;
      st0_tlb_hit_i     = 1'b0;
      st0_older_mask_i  = {RAW_ENTRIES{1'b0}};
      st1_vld_i         = 1'b0;
      st1_pa_page_i     = {PA_W{1'b0}};
      st1_page_off_i    = 12'd0;
      st1_size_i        = 5'd1;
      st1_page_split2_i = 1'b0;
      st1_tlb_hit_i     = 1'b0;
      st1_older_mask_i  = {RAW_ENTRIES{1'b0}};
    end
  endtask

  reg [RAW_ENTRIES-1:0] saved_slot0_oh;
  reg [RAW_ENTRIES-1:0] recov_slot_oh;

  initial begin
    clear_inputs();

    // 1. True clockless asynchronous reset while `clk == 0`.
    //    All `RAW_ENTRIES` parent `pa_page` & `pc_idx` `uarch_dff`s hold `'bx`.
    //    While `reset_i == 1`, `ld0_accept_o` may be 0 or 1.
    #2;
    reset_i       = 1'b1;
    ld0_req_vld_i = 1'b1;
    #1;
    check_no_x_or_err("during_async_rst");
    ld0_req_vld_i = 1'b0;
    #1;
    reset_i       = 1'b0;
    #1;
    check_no_x_or_err("init_async_rst");
    if ((raw_valid_mon_o !== {RAW_ENTRIES{1'b0}}) ||
        (lpt_train_vld_a3_o !== 1'b0) ||
        (lpt_train_pc_a3_o !== {PC_W{1'b0}})) begin
      $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d]: Async reset failed to clear state while clk==0", RAW_ENTRIES);
      $finish_and_return(1);
    end

    // 2. Allocate ONLY 1 cross-cacheline Load (`ld0` at off=60, size=8 -> bytes 60..67),
    //    leaving the remaining `RAW_ENTRIES - 1` empty slots uninitialized `'bx`.
    ld0_req_vld_i  = 1'b1;
    ld0_pa_page_i  = 12'h1A5;
    ld0_page_off_i = 12'd60;
    ld0_size_i     = 5'd8;
    ld0_pc_idx_i   = 10'h231;
    #1;
    if (ld0_accept_o !== 1'b1) begin
      $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d]: ld0 not accepted into empty table", RAW_ENTRIES);
      $finish_and_return(1);
    end
    saved_slot0_oh = ld0_slot_oh_o;
    tick("alloc_ld0");
    clear_inputs();

    // 3. Probe BOTH `st0` & `st1` with `older_mask = ALL_ONES` across `RAW_ENTRIES - 1`
    //    uninitialized `'bx` slots, on a non-matching PA / offset.
    st0_vld_i        = 1'b1;
    st0_pa_page_i    = 12'h3FF;
    st0_page_off_i   = 12'd60;
    st0_size_i       = 5'd8;
    st0_tlb_hit_i    = 1'b1;
    st0_older_mask_i = {RAW_ENTRIES{1'b1}};

    st1_vld_i        = 1'b1;
    st1_pa_page_i    = 12'h1A5;
    st1_page_off_i   = 12'd128;
    st1_size_i       = 5'd8;
    st1_tlb_hit_i    = 1'b1;
    st1_older_mask_i = {RAW_ENTRIES{1'b1}};
    #1;
    check_no_x_or_err("probe_miss_with_x_slots");
    if ((st0_raw_hazard_o !== 1'b0) || (st1_raw_hazard_o !== 1'b0)) begin
      $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d]: False hazard on non-matching stores", RAW_ENTRIES);
      $finish_and_return(1);
    end
    tick("probe_miss_clk");
    clear_inputs();
    #1;
    if ((lpt_train_vld_a3_o !== 1'b0) || (lpt_train_pc_a3_o !== 10'd0)) begin
      $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d]: Non-zero or X LPT output after miss", RAW_ENTRIES);
      $finish_and_return(1);
    end

    // 4. Probe `st0` hitting resident Load (`pa=0x1A5, off=60, size=4`) while `RAW_ENTRIES - 1`
    //    slots remain uninitialized `'bx` and `st0_older_mask_i = ALL_ONES`.
    st0_vld_i        = 1'b1;
    st0_pa_page_i    = 12'h1A5;
    st0_page_off_i   = 12'd60;
    st0_size_i       = 5'd4;
    st0_tlb_hit_i    = 1'b1;
    st0_older_mask_i = {RAW_ENTRIES{1'b1}};
    #1;
    check_no_x_or_err("probe_hit_with_x_slots");
    if ((st0_raw_hazard_o !== 1'b1) || (st0_hazard_mask_o !== saved_slot0_oh)) begin
      $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d]: Expected st0 hazard on slot0", RAW_ENTRIES);
      $finish_and_return(1);
    end
    tick("probe_hit_clk");
    clear_inputs();
    #1;
    check_no_x_or_err("lpt_a3_after_hit");
    if ((lpt_train_vld_a3_o !== 1'b1) || (lpt_train_pc_a3_o !== 10'h231)) begin
      $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d]: Expected LPT PC 0x231, got vld=%b pc=%h",
               RAW_ENTRIES, lpt_train_vld_a3_o, lpt_train_pc_a3_o);
      $finish_and_return(1);
    end

    // 5. Next idle cycle must cleanly return `lpt_train_vld_a3_o == 0` and `lpt_train_pc_a3_o == 0`
    tick("idle_after_lpt");
    if ((lpt_train_vld_a3_o !== 1'b0) || (lpt_train_pc_a3_o !== 10'd0)) begin
      $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d]: LPT output did not clear to 0 on idle cycle", RAW_ENTRIES);
      $finish_and_return(1);
    end

    // 6. Test `ext_ld_stall_i == 1` concurrent with `clear_mask_i`: clear MUST take effect
    //    while stalled new Load MUST NOT commit.
    clear_mask_i   = saved_slot0_oh;
    ext_ld_stall_i = 1'b1;
    ld0_req_vld_i  = 1'b1;
    ld0_pa_page_i  = 12'h222;
    ld0_page_off_i = 12'd16;
    ld0_size_i     = 5'd4;
    ld0_pc_idx_i   = 10'h111;
    tick("stall_plus_clear");
    clear_inputs();
    #1;
    if (raw_valid_mon_o !== {RAW_ENTRIES{1'b0}}) begin
      $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d]: Stall failed to block new Load or clear_mask failed", RAW_ENTRIES);
      $finish_and_return(1);
    end

    // 7. Mid-run reset assertion (allowing `ld0_accept_o` = 0 or 1 while `reset_i == 1`),
    //    followed by reset release, state-zero verification, and post-reset recovery.
    ld0_req_vld_i  = 1'b1;
    ld0_pa_page_i  = 12'h2A0;
    ld0_page_off_i = 12'd32;
    ld0_size_i     = 5'd8;
    ld0_pc_idx_i   = 10'h144;
    tick("pre_mid_rst_alloc");
    clear_inputs();

    reset_i        = 1'b1;
    ld0_req_vld_i  = 1'b1;
    ld0_pa_page_i  = 12'h2B0;
    ld0_page_off_i = 12'd96;
    ld0_size_i     = 5'd8;
    ld0_pc_idx_i   = 10'h155;
    tick("mid_rst_active");
    clear_inputs();
    reset_i        = 1'b0;
    #1;
    check_no_x_or_err("post_mid_rst_release");
    if ((raw_valid_mon_o !== {RAW_ENTRIES{1'b0}}) ||
        (lpt_train_vld_a3_o !== 1'b0) ||
        (lpt_train_pc_a3_o !== {PC_W{1'b0}})) begin
      $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d]: Mid-run reset failed to clear resident state", RAW_ENTRIES);
      $finish_and_return(1);
    end

    ld0_req_vld_i  = 1'b1;
    ld0_pa_page_i  = 12'h2C0;
    ld0_page_off_i = 12'd128;
    ld0_size_i     = 5'd8;
    ld0_pc_idx_i   = 10'h188;
    #1;
    if (ld0_accept_o !== 1'b1) begin
      $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d]: Post-reset recovery allocation failed", RAW_ENTRIES);
      $finish_and_return(1);
    end
    recov_slot_oh = ld0_slot_oh_o;
    tick("post_mid_rst_recover");
    clear_inputs();
    #1;
    if (raw_valid_mon_o !== recov_slot_oh) begin
      $display("FAIL_FOUR_STATE [RAW_ENTRIES=%0d]: Post-reset valid_mon mismatch", RAW_ENTRIES);
      $finish_and_return(1);
    end

    $display("PASS_FOUR_STATE [RAW_ENTRIES=%0d]", RAW_ENTRIES);
    $finish;
  end

endmodule
