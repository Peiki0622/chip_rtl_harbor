`timescale 1ns/1ps

module case_xz_01_reset_quiet;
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

    logic clk_en;

    initial begin
        src_clk = 1'b0;
        forever begin
            #2.0;
            if (clk_en) src_clk = ~src_clk;
        end
    end

    initial begin
        dst_clk = 1'b0;
        forever begin
            #2.65;
            if (clk_en) dst_clk = ~dst_clk;
        end
    end

    initial begin
        cfg_clk = 1'b0;
        forever begin
            #4.05;
            if (clk_en) cfg_clk = ~cfg_clk;
        end
    end

    function automatic logic has_z_32(input logic [31:0] v);
        integer i;
        begin
            has_z_32 = 1'b0;
            for (i = 0; i < 32; i = i + 1) begin
                if (v[i] === 1'bz) has_z_32 = 1'b1;
            end
        end
    endfunction

    function automatic logic has_z_16(input logic [15:0] v);
        integer i;
        begin
            has_z_16 = 1'b0;
            for (i = 0; i < 16; i = i + 1) begin
                if (v[i] === 1'bz) has_z_16 = 1'b1;
            end
        end
    endfunction

    function automatic logic check_all_quiet_zero();
        begin
            check_all_quiet_zero =
                (fwd_in_ready   === 1'b0) &&
                (bwd_out_valid  === 1'b0) &&
                (dst_req        === 1'b0) &&
                (rsp_ack        === 1'b0) &&
                (stat_busy      === 1'b0) &&
                (stat_fwd_busy  === 1'b0) &&
                (stat_bwd_busy  === 1'b0) &&
                (stat_fwd_beats === 16'h0000) &&
                (stat_fwd_pkts  === 16'h0000) &&
                (stat_bwd_beats === 16'h0000);
        end
    endfunction

    function automatic logic check_no_z_any_output();
        begin
            check_no_z_any_output =
                (fwd_in_ready   !== 1'bz) &&
                (bwd_out_valid  !== 1'bz) &&
                !has_z_32(bwd_out_data)   &&
                (dst_req        !== 1'bz) &&
                !has_z_32(dst_data)       &&
                (dst_last       !== 1'bz) &&
                (rsp_ack        !== 1'bz) &&
                (stat_busy      !== 1'bz) &&
                (stat_fwd_busy  !== 1'bz) &&
                (stat_bwd_busy  !== 1'bz) &&
                !has_z_16(stat_fwd_beats) &&
                !has_z_16(stat_fwd_pkts)  &&
                !has_z_16(stat_bwd_beats);
        end
    endfunction

    integer err_preclk;
    integer err_no_z;
    integer err_runtime_rst;
    integer err_post_release;
    integer cyc;

    initial begin
        err_preclk = 0;
        err_no_z = 0;
        err_runtime_rst = 0;
        err_post_release = 0;

        clk_en        = 1'b0;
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

        // 1. Before any clock rising edge: all reset_quiet outputs must be 0 with no X/Z.
        #1.0;
        if (!check_all_quiet_zero()) begin
            err_preclk = err_preclk + 1;
        end
        if (!check_no_z_any_output()) begin
            err_no_z = err_no_z + 1;
        end

        // Start clocks while still in reset; outputs must remain strictly 0.
        clk_en = 1'b1;
        repeat (5) begin
            @(posedge src_clk);
            #0.2;
            if (!check_all_quiet_zero()) err_preclk = err_preclk + 1;
            if (!check_no_z_any_output()) err_no_z = err_no_z + 1;
        end

        if (err_preclk == 0)
            $display("POINT|poweron_preclk_quiet|T01|pass|all reset_quiet outputs === 0 before first clock edge and during reset");
        else
            $display("POINT|poweron_preclk_quiet|T01|fail|reset_quiet outputs not 0 before clock edge or during reset (errs=%0d)", err_preclk);

        // 2. Release all resets, run 2 forward beats and 1 backward beat to populate state & counters.
        @(negedge src_clk); src_rst_n = 1'b1;
        @(negedge dst_clk); dst_rst_n = 1'b1;
        @(negedge cfg_clk); cfg_rst_n = 1'b1;

        // Wait several cycles and verify no spurious handshake or counts after release.
        repeat (8) begin
            @(posedge dst_clk);
            #0.2;
            if (dst_req !== 1'b0 || rsp_ack !== 1'b0) err_post_release = err_post_release + 1;
            if (stat_fwd_beats !== 16'h0000 || stat_fwd_pkts !== 16'h0000 || stat_bwd_beats !== 16'h0000)
                err_post_release = err_post_release + 1;
            if (!check_no_z_any_output()) err_no_z = err_no_z + 1;
        end

        // Send 2 forward beats (2nd with last=1) in 2-phase mode so dst_req returns to 0 after 2 beats.
        @(negedge src_clk);
        fwd_in_valid = 1'b1;
        fwd_in_data  = 32'hA5A5_0001;
        fwd_in_last  = 1'b0;
        cyc = 0;
        while (cyc < 50 && !(fwd_in_ready === 1'b1)) begin
            @(posedge src_clk);
            cyc = cyc + 1;
        end
        if (fwd_in_ready === 1'b1) @(posedge src_clk);

        @(negedge src_clk);
        fwd_in_data = 32'hA5A5_0002;
        fwd_in_last = 1'b1;
        cyc = 0;
        while (cyc < 50 && !(fwd_in_ready === 1'b1)) begin
            @(posedge src_clk);
            cyc = cyc + 1;
        end
        if (fwd_in_ready === 1'b1) @(posedge src_clk);
        @(negedge src_clk);
        fwd_in_valid = 1'b0;

        // Acknowledge both forward beats on dst_clk.
        repeat (2) begin
            cyc = 0;
            while (cyc < 80 && (dst_req === dst_ack)) begin
                @(posedge dst_clk);
                #0.1;
                cyc = cyc + 1;
            end
            if (dst_req !== dst_ack) begin
                @(negedge dst_clk);
                dst_ack = dst_req;
                @(posedge dst_clk);
            end
        end

        // Wait until idle (stat_busy == 0) and counters updated.
        repeat (40) @(posedge cfg_clk);

        // 3. Assert async resets mid-cycle (away from clock edges) and check immediate quietness.
        #0.7;
        src_rst_n = 1'b0;
        dst_rst_n = 1'b0;
        cfg_rst_n = 1'b0;
        #0.5;
        if (!check_all_quiet_zero()) begin
            err_runtime_rst = err_runtime_rst + 1;
        end
        if (!check_no_z_any_output()) begin
            err_no_z = err_no_z + 1;
        end

        repeat (4) begin
            @(posedge cfg_clk);
            #0.2;
            if (!check_all_quiet_zero()) err_runtime_rst = err_runtime_rst + 1;
            if (!check_no_z_any_output()) err_no_z = err_no_z + 1;
        end

        if (err_runtime_rst == 0)
            $display("POINT|runtime_async_reset_quiet|T01|pass|all reset_quiet outputs immediately returned to 0 on async reset");
        else
            $display("POINT|runtime_async_reset_quiet|T01|fail|outputs did not immediately clear to 0 on async reset (errs=%0d)", err_runtime_rst);

        if (err_no_z == 0)
            $display("POINT|no_z_on_any_output|T01|pass|zero Z bits observed on all outputs");
        else
            $display("POINT|no_z_on_any_output|T01|fail|high-Z bits observed on outputs (errs=%0d)", err_no_z);

        if (err_post_release == 0)
            $display("POINT|post_release_no_spurious|T02|pass|no spurious dst_req/rsp_ack or stat increments after reset release");
        else
            $display("POINT|post_release_no_spurious|T02|fail|spurious activity observed after reset release (errs=%0d)", err_post_release);

        $finish;
    end
endmodule
