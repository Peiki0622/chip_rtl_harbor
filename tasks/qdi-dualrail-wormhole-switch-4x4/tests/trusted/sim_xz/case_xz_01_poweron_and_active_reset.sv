`timescale 1ps/1ps

module case_xz_01_poweron_and_active_reset;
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

    task automatic check_all_zero(input string tag);
        if (s_ack !== 4'b0000 || m_flit_t !== 68'd0 || m_flit_f !== 68'd0 ||
            err_flit_t !== 10'd0 || err_flit_f !== 10'd0) begin
            fail_cnt++;
            if (fail_msg == "") fail_msg = $sformatf("%s: outputs not Spacer/0 under rst_n=0", tag);
        end
    endtask

    initial begin
        mon_rst_en   = 1'b0;
        mon_x_en     = 1'b0;
        mon_proto_en = 1'b0;

        // 1. Power-on with X inputs while rst_n == 0
        rst_n    = 1'b0;
        s_flit_t = 64'hx;
        s_flit_f = 64'hx;
        m_ack    = 4'hx;
        err_ack  = 1'bx;
        #500;
        mon_rst_en = 1'b1;
        #500;
        check_all_zero("poweron_x_inputs");

        // 2. Active valid dual-rail inputs and high acks while rst_n == 0
        s_flit_t = {4{16'hE5A5}};
        s_flit_f = {4{~16'hE5A5}};
        m_ack    = 4'b1111;
        err_ack  = 1'b1;
        #500;
        check_all_zero("poweron_active_inputs");

        // 3. Quiet inputs per ENV-002 and release rst_n
        mon_rst_en = 1'b0;
        s_flit_t   = 64'd0;
        s_flit_f   = 64'd0;
        m_ack      = 4'b0000;
        err_ack    = 1'b0;
        #500;
        rst_n        = 1'b1;
        #500;
        mon_x_en     = 1'b1;
        mon_proto_en = 1'b1;
        #500;

        // 4. Mid-Phase-1 async reset (only 8 of 16 bits arrived on port 0)
        s_flit_t[7:0] = 8'hAA;
        s_flit_f[7:0] = ~8'hAA;
        #500;
        mon_proto_en = 1'b0;
        rst_n        = 1'b0;
        #500;
        mon_rst_en   = 1'b1;
        #200;
        check_all_zero("mid_phase1_rst");

        // Recover cleanly
        mon_rst_en = 1'b0;
        s_flit_t   = 64'd0;
        s_flit_f   = 64'd0;
        #500;
        rst_n        = 1'b1;
        #500;
        mon_proto_en = 1'b1;

        // 5. Mid-Phase-2 & Mid-Phase-3 async reset (m_flit valid with m_ack == 1 frozen high, NO m_ack toggle!)
        begin
            logic [15:0] flit;
            integer guard;
            flit = pack_s_flit8(1'b1, 1'b1, 2'd1, 4'd5, 8'h00);
            s_flit_t[0 +: 16] = flit;
            s_flit_f[0 +: 16] = ~flit;
            guard = 0;
            while (s_ack[0] !== 1'b1 && guard < 2000) begin #50; guard++; end
            if (s_ack[0] !== 1'b1) begin fail_cnt++; if (fail_msg == "") fail_msg = "s_ack[0] timeout"; end
            guard = 0;
            while (((m_flit_t[17 +: 17] ^ m_flit_f[17 +: 17]) !== 17'h1FFFF) && guard < 2000) begin #50; guard++; end
            if ((m_flit_t[17 +: 17] ^ m_flit_f[17 +: 17]) !== 17'h1FFFF) begin
                fail_cnt++;
                if (fail_msg == "") fail_msg = "m_flit[1] never became valid";
            end
            // Freeze m_ack[1] = 1 AND keep s_flit[0] active, then assert rst_n = 0 WITHOUT dropping m_ack[1]!
            m_ack[1] = 1'b1;
            #300;
            mon_proto_en = 1'b0;
            rst_n        = 1'b0;
            #500;
            mon_rst_en   = 1'b1;
            #200;
            check_all_zero("mid_phase3_frozen_mack_rst");
        end

        if (z_err != 0) begin fail_cnt++; if (fail_msg == "") fail_msg = $sformatf("z_err=%0d", z_err); end
        if (x_err != 0) begin fail_cnt++; if (fail_msg == "") fail_msg = $sformatf("x_err=%0d", x_err); end
        if (rst_err != 0) begin fail_cnt++; if (fail_msg == "") fail_msg = $sformatf("rst_err=%0d", rst_err); end
        if (code11_err != 0) begin fail_cnt++; if (fail_msg == "") fail_msg = $sformatf("code11_err=%0d", code11_err); end
        if (haz_err != 0) begin fail_cnt++; if (fail_msg == "") fail_msg = $sformatf("haz_err=%0d", haz_err); end

        if (fail_cnt == 0)
            $display("POINT|XZ-T02|T02|pass|power-on X, active-input reset, and mid-phase frozen-ack reset all immediately Spacer with 0 X/Z");
        else
            $display("POINT|XZ-T02|T02|fail|%s (fails=%0d)", fail_msg, fail_cnt);
        $finish;
    end
endmodule
