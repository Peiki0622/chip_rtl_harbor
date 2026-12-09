`timescale 1ps/1ps

// 4-state staggered multi-domain reset release testbench across all 6 release orders (T01, T02, T03).
module case_xz_02_staggered_release #(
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

    integer err_t01;
    integer err_t02;
    integer err_t03;
    logic   check_spurious;

    // Three mutually asynchronous clocks with prime-like half periods
    initial begin s_clk = 1'b0;   forever #1950 s_clk   = ~s_clk;   end
    initial begin m_clk = 1'b0;   forever #2850 m_clk   = ~m_clk;   end
    initial begin cfg_clk = 1'b0; forever #4150 cfg_clk = ~cfg_clk; end

    task automatic check_domain_quiet_and_xz;
        begin
            // Check no X/Z anywhere
            if ((^s_awready === 1'bx) || (^s_wready === 1'bx) || (^s_bvalid === 1'bx) ||
                (^s_bid === 1'bx) || (^s_bresp === 1'bx) || (^s_arready === 1'bx) ||
                (^s_rvalid === 1'bx) || (^s_rid === 1'bx) || (^s_rdata === 1'bx) ||
                (^s_rresp === 1'bx) || (^s_rlast === 1'bx) ||
                (^m_awvalid === 1'bx) || (^m_awid === 1'bx) || (^m_awaddr === 1'bx) ||
                (^m_awlen === 1'bx) || (^m_awsize === 1'bx) || (^m_awburst === 1'bx) ||
                (^m_wvalid === 1'bx) || (^m_wdata === 1'bx) || (^m_wstrb === 1'bx) ||
                (^m_wlast === 1'bx) || (^m_bready === 1'bx) || (^m_arvalid === 1'bx) ||
                (^m_arid === 1'bx) || (^m_araddr === 1'bx) || (^m_arlen === 1'bx) ||
                (^m_arsize === 1'bx) || (^m_arburst === 1'bx) || (^m_rready === 1'bx) ||
                (^stat_quiesced === 1'bx) || (^stat_busy === 1'bx) ||
                (^stat_wr_done_pulse === 1'bx) || (^stat_rd_done_pulse === 1'bx) ||
                (^stat_err_resp_pulse === 1'bx) || (^stat_wr_cnt === 1'bx) ||
                (^stat_rd_cnt === 1'bx) || (^stat_err_cnt === 1'bx)) begin
                if (err_t01 < 10) $display("ERR_T01 X/Z detected on output at t=%0t", $time);
                err_t01 = err_t01 + 1;
            end
            // Unreleased domains MUST remain strictly 0
            if (s_rst_n === 1'b0) begin
                if ((s_awready !== 1'b0) || (s_wready !== 1'b0) || (s_bvalid !== 1'b0) ||
                    (s_bid !== {ID_W{1'b0}}) || (s_bresp !== 2'b00) || (s_arready !== 1'b0) ||
                    (s_rvalid !== 1'b0) || (s_rid !== {ID_W{1'b0}}) || (s_rdata !== {DATA_W{1'b0}}) ||
                    (s_rresp !== 2'b00) || (s_rlast !== 1'b0)) begin
                    if (err_t01 < 10) $display("ERR_T01 s_clk outputs non-zero while s_rst_n=0 at t=%0t", $time);
                    err_t01 = err_t01 + 1;
                end
            end
            if (m_rst_n === 1'b0) begin
                if ((m_awvalid !== 1'b0) || (m_awid !== {ID_W{1'b0}}) || (m_awaddr !== {ADDR_W{1'b0}}) ||
                    (m_awlen !== 4'b0) || (m_awsize !== 3'b0) || (m_awburst !== 2'b0) ||
                    (m_wvalid !== 1'b0) || (m_wdata !== {DATA_W{1'b0}}) || (m_wstrb !== {STRB_W{1'b0}}) ||
                    (m_wlast !== 1'b0) || (m_bready !== 1'b0) || (m_arvalid !== 1'b0) ||
                    (m_arid !== {ID_W{1'b0}}) || (m_araddr !== {ADDR_W{1'b0}}) || (m_arlen !== 4'b0) ||
                    (m_arsize !== 3'b0) || (m_arburst !== 2'b0) || (m_rready !== 1'b0)) begin
                    if (err_t01 < 10) $display("ERR_T01 m_clk outputs non-zero while m_rst_n=0 at t=%0t", $time);
                    err_t01 = err_t01 + 1;
                end
            end
            if (cfg_rst_n === 1'b0) begin
                if ((stat_quiesced !== 1'b0) || (stat_busy !== 1'b0) ||
                    (stat_wr_done_pulse !== 1'b0) || (stat_rd_done_pulse !== 1'b0) ||
                    (stat_err_resp_pulse !== 1'b0) || (stat_wr_cnt !== 16'd0) ||
                    (stat_rd_cnt !== 16'd0) || (stat_err_cnt !== 16'd0)) begin
                    if (err_t01 < 10) $display("ERR_T01 cfg_clk outputs non-zero while cfg_rst_n=0 at t=%0t", $time);
                    err_t01 = err_t01 + 1;
                end
            end
        end
    endtask

    always @(posedge s_clk) begin
        #1;
        check_domain_quiet_and_xz();
        if (check_spurious && ((s_bvalid !== 1'b0) || (s_rvalid !== 1'b0))) begin
            if (err_t02 < 10) $display("ERR_T02 spurious s_bvalid=%b s_rvalid=%b at t=%0t", s_bvalid, s_rvalid, $time);
            err_t02 = err_t02 + 1;
        end
    end
    always @(posedge m_clk) begin
        #1;
        check_domain_quiet_and_xz();
        if (check_spurious && ((m_awvalid !== 1'b0) || (m_wvalid !== 1'b0) || (m_arvalid !== 1'b0))) begin
            if (err_t02 < 10) $display("ERR_T02 spurious m_valid aw=%b w=%b ar=%b at t=%0t", m_awvalid, m_wvalid, m_arvalid, $time);
            err_t02 = err_t02 + 1;
        end
    end
    always @(posedge cfg_clk) begin
        #1;
        check_domain_quiet_and_xz();
        if (check_spurious && ((stat_wr_done_pulse !== 1'b0) || (stat_rd_done_pulse !== 1'b0) ||
                               (stat_err_resp_pulse !== 1'b0) || (stat_busy !== 1'b0))) begin
            if (err_t02 < 10) $display("ERR_T02 spurious cfg pulse/busy at t=%0t", $time);
            err_t02 = err_t02 + 1;
        end
    end

    task automatic release_dom(input integer d);
        begin
            if (d == 0) s_rst_n = 1'b1;
            else if (d == 1) m_rst_n = 1'b1;
            else cfg_rst_n = 1'b1;
        end
    endtask

    task automatic run_2beat_wr_rd(input integer perm_idx);
        integer guard;
        integer w_sent, w_got, r_sent, r_got;
        reg aw_done, ar_done, b_done;
        reg aw_fire, w_fire, ar_fire, b_fire, r_fire;
        logic [ID_W-1:0]   exp_wid, exp_rid;
        logic [ADDR_W-1:0] exp_waddr, exp_raddr;
        logic [DATA_W-1:0] wbeat0, wbeat1, rbeat0, rbeat1;
        begin
            exp_wid   = perm_idx[ID_W-1:0];
            exp_rid   = (perm_idx + 1) & ((1 << ID_W) - 1);
            exp_waddr = ({ADDR_W{1'b0}} | (perm_idx * 16 + 4));
            exp_raddr = ({ADDR_W{1'b0}} | (perm_idx * 16 + 8));
            wbeat0    = ({DATA_W{1'b0}} | (16'hA100 + perm_idx[15:0]));
            wbeat1    = ({DATA_W{1'b0}} | (16'hB200 + perm_idx[15:0]));
            rbeat0    = ({DATA_W{1'b0}} | (16'hC300 + perm_idx[15:0]));
            rbeat1    = ({DATA_W{1'b0}} | (16'hD400 + perm_idx[15:0]));

            // Wait for idle address channels ready (F17)
            guard = 0;
            while (((s_awready !== 1'b1) || (s_arready !== 1'b1)) && (guard < 80)) begin
                @(posedge cfg_clk);
                guard = guard + 1;
            end
            if (guard >= 80) begin
                $display("ERR_T02 perm %0d bridge failed to converge ready", perm_idx);
                err_t02 = err_t02 + 1;
            end

            // Drive 2-beat write and 2-beat read on s_clk with deliberate backpressure on m_wready & s_rready
            @(negedge s_clk);
            s_awvalid = 1'b1; s_awid = exp_wid; s_awaddr = exp_waddr; s_awlen = 4'd1; s_awsize = 3'd1; s_awburst = 2'b01;
            s_wvalid  = 1'b1; s_wdata = wbeat0; s_wstrb = {STRB_W{1'b1}}; s_wlast = 1'b0;
            s_arvalid = 1'b1; s_arid = exp_rid; s_araddr = exp_raddr; s_arlen = 4'd1; s_arsize = 3'd1; s_arburst = 2'b01;

            w_sent = 0;
            guard  = 0;
            while ((s_awvalid || s_wvalid || s_arvalid) && (guard < 60)) begin
                @(posedge s_clk);
                aw_fire = s_awvalid && s_awready;
                ar_fire = s_arvalid && s_arready;
                w_fire  = s_wvalid  && s_wready;
                #1;
                if (aw_fire) s_awvalid = 1'b0;
                if (ar_fire) s_arvalid = 1'b0;
                if (w_fire) begin
                    w_sent = w_sent + 1;
                    if (w_sent == 1) begin
                        s_wdata = wbeat1;
                        s_wlast = 1'b1;
                    end else begin
                        s_wvalid = 1'b0;
                    end
                end
                guard = guard + 1;
            end
            if (w_sent != 2 || s_awvalid || s_arvalid) begin
                $display("ERR_T03 perm %0d upstream handshake incomplete w_sent=%0d", perm_idx, w_sent);
                err_t03 = err_t03 + 1;
            end

            // Receive AW, 2 W beats, AR on m_clk (with 1-cycle stall on m_wready)
            aw_done = 1'b0; ar_done = 1'b0; w_got = 0;
            guard = 0;
            while ((!aw_done || !ar_done || (w_got < 2)) && (guard < 120)) begin
                @(negedge m_clk);
                m_wready = (guard[0] == 1'b0); // periodic backpressure
                @(posedge m_clk);
                if (m_awvalid && m_awready) begin
                    if ((m_awid !== exp_wid) || (m_awaddr !== exp_waddr) || (m_awlen !== 4'd1)) begin
                        $display("ERR_T03 perm %0d AW field mismatch", perm_idx);
                        err_t03 = err_t03 + 1;
                    end
                    aw_done = 1'b1;
                end
                if (m_arvalid && m_arready) begin
                    if ((m_arid !== exp_rid) || (m_araddr !== exp_raddr) || (m_arlen !== 4'd1)) begin
                        $display("ERR_T03 perm %0d AR field mismatch", perm_idx);
                        err_t03 = err_t03 + 1;
                    end
                    ar_done = 1'b1;
                end
                if (m_wvalid && m_wready) begin
                    if (w_got == 0 && ((m_wdata !== wbeat0) || (m_wlast !== 1'b0))) begin
                        $display("ERR_T03 perm %0d W beat0 mismatch", perm_idx);
                        err_t03 = err_t03 + 1;
                    end
                    if (w_got == 1 && ((m_wdata !== wbeat1) || (m_wlast !== 1'b1))) begin
                        $display("ERR_T03 perm %0d W beat1 mismatch", perm_idx);
                        err_t03 = err_t03 + 1;
                    end
                    w_got = w_got + 1;
                end
                guard = guard + 1;
            end
            m_wready = 1'b1;
            if (!aw_done || !ar_done || w_got != 2) begin
                $display("ERR_T03 perm %0d downstream receive timeout aw=%b ar=%b w=%0d", perm_idx, aw_done, ar_done, w_got);
                err_t03 = err_t03 + 1;
            end

            // Send B and 2 R beats on m_clk
            @(negedge m_clk);
            m_bvalid = 1'b1; m_bid = exp_wid; m_bresp = 2'b00;
            m_rvalid = 1'b1; m_rid = exp_rid; m_rdata = rbeat0; m_rresp = 2'b00; m_rlast = 1'b0;
            r_sent = 0;
            guard = 0;
            while ((m_bvalid || m_rvalid) && (guard < 60)) begin
                @(posedge m_clk);
                b_fire = m_bvalid && m_bready;
                r_fire = m_rvalid && m_rready;
                #1;
                if (b_fire) m_bvalid = 1'b0;
                if (r_fire) begin
                    r_sent = r_sent + 1;
                    if (r_sent == 1) begin
                        m_rdata = rbeat1;
                        m_rlast = 1'b1;
                    end else begin
                        m_rvalid = 1'b0;
                    end
                end
                guard = guard + 1;
            end

            // Receive B and 2 R beats on s_clk with s_rready backpressure
            b_done = 1'b0; r_got = 0;
            guard = 0;
            while ((!b_done || (r_got < 2)) && (guard < 120)) begin
                @(negedge s_clk);
                s_rready = (guard[0] == 1'b1);
                @(posedge s_clk);
                if (s_bvalid && s_bready) begin
                    if ((s_bid !== exp_wid) || (s_bresp !== 2'b00)) begin
                        $display("ERR_T03 perm %0d B mismatch", perm_idx);
                        err_t03 = err_t03 + 1;
                    end
                    b_done = 1'b1;
                end
                if (s_rvalid && s_rready) begin
                    if (r_got == 0 && ((s_rid !== exp_rid) || (s_rdata !== rbeat0) || (s_rlast !== 1'b0))) begin
                        $display("ERR_T03 perm %0d R beat0 mismatch", perm_idx);
                        err_t03 = err_t03 + 1;
                    end
                    if (r_got == 1 && ((s_rid !== exp_rid) || (s_rdata !== rbeat1) || (s_rlast !== 1'b1))) begin
                        $display("ERR_T03 perm %0d R beat1 mismatch", perm_idx);
                        err_t03 = err_t03 + 1;
                    end
                    r_got = r_got + 1;
                end
                guard = guard + 1;
            end
            s_rready = 1'b1;
            if (!b_done || r_got != 2) begin
                $display("ERR_T03 perm %0d upstream B/R timeout b=%b r=%0d", perm_idx, b_done, r_got);
                err_t03 = err_t03 + 1;
            end

            // Wait for telemetry counts = 1/1/0 and busy=0
            guard = 0;
            while (((stat_wr_cnt !== 16'd1) || (stat_rd_cnt !== 16'd1) || (stat_busy !== 1'b0)) && (guard < 40)) begin
                @(posedge cfg_clk);
                guard = guard + 1;
            end
            if ((stat_wr_cnt !== 16'd1) || (stat_rd_cnt !== 16'd1) || (stat_err_cnt !== 16'd0) || (stat_busy !== 1'b0)) begin
                $display("ERR_T02 perm %0d telemetry mismatch wr=%0d rd=%0d err=%0d busy=%b",
                    perm_idx, stat_wr_cnt, stat_rd_cnt, stat_err_cnt, stat_busy);
                err_t02 = err_t02 + 1;
            end
            repeat (4) @(posedge cfg_clk);
        end
    endtask

    task automatic run_permutation(input integer perm_idx, input integer d0, input integer d1, input integer d2, input logic with_quiesce);
        integer guard;
        begin
            // Assert all 3 resets cleanly mid-cycle at idle boundary (no same-delta race with posedge)
            #100;
            check_spurious = 1'b1;
            s_rst_n = 1'b0; m_rst_n = 1'b0; cfg_rst_n = 1'b0;
            cfg_quiesce_req = 1'b0;
            #10;
            check_domain_quiet_and_xz();
            repeat (4) @(posedge cfg_clk);
            check_domain_quiet_and_xz();

            // Release 1st domain
            #700;
            release_dom(d0);
            if (with_quiesce && (d0 == 2)) begin
                @(negedge cfg_clk);
                cfg_quiesce_req = 1'b1;
            end
            repeat (5 + perm_idx) @(posedge s_clk);
            check_domain_quiet_and_xz();

            // Release 2nd domain
            #900;
            release_dom(d1);
            repeat (4 + perm_idx) @(posedge m_clk);
            check_domain_quiet_and_xz();

            // Release 3rd domain
            #1100;
            release_dom(d2);
            repeat (18) @(posedge cfg_clk);
            check_domain_quiet_and_xz();

            if (with_quiesce) begin
                guard = 0;
                while ((stat_quiesced !== 1'b1) && (guard < 40)) begin
                    @(posedge cfg_clk);
                    guard = guard + 1;
                end
                if (stat_quiesced !== 1'b1) begin
                    $display("ERR_T02 perm %0d quiesce-during-staggered-release failed to assert stat_quiesced", perm_idx);
                    err_t02 = err_t02 + 1;
                end
                @(negedge cfg_clk);
                cfg_quiesce_req = 1'b0;
                guard = 0;
                while ((stat_quiesced !== 1'b0) && (guard < 24)) begin
                    @(posedge cfg_clk);
                    guard = guard + 1;
                end
                if (stat_quiesced !== 1'b0) begin
                    $display("ERR_T02 perm %0d stat_quiesced failed to drop after cancel", perm_idx);
                    err_t02 = err_t02 + 1;
                end
            end

            if ((stat_wr_cnt !== 16'd0) || (stat_rd_cnt !== 16'd0) || (stat_err_cnt !== 16'd0)) begin
                $display("ERR_T02 perm %0d non-zero counts after release before traffic", perm_idx);
                err_t02 = err_t02 + 1;
            end

            check_spurious = 1'b0;
            run_2beat_wr_rd(perm_idx);
        end
    endtask

    initial begin
        err_t01 = 0;
        err_t02 = 0;
        err_t03 = 0;
        check_spurious = 1'b1;

        s_rst_n = 1'b0; m_rst_n = 1'b0; cfg_rst_n = 1'b0;
        s_awvalid = 1'b0; s_awid = '0; s_awaddr = '0; s_awlen = '0; s_awsize = '0; s_awburst = '0;
        s_wvalid = 1'b0; s_wdata = '0; s_wstrb = '0; s_wlast = 1'b0;
        s_bready = 1'b1;
        s_arvalid = 1'b0; s_arid = '0; s_araddr = '0; s_arlen = '0; s_arsize = '0; s_arburst = '0;
        s_rready = 1'b1;
        m_awready = 1'b1; m_wready = 1'b1; m_arready = 1'b1;
        m_bvalid = 1'b0; m_bid = '0; m_bresp = '0;
        m_rvalid = 1'b0; m_rid = '0; m_rdata = '0; m_rresp = '0; m_rlast = 1'b0;
        cfg_quiesce_req = 1'b0;
        cfg_stat_clr = 1'b0;

        // Test all 6 staggered release permutations of (0=s, 1=m, 2=cfg)
        run_permutation(0, 0, 1, 2, 1'b0); // s -> m -> cfg
        run_permutation(1, 0, 2, 1, 1'b0); // s -> cfg -> m
        run_permutation(2, 1, 0, 2, 1'b0); // m -> s -> cfg
        run_permutation(3, 1, 2, 0, 1'b0); // m -> cfg -> s
        run_permutation(4, 2, 0, 1, 1'b1); // cfg -> s -> m (with quiesce asserted during staggered release!)
        run_permutation(5, 2, 1, 0, 1'b0); // cfg -> m -> s

        if (err_t01 == 0) begin
            $display("POINT|xz02_staggered_quiet_t01|T01|pass|unreleased domains stay 0 with zero X/Z across all 6 release permutations");
        end else begin
            $display("POINT|xz02_staggered_quiet_t01|T01|fail|%0d unreleased-domain / X-Z violation(s)", err_t01);
        end
        if (err_t02 == 0) begin
            $display("POINT|xz02_staggered_perms_t02|T02|pass|all 6 staggered release orders converge cleanly with zero spurious pulses/valids");
        end else begin
            $display("POINT|xz02_staggered_perms_t02|T02|fail|%0d staggered-release violation(s)", err_t02);
        end
        if (err_t03 == 0) begin
            $display("POINT|xz02_post_release_handshake_t03|T03|pass|post-release 2-beat WR+RD handshakes pass across all 6 staggered orders");
        end else begin
            $display("POINT|xz02_post_release_handshake_t03|T03|fail|%0d post-release handshake violation(s)", err_t03);
        end
        $finish;
    end
endmodule
