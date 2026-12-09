`timescale 1ns/1ps

module case_xz_02_staggered_release;
    localparam int DATA_W   = 32;
    localparam int CHAN_CAP = 8;

    logic               src_clk;
    logic               src_rst_n;
    logic               dst_clk;
    logic               dst_rst_n;
    logic               cfg_clk;
    logic               cfg_rst_n;
    logic               fwd_in_valid;
    logic               fwd_in_ready;
    logic [DATA_W-1:0]  fwd_in_data;
    logic               fwd_in_last;
    logic               bwd_out_valid;
    logic               bwd_out_ready;
    logic [DATA_W-1:0]  bwd_out_data;
    logic               dst_req;
    logic               dst_ack;
    logic [DATA_W-1:0]  dst_data;
    logic               dst_last;
    logic               rsp_req;
    logic               rsp_ack;
    logic [DATA_W-1:0]  rsp_data;
    logic               cfg_4phase_en;
    logic               cfg_stat_clr;
    logic               stat_busy;
    logic               stat_fwd_busy;
    logic               stat_bwd_busy;
    logic [15:0]        stat_fwd_beats;
    logic [15:0]        stat_fwd_pkts;
    logic [15:0]        stat_bwd_beats;

    async_2phase_handshake_bridge #(
        .DATA_W   (DATA_W),
        .CHAN_CAP (CHAN_CAP)
    ) dut (
        .src_clk        (src_clk),
        .src_rst_n      (src_rst_n),
        .dst_clk        (dst_clk),
        .dst_rst_n      (dst_rst_n),
        .cfg_clk        (cfg_clk),
        .cfg_rst_n      (cfg_rst_n),
        .fwd_in_valid   (fwd_in_valid),
        .fwd_in_ready   (fwd_in_ready),
        .fwd_in_data    (fwd_in_data),
        .fwd_in_last    (fwd_in_last),
        .bwd_out_valid  (bwd_out_valid),
        .bwd_out_ready  (bwd_out_ready),
        .bwd_out_data   (bwd_out_data),
        .dst_req        (dst_req),
        .dst_ack        (dst_ack),
        .dst_data       (dst_data),
        .dst_last       (dst_last),
        .rsp_req        (rsp_req),
        .rsp_ack        (rsp_ack),
        .rsp_data       (rsp_data),
        .cfg_4phase_en  (cfg_4phase_en),
        .cfg_stat_clr   (cfg_stat_clr),
        .stat_busy      (stat_busy),
        .stat_fwd_busy  (stat_fwd_busy),
        .stat_bwd_busy  (stat_bwd_busy),
        .stat_fwd_beats (stat_fwd_beats),
        .stat_fwd_pkts  (stat_fwd_pkts),
        .stat_bwd_beats (stat_bwd_beats)
    );

    initial begin
        src_clk = 1'b0;
        forever #2.0 src_clk = ~src_clk;
    end
    initial begin
        dst_clk = 1'b0;
        forever #2.65 dst_clk = ~dst_clk;
    end
    initial begin
        cfg_clk = 1'b0;
        forever #4.05 cfg_clk = ~cfg_clk;
    end

    integer err_quiet;
    integer err_spurious;
    integer err_xfer;

    task automatic check_domain_quietness();
        begin
            if (src_rst_n === 1'b0) begin
                if (fwd_in_ready !== 1'b0 || bwd_out_valid !== 1'b0)
                    err_quiet = err_quiet + 1;
            end
            if (dst_rst_n === 1'b0) begin
                if (dst_req !== 1'b0 || rsp_ack !== 1'b0)
                    err_quiet = err_quiet + 1;
            end
            if (cfg_rst_n === 1'b0) begin
                if (stat_busy !== 1'b0 || stat_fwd_busy !== 1'b0 || stat_bwd_busy !== 1'b0 ||
                    stat_fwd_beats !== 16'h0000 || stat_fwd_pkts !== 16'h0000 || stat_bwd_beats !== 16'h0000)
                    err_quiet = err_quiet + 1;
            end
            // No spurious handshake transitions or counts during staggered release.
            if (dst_req !== 1'b0 || rsp_ack !== 1'b0)
                err_spurious = err_spurious + 1;
            if (stat_fwd_beats !== 16'h0000 || stat_fwd_pkts !== 16'h0000 || stat_bwd_beats !== 16'h0000)
                err_spurious = err_spurious + 1;
        end
    endtask

    task automatic release_domain(input integer dom);
        begin
            if (dom == 0) begin
                @(negedge src_clk); src_rst_n = 1'b1;
            end else if (dom == 1) begin
                @(negedge dst_clk); dst_rst_n = 1'b1;
            end else begin
                @(negedge cfg_clk); cfg_rst_n = 1'b1;
            end
        end
    endtask

    task automatic run_staggered_order(input integer d0, input integer d1, input integer d2);
        integer k;
        begin
            // Assert all resets cleanly
            src_rst_n = 1'b0;
            dst_rst_n = 1'b0;
            cfg_rst_n = 1'b0;
            fwd_in_valid = 1'b0;
            bwd_out_ready = 1'b0;
            dst_ack = 1'b0;
            rsp_req = 1'b0;
            cfg_stat_clr = 1'b0;
            repeat (4) begin
                @(posedge cfg_clk);
                #0.2;
                check_domain_quietness();
            end

            release_domain(d0);
            for (k = 0; k < 6; k = k + 1) begin
                @(posedge src_clk); #0.2; check_domain_quietness();
            end

            release_domain(d1);
            for (k = 0; k < 6; k = k + 1) begin
                @(posedge dst_clk); #0.2; check_domain_quietness();
            end

            release_domain(d2);
            for (k = 0; k < 10; k = k + 1) begin
                @(posedge cfg_clk); #0.2; check_domain_quietness();
            end

            // After all released, controlled outputs must be known (no X/Z).
            if ((fwd_in_ready !== 1'b0 && fwd_in_ready !== 1'b1) ||
                (bwd_out_valid !== 1'b0) ||
                (dst_req !== 1'b0) ||
                (rsp_ack !== 1'b0) ||
                (stat_busy !== 1'b0)) begin
                err_spurious = err_spurious + 1;
            end
        end
    endtask

    integer cyc;
    logic [31:0] hold_data;

    initial begin
        err_quiet    = 0;
        err_spurious = 0;
        err_xfer     = 0;

        src_rst_n     = 1'b0;
        dst_rst_n     = 1'b0;
        cfg_rst_n     = 1'b0;
        fwd_in_valid  = 1'b0;
        fwd_in_data   = 32'h0;
        fwd_in_last   = 1'b0;
        bwd_out_ready = 1'b0;
        dst_ack       = 1'b0;
        rsp_req       = 1'b0;
        rsp_data      = 32'h0;
        cfg_4phase_en = 1'b0;
        cfg_stat_clr  = 1'b0;

        // Test all 6 permutations of staggered release order.
        run_staggered_order(0, 1, 2);
        run_staggered_order(0, 2, 1);
        run_staggered_order(1, 0, 2);
        run_staggered_order(1, 2, 0);
        run_staggered_order(2, 0, 1);
        run_staggered_order(2, 1, 0);

        // Verify clean forward + backward convergence after staggered release, including bwd_out hold (T03).
        @(negedge src_clk);
        fwd_in_valid = 1'b1;
        fwd_in_data  = 32'hCAFE_1234;
        fwd_in_last  = 1'b1;
        cyc = 0;
        while (cyc < 60 && !(fwd_in_ready === 1'b1)) begin
            @(posedge src_clk);
            cyc = cyc + 1;
        end
        if (cyc >= 60) err_xfer = err_xfer + 1;
        else @(posedge src_clk);
        @(negedge src_clk);
        fwd_in_valid = 1'b0;

        // Wait for dst_req toggle and verify data/last.
        cyc = 0;
        while (cyc < 80 && (dst_req !== 1'b1)) begin
            @(posedge dst_clk);
            #0.1;
            cyc = cyc + 1;
        end
        if (cyc >= 80) begin
            err_xfer = err_xfer + 1;
        end else begin
            if (dst_data !== 32'hCAFE_1234 || dst_last !== 1'b1) err_xfer = err_xfer + 1;
            @(negedge dst_clk);
            dst_ack = 1'b1;
            @(posedge dst_clk);
        end

        // Send 1 backward beat while bwd_out_ready == 0 to verify T03 hold.
        @(negedge dst_clk);
        rsp_data = 32'hBEEF_5678;
        rsp_req  = 1'b1;
        cyc = 0;
        while (cyc < 80 && (rsp_ack !== 1'b1)) begin
            @(posedge dst_clk);
            #0.1;
            cyc = cyc + 1;
        end
        if (cyc >= 80) err_xfer = err_xfer + 1;

        // Wait for bwd_out_valid == 1 with bwd_out_ready == 0, then verify hold for 4 src_clk cycles.
        cyc = 0;
        while (cyc < 80 && (bwd_out_valid !== 1'b1)) begin
            @(posedge src_clk);
            #0.1;
            cyc = cyc + 1;
        end
        if (cyc >= 80) begin
            err_xfer = err_xfer + 1;
        end else begin
            hold_data = bwd_out_data;
            if (hold_data !== 32'hBEEF_5678) err_xfer = err_xfer + 1;
            repeat (4) begin
                @(posedge src_clk);
                #0.1;
                if (bwd_out_valid !== 1'b1 || bwd_out_data !== hold_data)
                    err_xfer = err_xfer + 1;
            end
            @(negedge src_clk);
            bwd_out_ready = 1'b1;
            @(posedge src_clk);
            @(negedge src_clk);
            bwd_out_ready = 1'b0;
        end

        if (err_quiet == 0)
            $display("POINT|staggered_unreleased_quiet|T01|pass|unreleased domains stayed strictly 0 across all 6 release orders");
        else
            $display("POINT|staggered_unreleased_quiet|T01|fail|unreleased domain violated quietness (errs=%0d)", err_quiet);

        if (err_spurious == 0)
            $display("POINT|staggered_no_spurious|T02|pass|zero spurious dst_req/rsp_ack or stat counts across all 6 release orders");
        else
            $display("POINT|staggered_no_spurious|T02|fail|spurious handshake or stat activity during staggered release (errs=%0d)", err_spurious);

        if (err_xfer == 0)
            $display("POINT|post_staggered_xfer_and_hold|T03|pass|clean forward/backward transfer and bwd_out hold after staggered release");
        else
            $display("POINT|post_staggered_xfer_and_hold|T03|fail|post-staggered transfer or hold failed (errs=%0d)", err_xfer);

        $finish;
    end
endmodule
