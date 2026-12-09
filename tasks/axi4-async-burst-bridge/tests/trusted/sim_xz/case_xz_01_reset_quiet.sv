`timescale 1ps/1ps

// 4-state reset quiet & runtime async reset re-assertion testbench (T01, T02).
module case_xz_01_reset_quiet #(
    parameter integer ADDR_W     = 24,
    parameter integer DATA_W     = 32,
    parameter integer ID_W       = 3,
    parameter integer FIFO_DEPTH = 8
);
    localparam integer STRB_W = DATA_W / 8;

    logic                 s_clk;
    logic                 s_rst_n;
    logic                 m_clk;
    logic                 m_rst_n;
    logic                 cfg_clk;
    logic                 cfg_rst_n;

    logic                 s_awvalid;
    wire                  s_awready;
    logic [ID_W-1:0]      s_awid;
    logic [ADDR_W-1:0]    s_awaddr;
    logic [3:0]           s_awlen;
    logic [2:0]           s_awsize;
    logic [1:0]           s_awburst;

    logic                 s_wvalid;
    wire                  s_wready;
    logic [DATA_W-1:0]    s_wdata;
    logic [STRB_W-1:0]    s_wstrb;
    logic                 s_wlast;

    wire                  s_bvalid;
    logic                 s_bready;
    wire  [ID_W-1:0]      s_bid;
    wire  [1:0]           s_bresp;

    logic                 s_arvalid;
    wire                  s_arready;
    logic [ID_W-1:0]      s_arid;
    logic [ADDR_W-1:0]    s_araddr;
    logic [3:0]           s_arlen;
    logic [2:0]           s_arsize;
    logic [1:0]           s_arburst;

    wire                  s_rvalid;
    logic                 s_rready;
    wire  [ID_W-1:0]      s_rid;
    wire  [DATA_W-1:0]    s_rdata;
    wire  [1:0]           s_rresp;
    wire                  s_rlast;

    wire                  m_awvalid;
    logic                 m_awready;
    wire  [ID_W-1:0]      m_awid;
    wire  [ADDR_W-1:0]    m_awaddr;
    wire  [3:0]           m_awlen;
    wire  [2:0]           m_awsize;
    wire  [1:0]           m_awburst;

    wire                  m_wvalid;
    logic                 m_wready;
    wire  [DATA_W-1:0]    m_wdata;
    wire  [STRB_W-1:0]    m_wstrb;
    wire                  m_wlast;

    logic                 m_bvalid;
    wire                  m_bready;
    logic [ID_W-1:0]      m_bid;
    logic [1:0]           m_bresp;

    wire                  m_arvalid;
    logic                 m_arready;
    wire  [ID_W-1:0]      m_arid;
    wire  [ADDR_W-1:0]    m_araddr;
    wire  [3:0]           m_arlen;
    wire  [2:0]           m_arsize;
    wire  [1:0]           m_arburst;

    logic                 m_rvalid;
    wire                  m_rready;
    logic [ID_W-1:0]      m_rid;
    logic [DATA_W-1:0]    m_rdata;
    logic [1:0]           m_rresp;
    logic                 m_rlast;

    logic                 cfg_quiesce_req;
    logic                 cfg_stat_clr;
    wire                  stat_quiesced;
    wire                  stat_busy;
    wire                  stat_wr_done_pulse;
    wire                  stat_rd_done_pulse;
    wire                  stat_err_resp_pulse;
    wire  [15:0]          stat_wr_cnt;
    wire  [15:0]          stat_rd_cnt;
    wire  [15:0]          stat_err_cnt;

    axi4_async_burst_bridge #(
        .ADDR_W     (ADDR_W),
        .DATA_W     (DATA_W),
        .ID_W       (ID_W),
        .FIFO_DEPTH (FIFO_DEPTH)
    ) dut (
        .s_clk               (s_clk),
        .s_rst_n             (s_rst_n),
        .m_clk               (m_clk),
        .m_rst_n             (m_rst_n),
        .cfg_clk             (cfg_clk),
        .cfg_rst_n           (cfg_rst_n),
        .s_awvalid           (s_awvalid),
        .s_awready           (s_awready),
        .s_awid              (s_awid),
        .s_awaddr            (s_awaddr),
        .s_awlen             (s_awlen),
        .s_awsize            (s_awsize),
        .s_awburst           (s_awburst),
        .s_wvalid            (s_wvalid),
        .s_wready            (s_wready),
        .s_wdata             (s_wdata),
        .s_wstrb             (s_wstrb),
        .s_wlast             (s_wlast),
        .s_bvalid            (s_bvalid),
        .s_bready            (s_bready),
        .s_bid               (s_bid),
        .s_bresp             (s_bresp),
        .s_arvalid           (s_arvalid),
        .s_arready           (s_arready),
        .s_arid              (s_arid),
        .s_araddr            (s_araddr),
        .s_arlen             (s_arlen),
        .s_arsize            (s_arsize),
        .s_arburst           (s_arburst),
        .s_rvalid            (s_rvalid),
        .s_rready            (s_rready),
        .s_rid               (s_rid),
        .s_rdata             (s_rdata),
        .s_rresp             (s_rresp),
        .s_rlast             (s_rlast),
        .m_awvalid           (m_awvalid),
        .m_awready           (m_awready),
        .m_awid              (m_awid),
        .m_awaddr            (m_awaddr),
        .m_awlen             (m_awlen),
        .m_awsize            (m_awsize),
        .m_awburst           (m_awburst),
        .m_wvalid            (m_wvalid),
        .m_wready            (m_wready),
        .m_wdata             (m_wdata),
        .m_wstrb             (m_wstrb),
        .m_wlast             (m_wlast),
        .m_bvalid            (m_bvalid),
        .m_bready            (m_bready),
        .m_bid               (m_bid),
        .m_bresp             (m_bresp),
        .m_arvalid           (m_arvalid),
        .m_arready           (m_arready),
        .m_arid              (m_arid),
        .m_araddr            (m_araddr),
        .m_arlen             (m_arlen),
        .m_arsize            (m_arsize),
        .m_arburst           (m_arburst),
        .m_rvalid            (m_rvalid),
        .m_rready            (m_rready),
        .m_rid               (m_rid),
        .m_rdata             (m_rdata),
        .m_rresp             (m_rresp),
        .m_rlast             (m_rlast),
        .cfg_quiesce_req     (cfg_quiesce_req),
        .cfg_stat_clr        (cfg_stat_clr),
        .stat_quiesced       (stat_quiesced),
        .stat_busy           (stat_busy),
        .stat_wr_done_pulse  (stat_wr_done_pulse),
        .stat_rd_done_pulse  (stat_rd_done_pulse),
        .stat_err_resp_pulse (stat_err_resp_pulse),
        .stat_wr_cnt         (stat_wr_cnt),
        .stat_rd_cnt         (stat_rd_cnt),
        .stat_err_cnt        (stat_err_cnt)
    );

    logic clk_en;
    integer err_t01;
    integer err_t02;
    logic monitor_quiet_spurious;

    always begin
        #2000;
        if (clk_en) s_clk = ~s_clk;
    end
    always begin
        #2850;
        if (clk_en) m_clk = ~m_clk;
    end
    always begin
        #4150;
        if (clk_en) cfg_clk = ~cfg_clk;
    end

    task automatic check_no_xz_all(input [255:0] tag);
        begin
            if ((^s_awready === 1'bx) || (^s_wready === 1'bx) || (^s_bvalid === 1'bx) ||
                (^s_bid === 1'bx) || (^s_bresp === 1'bx) || (^s_arready === 1'bx) ||
                (^s_rvalid === 1'bx) || (^s_rid === 1'bx) || (^s_rdata === 1'bx) ||
                (^s_rresp === 1'bx) || (^s_rlast === 1'bx)) begin
                if (err_t01 < 10) $display("ERR_T01 [%0s] X/Z on s_clk outputs at t=%0t", tag, $time);
                err_t01 = err_t01 + 1;
            end
            if ((^m_awvalid === 1'bx) || (^m_awid === 1'bx) || (^m_awaddr === 1'bx) ||
                (^m_awlen === 1'bx) || (^m_awsize === 1'bx) || (^m_awburst === 1'bx) ||
                (^m_wvalid === 1'bx) || (^m_wdata === 1'bx) || (^m_wstrb === 1'bx) ||
                (^m_wlast === 1'bx) || (^m_bready === 1'bx) || (^m_arvalid === 1'bx) ||
                (^m_arid === 1'bx) || (^m_araddr === 1'bx) || (^m_arlen === 1'bx) ||
                (^m_arsize === 1'bx) || (^m_arburst === 1'bx) || (^m_rready === 1'bx)) begin
                if (err_t01 < 10) $display("ERR_T01 [%0s] X/Z on m_clk outputs at t=%0t", tag, $time);
                err_t01 = err_t01 + 1;
            end
            if ((^stat_quiesced === 1'bx) || (^stat_busy === 1'bx) ||
                (^stat_wr_done_pulse === 1'bx) || (^stat_rd_done_pulse === 1'bx) ||
                (^stat_err_resp_pulse === 1'bx) || (^stat_wr_cnt === 1'bx) ||
                (^stat_rd_cnt === 1'bx) || (^stat_err_cnt === 1'bx)) begin
                if (err_t01 < 10) $display("ERR_T01 [%0s] X/Z on cfg_clk outputs at t=%0t", tag, $time);
                err_t01 = err_t01 + 1;
            end
        end
    endtask

    task automatic check_s_zero(input [255:0] tag);
        begin
            if ((s_awready !== 1'b0) || (s_wready !== 1'b0) || (s_bvalid !== 1'b0) ||
                (s_bid !== {ID_W{1'b0}}) || (s_bresp !== 2'b00) || (s_arready !== 1'b0) ||
                (s_rvalid !== 1'b0) || (s_rid !== {ID_W{1'b0}}) || (s_rdata !== {DATA_W{1'b0}}) ||
                (s_rresp !== 2'b00) || (s_rlast !== 1'b0)) begin
                if (err_t01 < 10) $display("ERR_T01 [%0s] s_clk outputs not 0 at t=%0t awr=%b wr=%b bv=%b arr=%b rv=%b",
                    tag, $time, s_awready, s_wready, s_bvalid, s_arready, s_rvalid);
                err_t01 = err_t01 + 1;
            end
        end
    endtask

    task automatic check_m_zero(input [255:0] tag);
        begin
            if ((m_awvalid !== 1'b0) || (m_awid !== {ID_W{1'b0}}) || (m_awaddr !== {ADDR_W{1'b0}}) ||
                (m_awlen !== 4'b0) || (m_awsize !== 3'b0) || (m_awburst !== 2'b0) ||
                (m_wvalid !== 1'b0) || (m_wdata !== {DATA_W{1'b0}}) || (m_wstrb !== {STRB_W{1'b0}}) ||
                (m_wlast !== 1'b0) || (m_bready !== 1'b0) || (m_arvalid !== 1'b0) ||
                (m_arid !== {ID_W{1'b0}}) || (m_araddr !== {ADDR_W{1'b0}}) || (m_arlen !== 4'b0) ||
                (m_arsize !== 3'b0) || (m_arburst !== 2'b0) || (m_rready !== 1'b0)) begin
                if (err_t01 < 10) $display("ERR_T01 [%0s] m_clk outputs not 0 at t=%0t awv=%b wv=%b br=%b arv=%b rr=%b",
                    tag, $time, m_awvalid, m_wvalid, m_bready, m_arvalid, m_rready);
                err_t01 = err_t01 + 1;
            end
        end
    endtask

    task automatic check_cfg_zero(input [255:0] tag);
        begin
            if ((stat_quiesced !== 1'b0) || (stat_busy !== 1'b0) ||
                (stat_wr_done_pulse !== 1'b0) || (stat_rd_done_pulse !== 1'b0) ||
                (stat_err_resp_pulse !== 1'b0) || (stat_wr_cnt !== 16'd0) ||
                (stat_rd_cnt !== 16'd0) || (stat_err_cnt !== 16'd0)) begin
                if (err_t01 < 10) $display("ERR_T01 [%0s] cfg_clk outputs not 0 at t=%0t q=%b b=%b cnt=%h/%h/%h",
                    tag, $time, stat_quiesced, stat_busy, stat_wr_cnt, stat_rd_cnt, stat_err_cnt);
                err_t01 = err_t01 + 1;
            end
        end
    endtask

    // Continuous X/Z and spurious-activity monitor on every clock edge
    always @(posedge s_clk) begin
        if (clk_en) begin
            #1;
            check_no_xz_all("posedge_s");
            if (monitor_quiet_spurious && ((s_bvalid !== 1'b0) || (s_rvalid !== 1'b0))) begin
                if (err_t02 < 10) $display("ERR_T02 spurious s_bvalid=%b s_rvalid=%b at t=%0t", s_bvalid, s_rvalid, $time);
                err_t02 = err_t02 + 1;
            end
        end
    end
    always @(posedge m_clk) begin
        if (clk_en) begin
            #1;
            check_no_xz_all("posedge_m");
            if (monitor_quiet_spurious && ((m_awvalid !== 1'b0) || (m_wvalid !== 1'b0) || (m_arvalid !== 1'b0))) begin
                if (err_t02 < 10) $display("ERR_T02 spurious m_valid aw=%b w=%b ar=%b at t=%0t", m_awvalid, m_wvalid, m_arvalid, $time);
                err_t02 = err_t02 + 1;
            end
        end
    end
    always @(posedge cfg_clk) begin
        if (clk_en) begin
            #1;
            check_no_xz_all("posedge_cfg");
            if (monitor_quiet_spurious && ((stat_wr_done_pulse !== 1'b0) || (stat_rd_done_pulse !== 1'b0) ||
                                           (stat_err_resp_pulse !== 1'b0) || (stat_busy !== 1'b0))) begin
                if (err_t02 < 10) $display("ERR_T02 spurious cfg pulse/busy at t=%0t", $time);
                err_t02 = err_t02 + 1;
            end
        end
    end

    task automatic run_single_wr_and_rd(input [1:0] bresp_code, input integer exp_wr_after, input integer exp_rd_after, input integer exp_err_after);
        integer guard;
        reg aw_seen, w_seen, b_seen, ar_seen, r_seen;
        reg aw_fire, w_fire, ar_fire, b_fire, r_fire;
        begin
            // Wait for idle s_awready & s_arready (F17)
            guard = 0;
            while (((s_awready !== 1'b1) || (s_arready !== 1'b1)) && (guard < 80)) begin
                @(posedge s_clk);
                guard = guard + 1;
            end
            if (guard >= 80) begin
                $display("ERR_T02 bridge did not become ready before traffic at t=%0t", $time);
                err_t02 = err_t02 + 1;
            end

            // Drive 1-beat write + 1-beat read on s_clk
            @(negedge s_clk);
            s_awvalid = 1'b1;
            s_awid    = {{(ID_W-1){1'b0}}, 1'b1};
            s_awaddr  = {ADDR_W{1'b1}} & 'h00A5;
            s_awlen   = 4'd0;
            s_awsize  = 3'd1;
            s_awburst = 2'b01;
            s_wvalid  = 1'b1;
            s_wdata   = {DATA_W{1'b1}} ^ 'h1234;
            s_wstrb   = {STRB_W{1'b1}};
            s_wlast   = 1'b1;
            s_arvalid = 1'b1;
            s_arid    = {ID_W{1'b0}};
            s_araddr  = {ADDR_W{1'b1}} & 'h005A;
            s_arlen   = 4'd0;
            s_arsize  = 3'd1;
            s_arburst = 2'b01;

            // Accept on s_clk (sample ready pre-NBA at posedge, then update valid after #1)
            guard = 0;
            while ((s_awvalid || s_wvalid || s_arvalid) && (guard < 40)) begin
                @(posedge s_clk);
                aw_fire = s_awvalid && s_awready;
                w_fire  = s_wvalid  && s_wready;
                ar_fire = s_arvalid && s_arready;
                #1;
                if (aw_fire) s_awvalid = 1'b0;
                if (w_fire)  s_wvalid  = 1'b0;
                if (ar_fire) s_arvalid = 1'b0;
                guard = guard + 1;
            end
            s_awvalid = 1'b0;
            s_wvalid  = 1'b0;
            s_arvalid = 1'b0;

            // Downstream m_clk slave responder
            aw_seen = 1'b0;
            w_seen  = 1'b0;
            ar_seen = 1'b0;
            guard = 0;
            while ((!aw_seen || !w_seen || !ar_seen) && (guard < 80)) begin
                @(posedge m_clk);
                if (m_awvalid && m_awready) aw_seen = 1'b1;
                if (m_wvalid  && m_wready)  w_seen  = 1'b1;
                if (m_arvalid && m_arready) ar_seen = 1'b1;
                guard = guard + 1;
            end
            if (!aw_seen || !w_seen || !ar_seen) begin
                $display("ERR_T02 downstream did not receive AW/W/AR at t=%0t", $time);
                err_t02 = err_t02 + 1;
            end

            // Return B and R on m_clk
            @(negedge m_clk);
            m_bvalid = 1'b1;
            m_bid    = {{(ID_W-1){1'b0}}, 1'b1};
            m_bresp  = bresp_code;
            m_rvalid = 1'b1;
            m_rid    = {ID_W{1'b0}};
            m_rdata  = {DATA_W{1'b1}} ^ 'h5A5A;
            m_rresp  = 2'b00;
            m_rlast  = 1'b1;
            guard = 0;
            while ((m_bvalid || m_rvalid) && (guard < 40)) begin
                @(posedge m_clk);
                b_fire = m_bvalid && m_bready;
                r_fire = m_rvalid && m_rready;
                #1;
                if (b_fire) m_bvalid = 1'b0;
                if (r_fire) m_rvalid = 1'b0;
                guard = guard + 1;
            end
            m_bvalid = 1'b0;
            m_rvalid = 1'b0;

            // Receive B and R on s_clk
            b_seen = 1'b0;
            r_seen = 1'b0;
            guard = 0;
            while ((!b_seen || !r_seen) && (guard < 80)) begin
                @(posedge s_clk);
                if (s_bvalid && s_bready) b_seen = 1'b1;
                if (s_rvalid && s_rready) r_seen = 1'b1;
                guard = guard + 1;
            end
            if (!b_seen || !r_seen) begin
                $display("ERR_T02 upstream did not receive B/R at t=%0t", $time);
                err_t02 = err_t02 + 1;
            end

            // Wait for cfg_clk telemetry to settle
            guard = 0;
            while (((stat_wr_cnt !== exp_wr_after[15:0]) || (stat_rd_cnt !== exp_rd_after[15:0]) ||
                    (stat_err_cnt !== exp_err_after[15:0]) || (stat_busy !== 1'b0)) && (guard < 40)) begin
                @(posedge cfg_clk);
                guard = guard + 1;
            end
            if ((stat_wr_cnt !== exp_wr_after[15:0]) || (stat_rd_cnt !== exp_rd_after[15:0]) ||
                (stat_err_cnt !== exp_err_after[15:0]) || (stat_busy !== 1'b0)) begin
                $display("ERR_T02 telemetry mismatch after txn: wr=%0d rd=%0d err=%0d busy=%b",
                    stat_wr_cnt, stat_rd_cnt, stat_err_cnt, stat_busy);
                err_t02 = err_t02 + 1;
            end
            repeat (4) @(posedge cfg_clk);
        end
    endtask

    initial begin
        err_t01 = 0;
        err_t02 = 0;
        clk_en  = 1'b0;
        monitor_quiet_spurious = 1'b0;

        // 1. Power-on reset BEFORE first clock rising edge (clocks held at 0)
        s_clk   = 1'b0;
        m_clk   = 1'b0;
        cfg_clk = 1'b0;
        s_rst_n   = 1'b0;
        m_rst_n   = 1'b0;
        cfg_rst_n = 1'b0;

        // Drive deterministic non-zero payloads while valids/clr are 0 (per ENV-003)
        s_awvalid = 1'b0; s_awid = {ID_W{1'b1}}; s_awaddr = {ADDR_W{1'b1}};
        s_awlen = 4'hF; s_awsize = 3'd2; s_awburst = 2'b01;
        s_wvalid = 1'b0; s_wdata = {DATA_W{1'b1}}; s_wstrb = {STRB_W{1'b1}}; s_wlast = 1'b1;
        s_bready = 1'b1;
        s_arvalid = 1'b0; s_arid = {ID_W{1'b1}}; s_araddr = {ADDR_W{1'b1}};
        s_arlen = 4'hF; s_arsize = 3'd2; s_arburst = 2'b01;
        s_rready = 1'b1;
        m_awready = 1'b1; m_wready = 1'b1; m_arready = 1'b1;
        m_bvalid = 1'b0; m_bid = {ID_W{1'b1}}; m_bresp = 2'b10;
        m_rvalid = 1'b0; m_rid = {ID_W{1'b1}}; m_rdata = {DATA_W{1'b1}}; m_rresp = 2'b11; m_rlast = 1'b1;
        cfg_quiesce_req = 1'b0;
        cfg_stat_clr = 1'b0;

        #100;
        check_no_xz_all("poweron_rst_low");
        check_s_zero("poweron_rst_low");
        check_m_zero("poweron_rst_low");
        check_cfg_zero("poweron_rst_low");

        // 2. Release resets BEFORE first clock rising edge: outputs MUST stay 0 until first local posedge
        s_rst_n   = 1'b1;
        m_rst_n   = 1'b1;
        cfg_rst_n = 1'b1;
        #100;
        check_no_xz_all("release_pre_edge");
        check_s_zero("release_pre_edge");
        check_m_zero("release_pre_edge");
        check_cfg_zero("release_pre_edge");

        // 3. Re-assert reset and start clocks, check quiet during active clocks
        s_rst_n   = 1'b0;
        m_rst_n   = 1'b0;
        cfg_rst_n = 1'b0;
        #50;
        clk_en = 1'b1;
        monitor_quiet_spurious = 1'b1;
        repeat (5) @(posedge cfg_clk);
        check_s_zero("clk_running_rst_low");
        check_m_zero("clk_running_rst_low");
        check_cfg_zero("clk_running_rst_low");

        // Release resets and allow link sync
        s_rst_n   = 1'b1;
        m_rst_n   = 1'b1;
        cfg_rst_n = 1'b1;
        repeat (20) @(posedge cfg_clk);

        // 4. Run live write (with SLVERR) + read so internal state & counters are non-zero
        monitor_quiet_spurious = 1'b0;
        run_single_wr_and_rd(2'b10, 1, 1, 1);

        // 5. Runtime mid-cycle async reset assertion on cfg_rst_n ONLY (at idle boundary per ENV-004)
        monitor_quiet_spurious = 1'b1;
        @(negedge cfg_clk);
        #500; // strictly between cfg_clk edges
        cfg_rst_n = 1'b0;
        #10;  // immediately before next cfg_clk posedge
        check_cfg_zero("runtime_async_cfg_rst");
        check_no_xz_all("runtime_async_cfg_rst");
        repeat (3) @(posedge cfg_clk);
        @(negedge cfg_clk);
        #500;
        cfg_rst_n = 1'b1;
        #10;  // after release, before first cfg_clk posedge
        check_cfg_zero("runtime_cfg_release_pre_edge");
        repeat (16) @(posedge cfg_clk);

        // 6. Runtime mid-cycle async reset assertion on s_rst_n ONLY
        @(negedge s_clk);
        #400;
        s_rst_n = 1'b0;
        #10;
        check_s_zero("runtime_async_s_rst");
        check_no_xz_all("runtime_async_s_rst");
        repeat (3) @(posedge s_clk);
        @(negedge s_clk);
        #400;
        s_rst_n = 1'b1;
        #10;
        check_s_zero("runtime_s_release_pre_edge");
        repeat (16) @(posedge cfg_clk);

        // 7. Runtime mid-cycle async reset assertion on m_rst_n ONLY
        @(negedge m_clk);
        #400;
        m_rst_n = 1'b0;
        #10;
        check_m_zero("runtime_async_m_rst");
        check_no_xz_all("runtime_async_m_rst");
        repeat (3) @(posedge m_clk);
        @(negedge m_clk);
        #400;
        m_rst_n = 1'b1;
        #10;
        check_m_zero("runtime_m_release_pre_edge");
        repeat (16) @(posedge cfg_clk);

        // 8. Runtime simultaneous async reset on all 3 domains, then post-reset traffic recovery
        #333;
        s_rst_n   = 1'b0;
        m_rst_n   = 1'b0;
        cfg_rst_n = 1'b0;
        #10;
        check_s_zero("runtime_all_rst");
        check_m_zero("runtime_all_rst");
        check_cfg_zero("runtime_all_rst");
        repeat (3) @(posedge cfg_clk);
        s_rst_n   = 1'b1;
        m_rst_n   = 1'b1;
        cfg_rst_n = 1'b1;
        repeat (20) @(posedge cfg_clk);

        monitor_quiet_spurious = 1'b0;
        run_single_wr_and_rd(2'b00, 1, 1, 0);

        if (err_t01 == 0) begin
            $display("POINT|xz01_reset_quiet_t01|T01|pass|all 37 outputs deterministic 0 with zero X/Z pre-edge and during runtime async reset");
        end else begin
            $display("POINT|xz01_reset_quiet_t01|T01|fail|%0d 4-state reset-quiet / X-Z violation(s)", err_t01);
        end
        if (err_t02 == 0) begin
            $display("POINT|xz01_async_reassert_t02|T02|pass|zero spurious valids/pulses across single-domain and full async reset recovery");
        end else begin
            $display("POINT|xz01_async_reassert_t02|T02|fail|%0d reset recovery / spurious output violation(s)", err_t02);
        end
        $finish;
    end
endmodule
