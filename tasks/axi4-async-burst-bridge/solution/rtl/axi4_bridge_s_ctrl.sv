// ============================================================================
// 模块：axi4_bridge_s_ctrl
// 功能：s_clk 域上游 AXI4 控制、写/读在途事务跟踪、W 先于 AW 处理、
//       静默地址通道封闭与格雷码确认、按 RID 读错误聚合及本地事件缓存。
// ============================================================================
module axi4_bridge_s_ctrl #(
    parameter integer ID_W = 3 // AXI4 事务 ID 位宽（比特，合法取值 2/3/4）
) (
    // s_clk 域时钟与复位
    input  logic            s_clk,              // 上游从接口异步时钟，上升沿采样
    input  logic            s_rst_n,            // s_clk 域低有效异步复位

    // 上游 AXI4 五通道握手与响应监控接口
    input  logic            s_awvalid,          // 上游写地址有效
    output logic            s_awready,          // 上游写地址寄存就绪输出
    input  logic            s_wvalid,           // 上游写数据有效
    input  logic            s_wlast,            // 上游写数据末拍标记
    output logic            s_wready,           // 上游写数据寄存就绪输出
    input  logic            s_bvalid,           // 上游写响应有效（来自 B 异步 FIFO）
    input  logic            s_bready,           // 上游写响应外部就绪
    input  logic [1:0]      s_bresp,            // 上游写响应状态（2'b00 为 OKAY）
    input  logic            s_arvalid,          // 上游读地址有效
    output logic            s_arready,          // 上游读地址寄存就绪输出
    input  logic            s_rvalid,           // 上游读数据有效（来自 R 异步 FIFO）
    input  logic            s_rready,           // 上游读数据外部就绪
    input  logic [ID_W-1:0] s_rid,              // 上游读数据事务 ID
    input  logic [1:0]      s_rresp,            // 上游读数据响应状态（2'b00 为 OKAY）
    input  logic            s_rlast,            // 上游读数据末拍标记

    // 与数据通道异步 FIFO 的写控制接口
    output logic            aw_wr_push,         // AW 异步 FIFO 入队脉冲
    input  logic            aw_wr_full_next,    // AW 异步 FIFO 下一拍不可写标志
    output logic            w_wr_push,          // W 异步 FIFO 入队脉冲
    input  logic            w_wr_full_next,     // W 异步 FIFO 下一拍不可写标志
    output logic            ar_wr_push,         // AR 异步 FIFO 入队脉冲
    input  logic            ar_wr_full_next,    // AR 异步 FIFO 下一拍不可写标志

    // 与 cfg_clk 域的单向 4-bit 格雷码遥测事件计数接口（s_clk -> cfg_clk）
    output logic [3:0]      wr_ev_gray_o,       // 写完成事件单调格雷码计数（寄存直出）
    output logic [3:0]      rd_ev_gray_o,       // 读完成事件单调格雷码计数（寄存直出）
    output logic [3:0]      err_ev_gray_o,      // 错误响应事件单调格雷码计数（寄存直出）
    output logic            ev_zero_o,          // 三路事件格雷码计数均已归零标志

    // 静默排空格雷码纪元同步接口、忙状态与链路运行标志
    input  logic [2:0]      cfg_qstate_gray_s,  // 已同步至 s_clk 域的静默请求格雷码纪元
    output logic [2:0]      s_qack_gray_o,      // s_clk 域寄存直出的静默确认格雷码纪元
    output logic            s_qack_zero_o,      // s_qack 格雷码已归零标志
    output logic            s_busy_o,           // s_clk 域寄存直出的在途事务忙标志
    input  logic            sm_link_run,        // s_clk <-> m_clk 链路运行标志
    input  logic            scfg_link_run       // s_clk <-> cfg_clk 链路运行标志
);
    localparam integer NUM_IDS      = (1 << ID_W); // 读事务 ID 空间总数，由 ID_W 派生（4/8/16）
    localparam [7:0]   MAX_INFLIGHT = 8'd64;       // 单方向最大并发在途事务上限，严格小于 128 保证 8-bit 差值无符号歧义
    localparam [1:0]   RESP_OKAY    = 2'b00;       // AXI4 规范定义的 OKAY 响应编码
    localparam [5:0]   EV_PEND_MAX  = 6'h3F;       // 本地事件待发计数饱和上限（63，远高于 ENV-007 32 拍突发界）

    // ------------------------------------------------------------------------
    // 在途事务计数与握手就绪寄存器
    // ------------------------------------------------------------------------
    logic [7:0] wr_aw_cnt_q;
    logic [7:0] wr_wstart_cnt_q;
    logic [7:0] wr_b_cnt_q;
    logic       w_in_burst_q;
    logic [7:0] rd_ar_cnt_q;
    logic [7:0] rd_rlast_cnt_q;
    logic       s_awready_q;
    logic       s_wready_q;
    logic       s_arready_q;
    logic       s_busy_q;

    // ------------------------------------------------------------------------
    // 静默确认格雷码计数寄存器
    // ------------------------------------------------------------------------
    logic [2:0] s_qack_gray_q;

    // ------------------------------------------------------------------------
    // 按 RID 跟踪的读事务错误粘滞寄存器与三路 4-bit 格雷码事件计数
    // ------------------------------------------------------------------------
    logic [NUM_IDS-1:0] rd_err_sticky_q;
    logic [3:0]         wr_ev_gray_q;
    logic [3:0]         rd_ev_gray_q;
    logic [3:0]         err_ev_gray_q;
    logic [5:0]         err_ev_pend_q;

    // ------------------------------------------------------------------------
    // 组合逻辑：静默请求解码、事务计数推进、就绪与事件生成
    // ------------------------------------------------------------------------
    logic [2:0] s_qstate_bin;
    logic       s_qreq;
    logic [2:0] s_qdiff;

    logic       s_aw_fire;
    logic       s_w_fire;
    logic       s_w_first;
    logic       s_b_fire;
    logic       s_ar_fire;
    logic       s_r_fire;
    logic       s_rlast_fire;

    logic [7:0] aw_minus_wstart_now;
    logic       w_ahead_aw_now;
    logic [7:0] wr_started_cnt_now;
    logic [7:0] wr_inflight_now;
    logic [7:0] rd_inflight_now;
    logic       s_inflight_zero_now;
    logic       s_addr_closed_now;

    logic [7:0] wr_aw_cnt_next;
    logic [7:0] wr_wstart_cnt_next;
    logic [7:0] wr_b_cnt_next;
    logic       w_in_burst_next;
    logic [7:0] aw_minus_wstart_next;
    logic       w_ahead_aw_next;
    logic       aw_ahead_w_next;
    logic [7:0] wr_started_cnt_next;
    logic [7:0] wr_inflight_next;
    logic       wr_has_room_next;

    logic [7:0] rd_ar_cnt_next;
    logic [7:0] rd_rlast_cnt_next;
    logic [7:0] rd_inflight_next;
    logic       rd_has_room_next;

    logic       s_inflight_zero_next;
    logic       s_busy_next;
    logic       s_awready_next;
    logic       s_wready_next;
    logic       s_arready_next;

    logic [2:0] s_qack_bin;
    logic       s_qack_step;
    logic [2:0] s_qack_bin_next;
    logic [2:0] s_qack_gray_next;
    logic       both_links_run;

    logic       wr_done_ev;
    logic       rd_done_ev;
    logic       wr_err_ev;
    logic       rd_beat_err;
    logic       rd_err_ev;
    logic [6:0] err_ev_sum_s;
    logic [5:0] err_ev_pend_next;
    logic [3:0] wr_ev_bin;
    logic [3:0] rd_ev_bin;
    logic [3:0] err_ev_bin;
    logic       wr_ev_step;
    logic       rd_ev_step;
    logic       err_ev_step;
    logic [3:0] wr_ev_bin_next;
    logic [3:0] rd_ev_bin_next;
    logic [3:0] err_ev_bin_next;
    logic [3:0] wr_ev_gray_next;
    logic [3:0] rd_ev_gray_next;
    logic [3:0] err_ev_gray_next;

    always_comb begin
        // 格雷码静默请求/确认纪元转二进制，最低位为 1 表示请求静默
        s_qstate_bin[2] = cfg_qstate_gray_s[2];
        s_qstate_bin[1] = cfg_qstate_gray_s[2] ^ cfg_qstate_gray_s[1];
        s_qstate_bin[0] = cfg_qstate_gray_s[2] ^ cfg_qstate_gray_s[1] ^ cfg_qstate_gray_s[0];
        s_qack_bin[2]   = s_qack_gray_q[2];
        s_qack_bin[1]   = s_qack_gray_q[2] ^ s_qack_gray_q[1];
        s_qack_bin[0]   = s_qack_gray_q[2] ^ s_qack_gray_q[1] ^ s_qack_gray_q[0];
        s_qreq          = s_qstate_bin[0];
        s_qdiff         = s_qstate_bin - s_qack_bin;

        // 五通道当拍成交判定
        s_aw_fire    = s_awvalid && s_awready_q;
        s_w_fire     = s_wvalid && s_wready_q;
        s_w_first    = s_w_fire && (!w_in_burst_q);
        s_b_fire     = s_bvalid && s_bready;
        s_ar_fire    = s_arvalid && s_arready_q;
        s_r_fire     = s_rvalid && s_rready;
        s_rlast_fire = s_r_fire && s_rlast;

        aw_wr_push = s_aw_fire;
        w_wr_push  = s_w_fire;
        ar_wr_push = s_ar_fire;

        // 当拍在途与地址封闭状态（用于静默确认判定）
        aw_minus_wstart_now = wr_aw_cnt_q - wr_wstart_cnt_q;
        w_ahead_aw_now      = aw_minus_wstart_now[7];
        wr_started_cnt_now  = w_ahead_aw_now ? wr_wstart_cnt_q : wr_aw_cnt_q;
        wr_inflight_now     = wr_started_cnt_now - wr_b_cnt_q;
        rd_inflight_now     = rd_ar_cnt_q - rd_rlast_cnt_q;
        s_inflight_zero_now = (wr_inflight_now == 8'd0) && (!w_in_burst_q) && (rd_inflight_now == 8'd0);
        s_addr_closed_now   = (!s_awready_q) && (!s_arready_q) && (!s_wready_q);

        // 下一拍写事务计数更新
        wr_aw_cnt_next       = wr_aw_cnt_q + {7'd0, s_aw_fire};
        wr_wstart_cnt_next   = wr_wstart_cnt_q + {7'd0, s_w_first};
        wr_b_cnt_next        = wr_b_cnt_q + {7'd0, s_b_fire};
        w_in_burst_next      = s_w_fire ? (!s_wlast) : w_in_burst_q;
        aw_minus_wstart_next = wr_aw_cnt_next - wr_wstart_cnt_next;
        w_ahead_aw_next      = aw_minus_wstart_next[7];
        aw_ahead_w_next      = (!aw_minus_wstart_next[7]) && (aw_minus_wstart_next != 8'd0);
        wr_started_cnt_next  = w_ahead_aw_next ? wr_wstart_cnt_next : wr_aw_cnt_next;
        wr_inflight_next     = wr_started_cnt_next - wr_b_cnt_next;
        wr_has_room_next     = (wr_inflight_next < MAX_INFLIGHT);

        // 下一拍读事务计数更新
        rd_ar_cnt_next    = rd_ar_cnt_q + {7'd0, s_ar_fire};
        rd_rlast_cnt_next = rd_rlast_cnt_q + {7'd0, s_rlast_fire};
        rd_inflight_next  = rd_ar_cnt_next - rd_rlast_cnt_next;
        rd_has_room_next  = (rd_inflight_next < MAX_INFLIGHT);

        // 下一拍忙标志与三路输入通道寄存就绪计算
        both_links_run       = sm_link_run && scfg_link_run;
        s_inflight_zero_next = (wr_inflight_next == 8'd0) && (!w_in_burst_next) && (rd_inflight_next == 8'd0);
        s_busy_next          = both_links_run && (!s_inflight_zero_next);

        // AW 通道：W 先到等待 AW 时静默期间亦放行（F09 例外），否则静默期间关闭
        s_awready_next = both_links_run && (!aw_wr_full_next) && (w_ahead_aw_next || ((!s_qreq) && wr_has_room_next));

        // W 通道：已开始突发或已受理 AW 对应写数据在静默期间继续放行（F10），静默期间拦截新 W 先到突发
        s_wready_next  = both_links_run && (!w_wr_full_next) &&
                         (w_in_burst_next || aw_ahead_w_next || ((!s_qreq) && wr_has_room_next));

        // AR 通道：完全独立于写通道（F07），静默期间关闭
        s_arready_next = both_links_run && (!s_qreq) && (!ar_wr_full_next) && rd_has_room_next;

        // 静默确认格雷码推进逻辑（始终单调 +1，链路重建期前向回绕至 0）
        if (!scfg_link_run) begin
            s_qack_step = (s_qack_gray_q != 3'd0);
        end else if (s_qdiff == 3'd0) begin
            // 已与当前静默请求纪元对齐，保持不变
            s_qack_step = 1'b0;
        end else if (s_qack_bin[0] == 1'b1) begin
            // 当前处于奇数确认态且 cfg 域已前进至新纪元，立即步进至偶数解除确认
            s_qack_step = 1'b1;
        end else if (s_qdiff >= 3'd2) begin
            // 该奇数纪元已被后续撤销/新请求覆盖，直接追赶而不误确认
            s_qack_step = 1'b1;
        end else begin
            // s_qdiff == 1 且当前为偶数态：仅当地址通道已封闭且在途归零时确认静默完成
            s_qack_step = s_addr_closed_now && s_inflight_zero_now && s_inflight_zero_next;
        end

        s_qack_bin_next  = s_qack_bin + {2'd0, s_qack_step};
        s_qack_gray_next = (s_qack_bin_next >> 1) ^ s_qack_bin_next;

        // 事务完成与非 OKAY 错误事件判定（F13、F14）
        wr_done_ev  = s_b_fire;
        rd_done_ev  = s_rlast_fire;
        wr_err_ev   = s_b_fire && (s_bresp != RESP_OKAY);
        rd_beat_err = (s_rresp != RESP_OKAY);
        rd_err_ev   = s_rlast_fire && (rd_err_sticky_q[s_rid] || rd_beat_err);

        // 三路单向 4-bit 格雷码事件计数（始终单调 +1，链路重建期前向回绕至 0）
        wr_ev_bin[3]  = wr_ev_gray_q[3];
        wr_ev_bin[2]  = wr_ev_gray_q[3] ^ wr_ev_gray_q[2];
        wr_ev_bin[1]  = wr_ev_gray_q[3] ^ wr_ev_gray_q[2] ^ wr_ev_gray_q[1];
        wr_ev_bin[0]  = wr_ev_gray_q[3] ^ wr_ev_gray_q[2] ^ wr_ev_gray_q[1] ^ wr_ev_gray_q[0];

        rd_ev_bin[3]  = rd_ev_gray_q[3];
        rd_ev_bin[2]  = rd_ev_gray_q[3] ^ rd_ev_gray_q[2];
        rd_ev_bin[1]  = rd_ev_gray_q[3] ^ rd_ev_gray_q[2] ^ rd_ev_gray_q[1];
        rd_ev_bin[0]  = rd_ev_gray_q[3] ^ rd_ev_gray_q[2] ^ rd_ev_gray_q[1] ^ rd_ev_gray_q[0];

        err_ev_bin[3] = err_ev_gray_q[3];
        err_ev_bin[2] = err_ev_gray_q[3] ^ err_ev_gray_q[2];
        err_ev_bin[1] = err_ev_gray_q[3] ^ err_ev_gray_q[2] ^ err_ev_gray_q[1];
        err_ev_bin[0] = err_ev_gray_q[3] ^ err_ev_gray_q[2] ^ err_ev_gray_q[1] ^ err_ev_gray_q[0];

        // 同拍写错+读错经 err_ev_pend_q 拆分为连续两拍单调 +1 步进（T11）
        err_ev_sum_s = {1'b0, err_ev_pend_q} + {6'd0, wr_err_ev} + {6'd0, rd_err_ev};
        if (!scfg_link_run || (err_ev_sum_s <= 7'd1)) begin
            err_ev_pend_next = 6'd0;
        end else if (err_ev_sum_s > 7'd64) begin
            err_ev_pend_next = EV_PEND_MAX;
        end else begin
            err_ev_pend_next = err_ev_sum_s[5:0] - 6'd1;
        end

        wr_ev_step       = scfg_link_run ? wr_done_ev : (wr_ev_gray_q != 4'd0);
        rd_ev_step       = scfg_link_run ? rd_done_ev : (rd_ev_gray_q != 4'd0);
        err_ev_step      = scfg_link_run ? (err_ev_sum_s != 7'd0) : (err_ev_gray_q != 4'd0);
        wr_ev_bin_next   = wr_ev_bin + {3'd0, wr_ev_step};
        rd_ev_bin_next   = rd_ev_bin + {3'd0, rd_ev_step};
        err_ev_bin_next  = err_ev_bin + {3'd0, err_ev_step};
        wr_ev_gray_next  = (wr_ev_bin_next >> 1) ^ wr_ev_bin_next;
        rd_ev_gray_next  = (rd_ev_bin_next >> 1) ^ rd_ev_bin_next;
        err_ev_gray_next = (err_ev_bin_next >> 1) ^ err_ev_bin_next;
    end

    // ------------------------------------------------------------------------
    // 时序段 1：写/读在途事务计数、就绪输出与忙状态寄存器
    // ------------------------------------------------------------------------
    always_ff @(posedge s_clk or negedge s_rst_n) begin
        if (!s_rst_n) begin
            wr_aw_cnt_q     <= 8'd0;
            wr_wstart_cnt_q <= 8'd0;
            wr_b_cnt_q      <= 8'd0;
            w_in_burst_q    <= 1'b0;
            rd_ar_cnt_q     <= 8'd0;
            rd_rlast_cnt_q  <= 8'd0;
            s_awready_q     <= 1'b0;
            s_wready_q      <= 1'b0;
            s_arready_q     <= 1'b0;
            s_busy_q        <= 1'b0;
        end else if (!both_links_run) begin
            wr_aw_cnt_q     <= 8'd0;
            wr_wstart_cnt_q <= 8'd0;
            wr_b_cnt_q      <= 8'd0;
            w_in_burst_q    <= 1'b0;
            rd_ar_cnt_q     <= 8'd0;
            rd_rlast_cnt_q  <= 8'd0;
            s_awready_q     <= 1'b0;
            s_wready_q      <= 1'b0;
            s_arready_q     <= 1'b0;
            s_busy_q        <= 1'b0;
        end else begin
            wr_aw_cnt_q     <= wr_aw_cnt_next;
            wr_wstart_cnt_q <= wr_wstart_cnt_next;
            wr_b_cnt_q      <= wr_b_cnt_next;
            w_in_burst_q    <= w_in_burst_next;
            rd_ar_cnt_q     <= rd_ar_cnt_next;
            rd_rlast_cnt_q  <= rd_rlast_cnt_next;
            s_awready_q     <= s_awready_next;
            s_wready_q      <= s_wready_next;
            s_arready_q     <= s_arready_next;
            s_busy_q        <= s_busy_next;
        end
    end

    // ------------------------------------------------------------------------
    // 时序段 2：静默确认格雷码寄存器
    // ------------------------------------------------------------------------
    always_ff @(posedge s_clk or negedge s_rst_n) begin
        if (!s_rst_n) begin
            s_qack_gray_q <= 3'd0;
        end else begin
            s_qack_gray_q <= s_qack_gray_next;
        end
    end

    // ------------------------------------------------------------------------
    // 时序段 3：按 RID 跟踪的读错误粘滞位与四路事件待发计数
    // ------------------------------------------------------------------------
    always_ff @(posedge s_clk or negedge s_rst_n) begin
        if (!s_rst_n) begin
            rd_err_sticky_q <= {NUM_IDS{1'b0}};
        end else if (!both_links_run) begin
            rd_err_sticky_q <= {NUM_IDS{1'b0}};
        end else if (s_r_fire) begin
            if (s_rlast) begin
                rd_err_sticky_q[s_rid] <= 1'b0;
            end else if (rd_beat_err) begin
                rd_err_sticky_q[s_rid] <= 1'b1;
            end
        end
    end

    always_ff @(posedge s_clk or negedge s_rst_n) begin
        if (!s_rst_n) begin
            wr_ev_gray_q  <= 4'd0;
            rd_ev_gray_q  <= 4'd0;
            err_ev_gray_q <= 4'd0;
            err_ev_pend_q <= 6'd0;
        end else begin
            wr_ev_gray_q  <= wr_ev_gray_next;
            rd_ev_gray_q  <= rd_ev_gray_next;
            err_ev_gray_q <= err_ev_gray_next;
            err_ev_pend_q <= err_ev_pend_next;
        end
    end

    // 输出端口本地低有效复位即时归零门控（T01）
    assign s_awready     = s_rst_n ? s_awready_q : 1'b0;
    assign s_wready      = s_rst_n ? s_wready_q  : 1'b0;
    assign s_arready     = s_rst_n ? s_arready_q : 1'b0;
    assign s_qack_gray_o = s_qack_gray_q;
    assign s_qack_zero_o = (s_qack_gray_q == 3'd0) && (cfg_qstate_gray_s == 3'd0);
    assign s_busy_o      = s_busy_q;
    assign wr_ev_gray_o  = wr_ev_gray_q;
    assign rd_ev_gray_o  = rd_ev_gray_q;
    assign err_ev_gray_o = err_ev_gray_q;
    assign ev_zero_o     = (wr_ev_gray_q == 4'd0) && (rd_ev_gray_q == 4'd0) && (err_ev_gray_q == 4'd0);
endmodule
