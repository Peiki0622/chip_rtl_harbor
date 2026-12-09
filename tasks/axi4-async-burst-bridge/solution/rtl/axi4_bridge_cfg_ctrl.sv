// ============================================================================
// 模块：axi4_bridge_cfg_ctrl
// 功能：cfg_clk 域静默排空格雷码纪元状态机、忙/静默互斥状态输出、
//       跨时钟域遥测事件逐拍脉冲上报及 16-bit 同步优先清零饱和计数器。
// ============================================================================
module axi4_bridge_cfg_ctrl (
    // cfg_clk 域时钟与复位
    input  logic        cfg_clk,             // 配置与遥测异步时钟，上升沿采样
    input  logic        cfg_rst_n,           // cfg_clk 域低有效异步复位

    // cfg_clk 域顶层控制输入与状态/遥测输出
    input  logic        cfg_quiesce_req,     // 电平型静默排空请求
    input  logic        cfg_stat_clr,        // 单拍计数器同步优先清零输入
    output logic        stat_quiesced,       // 静默排空完成状态输出
    output logic        stat_busy,           // 在途事务忙状态输出
    output logic        stat_wr_done_pulse,  // 写事务完成单拍脉冲输出
    output logic        stat_rd_done_pulse,  // 读事务完成单拍脉冲输出
    output logic        stat_err_resp_pulse, // 非 OKAY 响应错误单拍脉冲输出
    output logic [15:0] stat_wr_cnt,         // 写完成 16-bit 饱和计数器输出
    output logic [15:0] stat_rd_cnt,         // 读完成 16-bit 饱和计数器输出
    output logic [15:0] stat_err_cnt,        // 错误响应 16-bit 饱和计数器输出

    // 已同步至 cfg_clk 域的三路单向 4-bit 格雷码遥测事件计数接口
    input  logic [3:0]  wr_ev_gray_cfg,      // 已同步写完成事件格雷码计数
    input  logic [3:0]  rd_ev_gray_cfg,      // 已同步读完成事件格雷码计数
    input  logic [3:0]  err_ev_gray_cfg,     // 已同步错误响应事件格雷码计数
    output logic        cfg_ev_zero_o,       // 三路已同步事件格雷码计数均已归零标志

    // 与 s_clk 域的静默纪元、忙状态及链路运行标志接口
    output logic [2:0]  cfg_qstate_gray_o,   // cfg_clk 域寄存直出的静默请求格雷码纪元
    output logic        cfg_qstate_zero_o,   // cfg_qstate 格雷码已归零标志
    input  logic [2:0]  s_qack_gray_cfg,     // 已同步至 cfg_clk 域的静默确认格雷码纪元
    input  logic        s_busy_cfg,          // 已同步至 cfg_clk 域的 s_clk 忙标志
    input  logic        scfg_link_run,       // s_clk <-> cfg_clk 链路运行标志
    input  logic        scfg_link_ready      // s_clk <-> cfg_clk 链路就绪或运行标志
);
    localparam [2:0]  QDIFF_LIMIT = 3'd4;     // 请求纪元领先确认纪元的最大允许差值，防止 3-bit 回绕冲突
    localparam [15:0] CNT_SAT_MAX = 16'hFFFF; // 16-bit 饱和计数器最大值（F15）

    // 静默请求格雷码纪元寄存器
    logic [2:0] cfg_qstate_gray_q;

    // 状态、事件脉冲与饱和计数器输出寄存器
    logic        stat_quiesced_q;
    logic        stat_busy_q;
    logic        stat_wr_done_pulse_q;
    logic        stat_rd_done_pulse_q;
    logic        stat_err_resp_pulse_q;
    logic [15:0] stat_wr_cnt_q;
    logic [15:0] stat_rd_cnt_q;
    logic [15:0] stat_err_cnt_q;
    logic [3:0]  wr_ev_seen_q;
    logic [3:0]  rd_ev_seen_q;
    logic [3:0]  err_ev_seen_q;
    logic [5:0]  wr_ev_pend_q;
    logic [5:0]  rd_ev_pend_q;
    logic [5:0]  err_ev_pend_q;

    // 组合逻辑信号
    logic [2:0] cfg_qstate_bin;
    logic [2:0] s_qack_bin;
    logic [2:0] cfg_qdiff;
    logic       cfg_qreq_want;
    logic       cfg_qstate_step;
    logic [2:0] cfg_qstate_bin_next;
    logic [2:0] cfg_qstate_gray_next;
    logic [3:0] wr_ev_bin;
    logic [3:0] rd_ev_bin;
    logic [3:0] err_ev_bin;
    logic [3:0] wr_ev_delta;
    logic [3:0] rd_ev_delta;
    logic [3:0] err_ev_delta;
    logic [6:0] wr_ev_sum;
    logic [6:0] rd_ev_sum;
    logic [6:0] err_ev_sum;
    logic       ev_wr_done;
    logic       ev_rd_done;
    logic       err_ev_fire;
    logic [5:0] wr_ev_pend_next;
    logic [5:0] rd_ev_pend_next;
    logic [5:0] err_ev_pend_next;

    always_comb begin
        // 格雷码静默请求/确认纪元转二进制
        cfg_qstate_bin[2] = cfg_qstate_gray_q[2];
        cfg_qstate_bin[1] = cfg_qstate_gray_q[2] ^ cfg_qstate_gray_q[1];
        cfg_qstate_bin[0] = cfg_qstate_gray_q[2] ^ cfg_qstate_gray_q[1] ^ cfg_qstate_gray_q[0];
        s_qack_bin[2]     = s_qack_gray_cfg[2];
        s_qack_bin[1]     = s_qack_gray_cfg[2] ^ s_qack_gray_cfg[1];
        s_qack_bin[0]     = s_qack_gray_cfg[2] ^ s_qack_gray_cfg[1] ^ s_qack_gray_cfg[0];
        cfg_qdiff         = cfg_qstate_bin - s_qack_bin;

        // F17 顺序保证：当 stat_quiesced_q 为高时，即使 cfg_quiesce_req 刚拉低，本拍仍保持奇数纪元，
        // 直至下一拍 stat_quiesced_q 已为低且 cfg_quiesce_req 为低时才切换至偶数纪元解除封闭
        cfg_qreq_want = cfg_quiesce_req || stat_quiesced_q;

        // 始终单调 +1 格雷码递增，链路重建期前向回绕至 0
        if (!scfg_link_run) begin
            cfg_qstate_step = (cfg_qstate_gray_q != 3'd0);
        end else begin
            cfg_qstate_step = (cfg_qstate_bin[0] != cfg_qreq_want) && (cfg_qdiff < QDIFF_LIMIT);
        end
        cfg_qstate_bin_next  = cfg_qstate_bin + {2'd0, cfg_qstate_step};
        cfg_qstate_gray_next = (cfg_qstate_bin_next >> 1) ^ cfg_qstate_bin_next;

        // 三路单向 4-bit 格雷码事件计数解码与逐拍脉冲拆分（T07、T11）
        wr_ev_bin[3]  = wr_ev_gray_cfg[3];
        wr_ev_bin[2]  = wr_ev_gray_cfg[3] ^ wr_ev_gray_cfg[2];
        wr_ev_bin[1]  = wr_ev_gray_cfg[3] ^ wr_ev_gray_cfg[2] ^ wr_ev_gray_cfg[1];
        wr_ev_bin[0]  = wr_ev_gray_cfg[3] ^ wr_ev_gray_cfg[2] ^ wr_ev_gray_cfg[1] ^ wr_ev_gray_cfg[0];

        rd_ev_bin[3]  = rd_ev_gray_cfg[3];
        rd_ev_bin[2]  = rd_ev_gray_cfg[3] ^ rd_ev_gray_cfg[2];
        rd_ev_bin[1]  = rd_ev_gray_cfg[3] ^ rd_ev_gray_cfg[2] ^ rd_ev_gray_cfg[1];
        rd_ev_bin[0]  = rd_ev_gray_cfg[3] ^ rd_ev_gray_cfg[2] ^ rd_ev_gray_cfg[1] ^ rd_ev_gray_cfg[0];

        err_ev_bin[3] = err_ev_gray_cfg[3];
        err_ev_bin[2] = err_ev_gray_cfg[3] ^ err_ev_gray_cfg[2];
        err_ev_bin[1] = err_ev_gray_cfg[3] ^ err_ev_gray_cfg[2] ^ err_ev_gray_cfg[1];
        err_ev_bin[0] = err_ev_gray_cfg[3] ^ err_ev_gray_cfg[2] ^ err_ev_gray_cfg[1] ^ err_ev_gray_cfg[0];

        wr_ev_delta  = scfg_link_run ? (wr_ev_bin  - wr_ev_seen_q)  : 4'd0;
        rd_ev_delta  = scfg_link_run ? (rd_ev_bin  - rd_ev_seen_q)  : 4'd0;
        err_ev_delta = scfg_link_run ? (err_ev_bin - err_ev_seen_q) : 4'd0;

        wr_ev_sum    = {1'b0, wr_ev_pend_q}  + {3'd0, wr_ev_delta};
        rd_ev_sum    = {1'b0, rd_ev_pend_q}  + {3'd0, rd_ev_delta};
        err_ev_sum   = {1'b0, err_ev_pend_q} + {3'd0, err_ev_delta};

        ev_wr_done   = scfg_link_run && (wr_ev_sum  != 7'd0);
        ev_rd_done   = scfg_link_run && (rd_ev_sum  != 7'd0);
        err_ev_fire  = scfg_link_run && (err_ev_sum != 7'd0);

        if (!scfg_link_run || (wr_ev_sum <= 7'd1)) begin
            wr_ev_pend_next = 6'd0;
        end else if (wr_ev_sum > 7'd64) begin
            wr_ev_pend_next = 6'h3F;
        end else begin
            wr_ev_pend_next = wr_ev_sum[5:0] - 6'd1;
        end

        if (!scfg_link_run || (rd_ev_sum <= 7'd1)) begin
            rd_ev_pend_next = 6'd0;
        end else if (rd_ev_sum > 7'd64) begin
            rd_ev_pend_next = 6'h3F;
        end else begin
            rd_ev_pend_next = rd_ev_sum[5:0] - 6'd1;
        end

        if (!scfg_link_run || (err_ev_sum <= 7'd1)) begin
            err_ev_pend_next = 6'd0;
        end else if (err_ev_sum > 7'd64) begin
            err_ev_pend_next = 6'h3F;
        end else begin
            err_ev_pend_next = err_ev_sum[5:0] - 6'd1;
        end
    end

    // 时序段 1：静默请求格雷码纪元寄存器
    always_ff @(posedge cfg_clk or negedge cfg_rst_n) begin
        if (!cfg_rst_n) begin
            cfg_qstate_gray_q <= 3'd0;
        end else begin
            cfg_qstate_gray_q <= cfg_qstate_gray_next;
        end
    end

    // 时序段 2：stat_busy 与 stat_quiesced 互斥状态寄存器（F11、F12、T10）
    always_ff @(posedge cfg_clk or negedge cfg_rst_n) begin
        if (!cfg_rst_n) begin
            stat_busy_q     <= 1'b0;
            stat_quiesced_q <= 1'b0;
        end else if (!scfg_link_run) begin
            stat_busy_q     <= 1'b0;
            stat_quiesced_q <= 1'b0;
        end else begin
            stat_busy_q <= s_busy_cfg;

            if (!cfg_quiesce_req) begin
                stat_quiesced_q <= 1'b0;
            end else if (stat_busy_q || s_busy_cfg) begin
                stat_quiesced_q <= 1'b0;
            end else if (cfg_qstate_bin[0] && (s_qack_gray_cfg == cfg_qstate_gray_q)) begin
                stat_quiesced_q <= 1'b1;
            end
        end
    end

    // 时序段 3：遥测事件单拍脉冲与 16-bit 同步优先清零饱和计数器（F13~F16、T07）
    always_ff @(posedge cfg_clk or negedge cfg_rst_n) begin
        if (!cfg_rst_n) begin
            stat_wr_done_pulse_q  <= 1'b0;
            stat_rd_done_pulse_q  <= 1'b0;
            stat_err_resp_pulse_q <= 1'b0;
            stat_wr_cnt_q         <= 16'd0;
            stat_rd_cnt_q         <= 16'd0;
            stat_err_cnt_q        <= 16'd0;
            wr_ev_seen_q          <= 4'd0;
            rd_ev_seen_q          <= 4'd0;
            err_ev_seen_q         <= 4'd0;
            wr_ev_pend_q          <= 6'd0;
            rd_ev_pend_q          <= 6'd0;
            err_ev_pend_q         <= 6'd0;
        end else begin
            stat_wr_done_pulse_q  <= ev_wr_done;
            stat_rd_done_pulse_q  <= ev_rd_done;
            stat_err_resp_pulse_q <= err_ev_fire;
            wr_ev_seen_q          <= scfg_link_run ? wr_ev_bin  : 4'd0;
            rd_ev_seen_q          <= scfg_link_run ? rd_ev_bin  : 4'd0;
            err_ev_seen_q         <= scfg_link_run ? err_ev_bin : 4'd0;
            wr_ev_pend_q          <= wr_ev_pend_next;
            rd_ev_pend_q          <= rd_ev_pend_next;
            err_ev_pend_q         <= err_ev_pend_next;

            if (cfg_stat_clr) begin
                stat_wr_cnt_q  <= 16'd0;
                stat_rd_cnt_q  <= 16'd0;
                stat_err_cnt_q <= 16'd0;
            end else begin
                if (ev_wr_done && (stat_wr_cnt_q != CNT_SAT_MAX)) begin
                    stat_wr_cnt_q <= stat_wr_cnt_q + 16'd1;
                end
                if (ev_rd_done && (stat_rd_cnt_q != CNT_SAT_MAX)) begin
                    stat_rd_cnt_q <= stat_rd_cnt_q + 16'd1;
                end
                if (err_ev_fire && (stat_err_cnt_q != CNT_SAT_MAX)) begin
                    stat_err_cnt_q <= stat_err_cnt_q + 16'd1;
                end
            end
        end
    end

    // 输出端口本地低有效复位即时归零门控（T01）
    assign stat_quiesced       = cfg_rst_n ? stat_quiesced_q       : 1'b0;
    assign stat_busy           = cfg_rst_n ? stat_busy_q           : 1'b0;
    assign stat_wr_done_pulse  = cfg_rst_n ? stat_wr_done_pulse_q  : 1'b0;
    assign stat_rd_done_pulse  = cfg_rst_n ? stat_rd_done_pulse_q  : 1'b0;
    assign stat_err_resp_pulse = cfg_rst_n ? stat_err_resp_pulse_q : 1'b0;
    assign stat_wr_cnt         = cfg_rst_n ? stat_wr_cnt_q         : 16'd0;
    assign stat_rd_cnt         = cfg_rst_n ? stat_rd_cnt_q         : 16'd0;
    assign stat_err_cnt        = cfg_rst_n ? stat_err_cnt_q        : 16'd0;

    assign cfg_ev_zero_o       = (wr_ev_gray_cfg == 4'd0) && (rd_ev_gray_cfg == 4'd0) && (err_ev_gray_cfg == 4'd0);
    assign cfg_qstate_gray_o   = cfg_qstate_gray_q;
    assign cfg_qstate_zero_o   = (cfg_qstate_gray_q == 3'd0) && (s_qack_gray_cfg == 3'd0);
endmodule
