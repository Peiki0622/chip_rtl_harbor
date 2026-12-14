`timescale 1ns/1ps

//-----------------------------------------------------------------------------
// Four-State (0/1/X/Z) Uninitialized `uarch_dff` RAW Tag Array X-Isolation
// & True Clockless (`clk == 0`) Asynchronous Reset Testbench.
// Note: During `reset_i == 1`, `st_alloc_can_accept_o` may legally be 0 or 1
// (must be non-X); once `reset_i` deasserts to 0, cleared state & recovery
// (`raw_valid_mon_o == 0`, `st_alloc_can_accept_o == 1`) are strictly verified.
// Compile with: `iverilog -g2012 -DVAL_SENSITIZE ...`
//-----------------------------------------------------------------------------

module tb_stid_wrap_four_state #(
  parameter integer SB_SIZE     = 12,
  parameter integer RAW_ENTRIES = 8,
  parameter integer TAG_W       = 16,
  parameter integer IDX_W       = (SB_SIZE <= 2) ? 1 : $clog2(SB_SIZE)
);

  reg                    clk                       = 1'b0;
  reg                    reset_i                   = 1'b0;
  reg                    st0_req_vld_i             = 1'b0;
  reg                    st1_req_vld_i             = 1'b0;
  reg                    ext_st_stall_i            = 1'b0;
  reg  [1:0]             st_commit_cnt_i           = 2'd0;
  reg                    ld_exec_vld_i             = 1'b0;
  reg  [TAG_W-1:0]       ld_exec_tag_i             = {TAG_W{1'b0}};
  reg                    agu0_vld_i                = 1'b0;
  reg  [IDX_W-1:0]       agu0_phys_idx_i           = {IDX_W{1'b0}};
  reg  [TAG_W-1:0]       agu0_tag_i                = {TAG_W{1'b0}};
  reg                    agu1_vld_i                = 1'b0;
  reg  [IDX_W-1:0]       agu1_phys_idx_i           = {IDX_W{1'b0}};
  reg  [TAG_W-1:0]       agu1_tag_i                = {TAG_W{1'b0}};
  reg                    br_flush_vld_i            = 1'b0;
  reg  [IDX_W:0]         br_keep_uncommitted_cnt_i = {(IDX_W+1){1'b0}};

  wire                   st_fire_grant_o;
  wire                   st_alloc_can_accept_o;
  wire [IDX_W-1:0]       st0_phys_idx_o;
  wire [IDX_W-1:0]       st1_phys_idx_o;
  wire [1:0]             st_l1d_done_cnt_o;
  wire                   ld_raw_accept_o;
  wire [RAW_ENTRIES-1:0] ld_raw_slot_oh_o;
  wire [RAW_ENTRIES-1:0] raw_valid_mon_o;
  wire                   agu0_raw_hazard_o;
  wire [RAW_ENTRIES-1:0] agu0_hazard_mask_o;
  wire                   agu1_raw_hazard_o;
  wire [RAW_ENTRIES-1:0] agu1_hazard_mask_o;
  wire                   err_stid_oob_o;
  wire                   err_slot_collision_o;
  wire                   err_capacity_violation_o;

  uarch_stid_wrap_parent #(
    .SB_SIZE     (SB_SIZE),
    .RAW_ENTRIES (RAW_ENTRIES),
    .TAG_W       (TAG_W)
  ) dut (
    .clk                       (clk),
    .reset_i                   (reset_i),
    .st0_req_vld_i             (st0_req_vld_i),
    .st1_req_vld_i             (st1_req_vld_i),
    .ext_st_stall_i            (ext_st_stall_i),
    .st_fire_grant_o           (st_fire_grant_o),
    .st_alloc_can_accept_o     (st_alloc_can_accept_o),
    .st0_phys_idx_o            (st0_phys_idx_o),
    .st1_phys_idx_o            (st1_phys_idx_o),
    .st_commit_cnt_i           (st_commit_cnt_i),
    .st_l1d_done_cnt_o         (st_l1d_done_cnt_o),
    .ld_exec_vld_i             (ld_exec_vld_i),
    .ld_exec_tag_i             (ld_exec_tag_i),
    .ld_raw_accept_o           (ld_raw_accept_o),
    .ld_raw_slot_oh_o          (ld_raw_slot_oh_o),
    .raw_valid_mon_o           (raw_valid_mon_o),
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
    .br_keep_uncommitted_cnt_i (br_keep_uncommitted_cnt_i),
    .err_stid_oob_o            (err_stid_oob_o),
    .err_slot_collision_o      (err_slot_collision_o),
    .err_capacity_violation_o  (err_capacity_violation_o)
  );

  wire [2*IDX_W + 4*RAW_ENTRIES + 10 : 0] obs_bus = {
    st_fire_grant_o,
    st_alloc_can_accept_o,
    st0_phys_idx_o,
    st1_phys_idx_o,
    st_l1d_done_cnt_o,
    ld_raw_accept_o,
    ld_raw_slot_oh_o,
    raw_valid_mon_o,
    agu0_raw_hazard_o,
    agu0_hazard_mask_o,
    agu1_raw_hazard_o,
    agu1_hazard_mask_o,
    err_stid_oob_o,
    err_slot_collision_o,
    err_capacity_violation_o
  };

  wire any_err_high = (err_stid_oob_o           !== 1'b0) ||
                      (err_slot_collision_o     !== 1'b0) ||
                      (err_capacity_violation_o !== 1'b0);

  task automatic check_no_x_or_err(input [127:0] tag);
    begin
      if ((^obs_bus === 1'bx) || any_err_high) begin
        $display("FAIL_FOUR_STATE [SB=%0d RAW=%0d %0s]: X-leak or protocol alarm! obs=%b err={%b,%b,%b}",
                 SB_SIZE, RAW_ENTRIES, tag, obs_bus,
                 err_stid_oob_o, err_slot_collision_o, err_capacity_violation_o);
        $finish_and_return(1);
      end
    end
  endtask

  task automatic tick;
    begin
      #1;
      check_no_x_or_err("pre_clk");
      #4 clk = 1'b1;
      #5 clk = 1'b0;
      #1;
      check_no_x_or_err("post_clk");
    end
  endtask

  reg [IDX_W-1:0] st_a_idx;
  reg [IDX_W-1:0] st_b_idx;
  reg [IDX_W-1:0] st_c_idx;
  integer k;

  initial begin
    // 1. True clockless asynchronous reset while clk == 0
    //    During reset_i == 1, st_alloc_can_accept_o may be 0 or 1 (non-X);
    //    after reset_i returns to 0, verify zeroed valid state & ready recovery.
    #2 reset_i = 1'b1;
    #1;
    check_no_x_or_err("during_init_rst");
    if ((st_alloc_can_accept_o !== 1'b0) && (st_alloc_can_accept_o !== 1'b1)) begin
      $display("FAIL_FOUR_STATE [SB=%0d]: st_alloc_can_accept_o is X/Z during reset_i=1", SB_SIZE);
      $finish_and_return(1);
    end
    #1 reset_i = 1'b0;
    #1;
    check_no_x_or_err("init_async_rst");
    if ((raw_valid_mon_o !== {RAW_ENTRIES{1'b0}}) || (st_alloc_can_accept_o !== 1'b1) ||
        (agu0_raw_hazard_o !== 1'b0) || (agu1_raw_hazard_o !== 1'b0)) begin
      $display("FAIL_FOUR_STATE [SB=%0d]: non-reset control outputs after initial clockless async reset", SB_SIZE);
      $finish_and_return(1);
    end

    // 2. Dispatch two older stores (St_A, St_B)
    st0_req_vld_i = 1'b1;
    st1_req_vld_i = 1'b1;
    #1;
    check_no_x_or_err("alloc_ab_comb");
    st_a_idx = st0_phys_idx_o;
    st_b_idx = st1_phys_idx_o;
    if ((st_fire_grant_o !== 1'b1) || (st_a_idx == st_b_idx)) begin
      $display("FAIL_FOUR_STATE [SB=%0d]: dual store dispatch failed at empty reset state", SB_SIZE);
      $finish_and_return(1);
    end
    tick();
    st0_req_vld_i = 1'b0;
    st1_req_vld_i = 1'b0;

    // 3. Register ONLY ONE speculative Load into RAW table; remaining (RAW_ENTRIES-1) unreset
    //    `uarch_dff` tag slots remain pure 16'hxxxx.
    //    In the same cycle, dispatch younger St_C (`ld_exec` is older than same-cycle `st0_req`).
    ld_exec_vld_i = 1'b1;
    ld_exec_tag_i = 16'hA55A;
    st0_req_vld_i = 1'b1;
    #1;
    check_no_x_or_err("ld_and_stc_comb");
    st_c_idx = st0_phys_idx_o;
    if (ld_raw_accept_o !== 1'b1) begin
      $display("FAIL_FOUR_STATE [SB=%0d]: expected ld_raw_accept_o == 1 on empty RAW table", SB_SIZE);
      $finish_and_return(1);
    end
    tick();
    ld_exec_vld_i = 1'b0;
    ld_exec_tag_i = 16'h0000;
    st0_req_vld_i = 1'b0;

    // 4. Query AGU0 with older St_A (matching tag -> MUST hit without X from uninitialized slots)
    //    and AGU1 with younger St_C (matching tag -> MUST NOT hit and MUST NOT leak X)
    agu0_vld_i      = 1'b1;
    agu0_phys_idx_i = st_a_idx;
    agu0_tag_i      = 16'hA55A;
    agu1_vld_i      = 1'b1;
    agu1_phys_idx_i = st_c_idx;
    agu1_tag_i      = 16'hA55A;
    #1;
    check_no_x_or_err("agu_query_match");
    if ((agu0_raw_hazard_o !== 1'b1) || (agu1_raw_hazard_o !== 1'b0)) begin
      $display("FAIL_FOUR_STATE [SB=%0d]: expected agu0_haz=1 (older St_A), agu1_haz=0 (younger St_C), got {%b,%b}",
               SB_SIZE, agu0_raw_hazard_o, agu1_raw_hazard_o);
      $finish_and_return(1);
    end

    // Also query non-matching tag while (RAW_ENTRIES-1) slots hold 16'hxxxx
    agu0_tag_i = 16'hDEAD;
    #1;
    check_no_x_or_err("agu_query_miss");
    if (agu0_raw_hazard_o !== 1'b0) begin
      $display("FAIL_FOUR_STATE [SB=%0d]: expected agu0_haz=0 on tag miss, got %b", SB_SIZE, agu0_raw_hazard_o);
      $finish_and_return(1);
    end
    tick();
    agu0_vld_i = 1'b0;
    agu1_vld_i = 1'b0;

    // 5. Commit older St_A & St_B and step 4-stage post-commit RMW pipeline until RAW entry drains
    st_commit_cnt_i = 2'd2;
    tick();
    st_commit_cnt_i = 2'd0;
    for (k = 0; k < 5; k = k + 1) begin
      tick();
    end
    if (raw_valid_mon_o !== {RAW_ENTRIES{1'b0}}) begin
      $display("FAIL_FOUR_STATE [SB=%0d]: expected RAW entry to sweep clear after 4-stage RMW drain, valid=%b",
               SB_SIZE, raw_valid_mon_o);
      $finish_and_return(1);
    end

    // 6. Put tracker into active non-zero state (valid RAW entry + non-zero alloc_idx),
    //    then test TRUE clockless asynchronous reset while `clk == 0`
    ld_exec_vld_i = 1'b1;
    ld_exec_tag_i = 16'hCAFE;
    st0_req_vld_i = 1'b1;
    tick();
    ld_exec_vld_i = 1'b0;
    st0_req_vld_i = 1'b0;
    #1;
    if (raw_valid_mon_o === {RAW_ENTRIES{1'b0}}) begin
      $display("FAIL_FOUR_STATE [SB=%0d]: expected non-zero raw_valid_mon_o prior to clockless async-reset test", SB_SIZE);
      $finish_and_return(1);
    end

    // Assert reset_i while clk remains strictly 0 (allows st_alloc_can_accept_o == 0 or 1 while reset_i == 1)
    #2 reset_i = 1'b1;
    #1;
    check_no_x_or_err("active_clockless_rst");
    if (raw_valid_mon_o !== {RAW_ENTRIES{1'b0}}) begin
      $display("FAIL_FOUR_STATE [SB=%0d]: synchronous-only reset detected! raw_valid_mon_o=%b did not clear with clk=0",
               SB_SIZE, raw_valid_mon_o);
      $finish_and_return(1);
    end

    // Deassert reset_i and verify clean zero state & normal dispatch recovery
    #2 reset_i = 1'b0;
    #1;
    check_no_x_or_err("post_clockless_rst");
    if ((raw_valid_mon_o !== {RAW_ENTRIES{1'b0}}) || (st_alloc_can_accept_o !== 1'b1) ||
        (agu0_raw_hazard_o !== 1'b0) || (agu1_raw_hazard_o !== 1'b0)) begin
      $display("FAIL_FOUR_STATE [SB=%0d]: failed state clear or ready recovery after reset_i deassertion", SB_SIZE);
      $finish_and_return(1);
    end

    st0_req_vld_i = 1'b1;
    ld_exec_vld_i = 1'b1;
    ld_exec_tag_i = 16'h1234;
    #1;
    check_no_x_or_err("post_rst_recover_comb");
    if ((st_fire_grant_o !== 1'b1) || (st0_phys_idx_o !== {IDX_W{1'b0}}) || (ld_raw_accept_o !== 1'b1)) begin
      $display("FAIL_FOUR_STATE [SB=%0d]: failed normal store/load allocation recovery after async reset", SB_SIZE);
      $finish_and_return(1);
    end
    tick();
    st0_req_vld_i = 1'b0;
    ld_exec_vld_i = 1'b0;

    $display("PASS_FOUR_STATE [SB_SIZE=%0d RAW_ENTRIES=%0d]: 4-state X-isolation & clockless async-reset checks passed.",
             SB_SIZE, RAW_ENTRIES);
    $finish(0);
  end

endmodule
