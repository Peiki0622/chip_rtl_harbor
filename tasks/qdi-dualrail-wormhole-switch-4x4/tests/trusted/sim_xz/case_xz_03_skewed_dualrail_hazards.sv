`timescale 1ps/1ps

module case_xz_03_skewed_dualrail_hazards;
    import xz_tb_pkg::*;

    logic        rst_n;
    logic [63:0] s_flit_t, s_flit_f;
    logic [3:0]  s_ack;
    logic [67:0] m_flit_t, m_flit_f;
    logic [3:0]  m_ack;
    logic [9:0]  err_flit_t, err_flit_f;
    logic        err_ack;
    logic        mon_rst_en, mon_x_en, mon_proto_en;
    integer      z_err, x_err, rst_err, code11_err, haz_err;

    xz_harness u_h (
        .rst_n(rst_n), .s_flit_t(s_flit_t), .s_flit_f(s_flit_f), .s_ack(s_ack),
        .m_flit_t(m_flit_t), .m_flit_f(m_flit_f), .m_ack(m_ack),
        .err_flit_t(err_flit_t), .err_flit_f(err_flit_f), .err_ack(err_ack),
        .mon_rst_en(mon_rst_en), .mon_x_en(mon_x_en), .mon_proto_en(mon_proto_en),
        .z_err_cnt(z_err), .x_err_cnt(x_err), .rst_err_cnt(rst_err),
        .code11_err_cnt(code11_err), .hazard_err_cnt(haz_err)
    );

    integer fail_cnt = 0;
    string  fail_msg = "";
    integer m_rx_cnt[4];
    integer err_rx_cnt = 0;

    // Drive a single 16-bit flit on port `p` with extreme per-bit arrival skew and return-to-zero skew!
    task automatic send_skewed_flit(input int p, input logic [15:0] flit, input int mode);
        int b, idx, g;
        begin
            // Phase 1: skewed bit-by-bit assertion; hold the final bit back by 300ps to catch premature s_ack!
            for (b = 0; b < 16; b++) begin
                idx = (mode == 0) ? b : (15 - b); // mode 0: data first, sop last; mode 1: sop first, data[0] last!
                if (b == 15) #300;
                else         #23;
                if (s_ack[p] !== 1'b0) begin
                    fail_cnt++;
                    if (fail_msg == "") fail_msg = $sformatf("port %0d premature s_ack=1 before bit %0d arrived", p, idx);
                end
                if (flit[idx]) s_flit_t[p*16 + idx] = 1'b1;
                else           s_flit_f[p*16 + idx] = 1'b1;
            end
            g = 0;
            while (s_ack[p] !== 1'b1 && g < 6000) begin #50; g++; end
            if (s_ack[p] !== 1'b1) begin
                fail_cnt++;
                if (fail_msg == "") fail_msg = $sformatf("port %0d s_ack=1 timeout", p);
            end

            // Phase 3: skewed bit-by-bit return-to-zero; hold final bit valid 300ps to catch premature s_ack=0!
            for (b = 0; b < 16; b++) begin
                idx = (mode == 0) ? (15 - b) : b;
                if (b == 15) #300;
                else         #19;
                if (s_ack[p] !== 1'b1) begin
                    fail_cnt++;
                    if (fail_msg == "") fail_msg = $sformatf("port %0d premature s_ack=0 while bit %0d still valid", p, idx);
                end
                s_flit_t[p*16 + idx] = 1'b0;
                s_flit_f[p*16 + idx] = 1'b0;
            end
            g = 0;
            while (s_ack[p] !== 1'b0 && g < 6000) begin #50; g++; end
            if (s_ack[p] !== 1'b0) begin
                fail_cnt++;
                if (fail_msg == "") fail_msg = $sformatf("port %0d s_ack=0 timeout", p);
            end
        end
    endtask

    // Downstream reactive 4-phase receivers with skewed response latencies
    genvar jg;
    generate
        for (jg = 0; jg < 4; jg++) begin : g_m_rx
            initial begin
                m_rx_cnt[jg] = 0;
                while (rst_n !== 1'b1) #20;
                forever begin
                    while ((m_flit_t[jg*17 +: 17] ^ m_flit_f[jg*17 +: 17]) !== 17'h1FFFF) #20;
                    #(80 + jg * 47);
                    // Verify tail CRC is 1 on all legal packets sent in this test
                    if (m_flit_t[jg*17 + 14] === 1'b1 && m_flit_t[jg*17 + 16] !== 1'b1) begin
                        fail_cnt++;
                        if (fail_msg == "") fail_msg = $sformatf("m_flit[%0d] tail crc_ok!=1", jg);
                    end
                    m_rx_cnt[jg] = m_rx_cnt[jg] + 1;
                    m_ack[jg] = 1'b1;
                    while ((m_flit_t[jg*17 +: 17] | m_flit_f[jg*17 +: 17]) !== 17'd0) #20;
                    #(60 + jg * 31);
                    m_ack[jg] = 1'b0;
                end
            end
        end
    endgenerate

    initial begin
        while (rst_n !== 1'b1) #20;
        forever begin
            while ((err_flit_t ^ err_flit_f) !== 10'h3FF) #20;
            #110;
            err_rx_cnt = err_rx_cnt + 1;
            err_ack = 1'b1;
            while ((err_flit_t | err_flit_f) !== 10'd0) #20;
            #75;
            err_ack = 1'b0;
        end
    end

    task automatic run_port_traffic(input int p);
        logic [7:0] d0, d1, c8;
        logic [1:0] dst;
        int pkt;
        begin
            // Send 3 multi-flit wormhole packets (pkt 0: simultaneous 4-way contention on port 1; pkt 1..2: permutation) + 1 error packet
            for (pkt = 0; pkt < 3; pkt = pkt + 1) begin
                dst = (pkt == 0) ? 2'd1 : ((p + pkt + 1) & 3);
                d0  = ((p << 5) ^ (pkt * 8'h37) ^ 8'hA5) & 8'hFF;
                d1  = ((p << 3) ^ (pkt * 8'h5D) ^ 8'h6C) & 8'hFF;
                c8  = crc8_step_byte(crc8_step_byte(8'h00, d0), d1);
                send_skewed_flit(p, pack_s_flit8(1'b1, 1'b0, dst, 4'd6, d0), pkt & 1);
                send_skewed_flit(p, pack_s_flit8(1'b0, 1'b0, dst, 4'd6, d1), (pkt + 1) & 1);
                send_skewed_flit(p, pack_s_flit8(1'b0, 1'b1, dst, 4'd6, c8), pkt & 1);
            end
            // 2-flit ttl==0 error packet
            send_skewed_flit(p, pack_s_flit8(1'b1, 1'b0, p[1:0], 4'd0, 8'hDE), 0);
            send_skewed_flit(p, pack_s_flit8(1'b0, 1'b1, p[1:0], 4'd0, 8'hAD), 1);
        end
    endtask

    initial begin
        string pt_id;
        int total_m, g;
        if (!$value$plusargs("POINT_ID=%s", pt_id)) pt_id = "XZ-T01-SKEW";

        rst_n = 1'b0; s_flit_t = '0; s_flit_f = '0; m_ack = '0; err_ack = 1'b0;
        mon_rst_en = 1'b0; mon_x_en = 1'b0; mon_proto_en = 1'b0;
        #200;
        mon_rst_en = 1'b1;
        #600;
        mon_rst_en = 1'b0;
        rst_n = 1'b1;
        #800;
        mon_x_en = 1'b1; mon_proto_en = 1'b1;

        fork
            run_port_traffic(0);
            run_port_traffic(1);
            run_port_traffic(2);
            run_port_traffic(3);
        join

        // Wait for all 36 legal flits (4 ports * 3 pkts * 3 flits) and 4 error audit frames to drain
        g = 0;
        while (((m_rx_cnt[0] + m_rx_cnt[1] + m_rx_cnt[2] + m_rx_cnt[3]) < 36 || err_rx_cnt < 4) && g < 10000) begin
            #100;
            g++;
        end
        #1000;

        total_m = m_rx_cnt[0] + m_rx_cnt[1] + m_rx_cnt[2] + m_rx_cnt[3];
        if (total_m != 36 || err_rx_cnt != 4) begin
            fail_cnt++;
            if (fail_msg == "") fail_msg = $sformatf("drained m=%0d/36 err=%0d/4", total_m, err_rx_cnt);
        end
        if (z_err != 0 || x_err != 0 || rst_err != 0 || code11_err != 0 || haz_err != 0) begin
            fail_cnt++;
            if (fail_msg == "") fail_msg = $sformatf("mon errs z=%0d x=%0d r=%0d c11=%0d h=%0d", z_err, x_err, rst_err, code11_err, haz_err);
        end

        if (fail_cnt == 0)
            $display("POINT|%s|T01|pass|36 skewed wormhole flits + 4 err frames passed with 0 2'b11/glitch/X/Z errors", pt_id);
        else
            $display("POINT|%s|T01|fail|%s (fails=%0d)", pt_id, fail_msg, fail_cnt);
        $finish;
    end
endmodule
