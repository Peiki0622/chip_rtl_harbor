`timescale 1ps/1ps

module case_xz_02_midpacket_reset_flush_recovery;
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

    task automatic push_s_flit(input int port, input logic [15:0] flit);
        int g;
        begin
            s_flit_t[port*16 +: 16] = flit;
            s_flit_f[port*16 +: 16] = ~flit;
            g = 0;
            while (s_ack[port] !== 1'b1 && g < 3000) begin #50; g++; end
            if (s_ack[port] !== 1'b1) begin fail_cnt++; if (fail_msg == "") fail_msg = "push s_ack=1 timeout"; end
            s_flit_t[port*16 +: 16] = 16'd0;
            s_flit_f[port*16 +: 16] = 16'd0;
            g = 0;
            while (s_ack[port] !== 1'b0 && g < 3000) begin #50; g++; end
            if (s_ack[port] !== 1'b0) begin fail_cnt++; if (fail_msg == "") fail_msg = "push s_ack=0 timeout"; end
        end
    endtask

    task automatic pop_m_flit(input int port, output logic [16:0] got);
        int g;
        begin
            g = 0;
            while (((m_flit_t[port*17 +: 17] ^ m_flit_f[port*17 +: 17]) !== 17'h1FFFF) && g < 4000) begin #50; g++; end
            if ((m_flit_t[port*17 +: 17] ^ m_flit_f[port*17 +: 17]) !== 17'h1FFFF) begin
                fail_cnt++;
                if (fail_msg == "") fail_msg = $sformatf("m_flit[%0d] valid timeout", port);
            end
            got = m_flit_t[port*17 +: 17];
            m_ack[port] = 1'b1;
            g = 0;
            while (((m_flit_t[port*17 +: 17] | m_flit_f[port*17 +: 17]) !== 17'd0) && g < 4000) begin #50; g++; end
            m_ack[port] = 1'b0;
            #100;
        end
    endtask

    task automatic pop_err_flit(output logic [9:0] got);
        int g;
        begin
            g = 0;
            while (((err_flit_t ^ err_flit_f) !== 10'h3FF) && g < 4000) begin #50; g++; end
            if ((err_flit_t ^ err_flit_f) !== 10'h3FF) begin
                fail_cnt++;
                if (fail_msg == "") fail_msg = "err_flit valid timeout";
            end
            got = err_flit_t;
            err_ack = 1'b1;
            g = 0;
            while (((err_flit_t | err_flit_f) !== 10'd0) && g < 4000) begin #50; g++; end
            err_ack = 1'b0;
            #100;
        end
    endtask

    initial begin
        logic [16:0] m_got;
        logic [9:0]  e_got;
        logic [7:0]  c8;

        rst_n = 1'b0; s_flit_t = '0; s_flit_f = '0; m_ack = '0; err_ack = 1'b0;
        mon_rst_en = 1'b1; mon_x_en = 1'b0; mon_proto_en = 1'b0;
        #600;
        mon_rst_en = 1'b0;
        rst_n = 1'b1;
        #600;
        mon_x_en = 1'b1; mon_proto_en = 1'b1;

        // 1. Lock port 2 from input 0 with 2 flits of an unfinished 5-flit packet (non-zero CRC = 8'hA5, 8'h5A)
        push_s_flit(0, pack_s_flit8(1'b1, 1'b0, 2'd2, 4'd7, 8'hA5));
        pop_m_flit(2, m_got);
        push_s_flit(0, pack_s_flit8(1'b0, 1'b0, 2'd2, 4'd7, 8'h5A));
        // Leave flit 1 sitting valid at m_flit[2] unacknowledged!

        // Also inject 2 flits of an unfinished 4-flit ttl==0 error packet on input 1
        push_s_flit(1, pack_s_flit8(1'b1, 1'b0, 2'd3, 4'd0, 8'h11));
        push_s_flit(1, pack_s_flit8(1'b0, 1'b0, 2'd3, 4'd0, 8'h22));
        #500;

        // 2. Assert async reset mid-packet, quiet inputs per ENV-002, then release!
        mon_proto_en = 1'b0;
        rst_n        = 1'b0;
        #500;
        mon_rst_en   = 1'b1;
        #300;
        mon_rst_en   = 1'b0;
        s_flit_t     = '0;
        s_flit_f     = '0;
        m_ack        = '0;
        err_ack      = 1'b0;
        #500;
        rst_n        = 1'b1;
        #500;
        mon_proto_en = 1'b1;

        // 3. Verify port 2 wormhole lock is completely cleared: input 3 sends 2-flit valid-CRC packet to port 2
        c8 = crc8_step_byte(8'h00, 8'h3C);
        push_s_flit(3, pack_s_flit8(1'b1, 1'b0, 2'd2, 4'd4, 8'h3C));
        pop_m_flit(2, m_got);
        if (m_got !== {1'b0, 1'b1, 1'b0, 2'd2, 4'd3, 8'h3C}) begin
            fail_cnt++;
            if (fail_msg == "") fail_msg = $sformatf("post-reset p3->p2 head mismatch: 0x%05x", m_got);
        end
        push_s_flit(3, pack_s_flit8(1'b0, 1'b1, 2'd2, 4'd4, c8));
        pop_m_flit(2, m_got);
        if (m_got !== {1'b1, 1'b0, 1'b1, 2'd2, 4'd4, c8}) begin
            fail_cnt++;
            if (fail_msg == "") fail_msg = $sformatf("post-reset p3->p2 tail mismatch: 0x%05x", m_got);
        end

        // 4. Verify input 0 CRC & route state are completely cleared: input 0 sends 2-flit valid-CRC packet to port 1
        c8 = crc8_step_byte(8'h00, 8'h96);
        push_s_flit(0, pack_s_flit8(1'b1, 1'b0, 2'd1, 4'd9, 8'h96));
        pop_m_flit(1, m_got);
        if (m_got !== {1'b0, 1'b1, 1'b0, 2'd1, 4'd8, 8'h96}) begin
            fail_cnt++;
            if (fail_msg == "") fail_msg = $sformatf("post-reset p0->p1 head mismatch: 0x%05x", m_got);
        end
        push_s_flit(0, pack_s_flit8(1'b0, 1'b1, 2'd1, 4'd9, c8));
        pop_m_flit(1, m_got);
        if (m_got !== {1'b1, 1'b0, 1'b1, 2'd1, 4'd9, c8}) begin
            fail_cnt++;
            if (fail_msg == "") fail_msg = $sformatf("post-reset p0->p1 tail/CRC mismatch: 0x%05x", m_got);
        end

        // 5. Verify input 1 error counter is completely cleared: send 3-flit ttl==0 packet -> flit_cnt_m1 must be 2!
        push_s_flit(1, pack_s_flit8(1'b1, 1'b0, 2'd0, 4'd0, 8'hAA));
        push_s_flit(1, pack_s_flit8(1'b0, 1'b0, 2'd0, 4'd0, 8'hBB));
        push_s_flit(1, pack_s_flit8(1'b0, 1'b1, 2'd0, 4'd0, 8'hCC));
        pop_err_flit(e_got);
        if (e_got !== {2'd1, 2'd0, 2'b01, 4'd2}) begin
            fail_cnt++;
            if (fail_msg == "") fail_msg = $sformatf("post-reset err_flit mismatch: got 0x%03x exp 0x112", e_got);
        end

        if (z_err != 0 || x_err != 0 || rst_err != 0 || code11_err != 0 || haz_err != 0) begin
            fail_cnt++;
            if (fail_msg == "") fail_msg = $sformatf("mon errs z=%0d x=%0d r=%0d c11=%0d h=%0d", z_err, x_err, rst_err, code11_err, haz_err);
        end

        if (fail_cnt == 0)
            $display("POINT|XZ-T03|T03|pass|mid-wormhole and mid-drain async reset cleanly flushed lock, CRC, and flit_cnt_m1");
        else
            $display("POINT|XZ-T03|T03|fail|%s (fails=%0d)", fail_msg, fail_cnt);
        $finish;
    end
endmodule
