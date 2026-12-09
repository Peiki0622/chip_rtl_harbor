// ============================================================================
// 模块：axi4_async_burst_bridge
// 功能：3 时钟域异步 AXI4 突发事务与静默排空桥接器顶层模块。
//       连接独立异步时钟域 s_clk（上游从接口）、m_clk（下游主接口）与
//       cfg_clk（静默排空控制与事务遥测），实现全五通道无损透传与异步遥测。
// ============================================================================
module axi4_async_burst_bridge #(
    parameter integer ADDR_W     = 24, // AXI4 地址位宽（比特，合法取值 16/24/32）
    parameter integer DATA_W     = 32, // AXI4 数据位宽（比特，合法取值 16/32/64）
    parameter integer ID_W       = 3,  // AXI4 事务 ID 位宽（比特，合法取值 2/3/4）
    parameter integer FIFO_DEPTH = 8   // 跨时钟通道缓冲配置深度（拍数，合法取值 8/16）
) (
    // 三路独立异步时钟与低有效异步复位（异步断言、各自本地时钟上升沿同步释放）
    input  logic                 s_clk,
    input  logic                 s_rst_n,
    input  logic                 m_clk,
    input  logic                 m_rst_n,
    input  logic                 cfg_clk,
    input  logic                 cfg_rst_n,

    // 上游 AXI4 写地址通道（s_clk 域，VALID/READY 同步握手）
    input  logic                 s_awvalid,
    output logic                 s_awready,
    input  logic [ID_W-1:0]      s_awid,
    input  logic [ADDR_W-1:0]    s_awaddr,
    input  logic [4-1:0]         s_awlen,
    input  logic [3-1:0]         s_awsize,
    input  logic [2-1:0]         s_awburst,

    // 上游 AXI4 写数据通道（s_clk 域，VALID/READY 同步握手）
    input  logic                 s_wvalid,
    output logic                 s_wready,
    input  logic [DATA_W-1:0]    s_wdata,
    input  logic [DATA_W/8-1:0]  s_wstrb,
    input  logic                 s_wlast,

    // 上游 AXI4 写响应通道（s_clk 域，VALID/READY 同步握手）
    output logic                 s_bvalid,
    input  logic                 s_bready,
    output logic [ID_W-1:0]      s_bid,
    output logic [2-1:0]         s_bresp,

    // 上游 AXI4 读地址通道（s_clk 域，VALID/READY 同步握手）
    input  logic                 s_arvalid,
    output logic                 s_arready,
    input  logic [ID_W-1:0]      s_arid,
    input  logic [ADDR_W-1:0]    s_araddr,
    input  logic [4-1:0]         s_arlen,
    input  logic [3-1:0]         s_arsize,
    input  logic [2-1:0]         s_arburst,

    // 上游 AXI4 读数据通道（s_clk 域，VALID/READY 同步握手）
    output logic                 s_rvalid,
    input  logic                 s_rready,
    output logic [ID_W-1:0]      s_rid,
    output logic [DATA_W-1:0]    s_rdata,
    output logic [2-1:0]         s_rresp,
    output logic                 s_rlast,

    // 下游 AXI4 写地址通道（m_clk 域，VALID/READY 同步握手）
    output logic                 m_awvalid,
    input  logic                 m_awready,
    output logic [ID_W-1:0]      m_awid,
    output logic [ADDR_W-1:0]    m_awaddr,
    output logic [4-1:0]         m_awlen,
    output logic [3-1:0]         m_awsize,
    output logic [2-1:0]         m_awburst,

    // 下游 AXI4 写数据通道（m_clk 域，VALID/READY 同步握手）
    output logic                 m_wvalid,
    input  logic                 m_wready,
    output logic [DATA_W-1:0]    m_wdata,
    output logic [DATA_W/8-1:0]  m_wstrb,
    output logic                 m_wlast,

    // 下游 AXI4 写响应通道（m_clk 域，VALID/READY 同步握手）
    input  logic                 m_bvalid,
    output logic                 m_bready,
    input  logic [ID_W-1:0]      m_bid,
    input  logic [2-1:0]         m_bresp,

    // 下游 AXI4 读地址通道（m_clk 域，VALID/READY 同步握手）
    output logic                 m_arvalid,
    input  logic                 m_arready,
    output logic [ID_W-1:0]      m_arid,
    output logic [ADDR_W-1:0]    m_araddr,
    output logic [4-1:0]         m_arlen,
    output logic [3-1:0]         m_arsize,
    output logic [2-1:0]         m_arburst,

    // 下游 AXI4 读数据通道（m_clk 域，VALID/READY 同步握手）
    input  logic                 m_rvalid,
    output logic                 m_rready,
    input  logic [ID_W-1:0]      m_rid,
    input  logic [DATA_W-1:0]    m_rdata,
    input  logic [2-1:0]         m_rresp,
    input  logic                 m_rlast,

    // 静默排空控制与事务遥测接口（cfg_clk 域同步输入输出）
    input  logic                 cfg_quiesce_req,
    input  logic                 cfg_stat_clr,
    output logic                 stat_quiesced,
    output logic                 stat_busy,
    output logic                 stat_wr_done_pulse,
    output logic                 stat_rd_done_pulse,
    output logic                 stat_err_resp_pulse,
    output logic [16-1:0]        stat_wr_cnt,
    output logic [16-1:0]        stat_rd_cnt,
    output logic [16-1:0]        stat_err_cnt
);
    localparam integer STRB_W      = DATA_W / 8;                // 写选通位宽，每比特对应 1 字节
    localparam integer AX_PAY_W    = ID_W + ADDR_W + 4 + 3 + 2; // AW/AR 地址通道拼接负载总位宽
    localparam integer W_PAY_W     = DATA_W + STRB_W + 1;       // W 数据通道拼接负载总位宽
    localparam integer B_PAY_W     = ID_W + 2;                  // B 响应通道拼接负载总位宽
    localparam integer R_PAY_W     = ID_W + DATA_W + 2 + 1;     // R 读数据通道拼接负载总位宽

    // ------------------------------------------------------------------------
    // 1. 跨域链路重同步、静默纪元与忙状态同步连线
    // ------------------------------------------------------------------------
    logic       s_busy_s;
    logic [2:0] s_qack_gray_s;
    logic       s_qack_zero_s;

    logic [2:0] cfg_qstate_gray_cfg;
    logic       cfg_qstate_zero_cfg;

    // 链路重同步运行与就绪标志
    logic       sm_s_run;
    logic       sm_s_ready_unused;
    logic       sm_m_run;
    logic       sm_m_ready_unused;
    logic       sm_s_local_zero;
    logic       sm_m_local_zero;

    logic       scfg_s_run;
    logic       scfg_s_ready_unused;
    logic       scfg_c_run;
    logic       scfg_c_ready;
    logic       scfg_s_local_zero;
    logic       scfg_c_local_zero;

    // 同步至 s_clk / cfg_clk 域的信号
    logic [2:0] cfg_qstate_gray_s;
    logic       s_busy_cfg;
    logic [2:0] s_qack_gray_cfg;

    // s_clk <-> m_clk 4 态格雷码链路重同步控制器
    axi4_bridge_link_sync u_sm_link (
        .a_clk          (s_clk),
        .a_rst_n        (s_rst_n),
        .a_local_zero   (sm_s_local_zero),
        .a_run          (sm_s_run),
        .a_ready_or_run (sm_s_ready_unused),
        .b_clk          (m_clk),
        .b_rst_n        (m_rst_n),
        .b_local_zero   (sm_m_local_zero),
        .b_run          (sm_m_run),
        .b_ready_or_run (sm_m_ready_unused)
    );

    // s_clk <-> cfg_clk 4 态格雷码链路重同步控制器
    axi4_bridge_link_sync u_scfg_link (
        .a_clk          (s_clk),
        .a_rst_n        (s_rst_n),
        .a_local_zero   (scfg_s_local_zero),
        .a_run          (scfg_s_run),
        .a_ready_or_run (scfg_s_ready_unused),
        .b_clk          (cfg_clk),
        .b_rst_n        (cfg_rst_n),
        .b_local_zero   (scfg_c_local_zero),
        .b_run          (scfg_c_run),
        .b_ready_or_run (scfg_c_ready)
    );

    // 单比特跨域 2-FF 同步器：s_busy (s_clk -> cfg_clk)
    axi4_bridge_sync2 u_sync_s_busy_to_cfg (
        .dst_clk   (cfg_clk),
        .dst_rst_n (cfg_rst_n),
        .src_d     (s_busy_s),
        .dst_q     (s_busy_cfg)
    );

    // 3-bit 格雷码静默纪元双触发器同步链（cfg_clk <-> s_clk）
    (* keep = "true" *) logic [2:0] cfg_qstate_s1_q;
    (* keep = "true" *) logic [2:0] cfg_qstate_s2_q;
    (* keep = "true" *) logic [2:0] s_qack_c1_q;
    (* keep = "true" *) logic [2:0] s_qack_c2_q;

    always_ff @(posedge s_clk or negedge s_rst_n) begin
        if (!s_rst_n) begin
            cfg_qstate_s1_q <= 3'd0;
            cfg_qstate_s2_q <= 3'd0;
        end else begin
            cfg_qstate_s1_q <= cfg_qstate_gray_cfg;
            cfg_qstate_s2_q <= cfg_qstate_s1_q;
        end
    end

    always_ff @(posedge cfg_clk or negedge cfg_rst_n) begin
        if (!cfg_rst_n) begin
            s_qack_c1_q <= 3'd0;
            s_qack_c2_q <= 3'd0;
        end else begin
            s_qack_c1_q <= s_qack_gray_s;
            s_qack_c2_q <= s_qack_c1_q;
        end
    end

    assign cfg_qstate_gray_s = cfg_qstate_s2_q;
    assign s_qack_gray_cfg   = s_qack_c2_q;

    // ------------------------------------------------------------------------
    // 2. 五条 AXI4 数据通路异步 FIFO（s_clk <-> m_clk）
    // ------------------------------------------------------------------------
    logic                aw_wr_push;
    logic                aw_wr_full_next;
    logic                aw_wr_ptr_zero;
    logic                aw_rd_ptr_zero;
    logic [AX_PAY_W-1:0] aw_wr_payload;
    logic [AX_PAY_W-1:0] aw_rd_payload;

    logic                w_wr_push;
    logic                w_wr_full_next;
    logic                w_wr_ptr_zero;
    logic                w_rd_ptr_zero;
    logic [W_PAY_W-1:0]  w_wr_payload;
    logic [W_PAY_W-1:0]  w_rd_payload;

    logic                b_wr_push;
    logic                b_wr_full_next;
    logic                b_wr_ptr_zero;
    logic                b_rd_ptr_zero;
    logic [B_PAY_W-1:0]  b_wr_payload;
    logic [B_PAY_W-1:0]  b_rd_payload;

    logic                ar_wr_push;
    logic                ar_wr_full_next;
    logic                ar_wr_ptr_zero;
    logic                ar_rd_ptr_zero;
    logic [AX_PAY_W-1:0] ar_wr_payload;
    logic [AX_PAY_W-1:0] ar_rd_payload;

    logic                r_wr_push;
    logic                r_wr_full_next;
    logic                r_wr_ptr_zero;
    logic                r_rd_ptr_zero;
    logic [R_PAY_W-1:0]  r_wr_payload;
    logic [R_PAY_W-1:0]  r_rd_payload;

    assign sm_s_local_zero = aw_wr_ptr_zero && w_wr_ptr_zero && ar_wr_ptr_zero && b_rd_ptr_zero && r_rd_ptr_zero;
    assign sm_m_local_zero = aw_rd_ptr_zero && w_rd_ptr_zero && ar_rd_ptr_zero && b_wr_ptr_zero && r_wr_ptr_zero;

    assign aw_wr_payload = {s_awid, s_awaddr, s_awlen, s_awsize, s_awburst};
    assign {m_awid, m_awaddr, m_awlen, m_awsize, m_awburst} = aw_rd_payload;

    assign w_wr_payload = {s_wdata, s_wstrb, s_wlast};
    assign {m_wdata, m_wstrb, m_wlast} = w_rd_payload;

    assign b_wr_payload = {m_bid, m_bresp};
    assign {s_bid, s_bresp} = b_rd_payload;

    assign ar_wr_payload = {s_arid, s_araddr, s_arlen, s_arsize, s_arburst};
    assign {m_arid, m_araddr, m_arlen, m_arsize, m_arburst} = ar_rd_payload;

    assign r_wr_payload = {m_rid, m_rdata, m_rresp, m_rlast};
    assign {s_rid, s_rdata, s_rresp, s_rlast} = r_rd_payload;

    // AW 通道异步 FIFO（s_clk -> m_clk）
    axi4_bridge_cdc_fifo #(
        .WIDTH (AX_PAY_W),   // AW 通道拼接负载总位宽（ID+ADDR+LEN+SIZE+BURST）
        .DEPTH (FIFO_DEPTH)  // 透传顶层跨时钟通道缓冲深度配置（8 或 16）
    ) u_aw_afifo (
        .wr_clk       (s_clk),
        .wr_rst_n     (s_rst_n),
        .wr_push      (aw_wr_push),
        .wr_data      (aw_wr_payload),
        .wr_link_run  (sm_s_run),
        .wr_full_next (aw_wr_full_next),
        .wr_ptr_zero  (aw_wr_ptr_zero),
        .rd_clk       (m_clk),
        .rd_rst_n     (m_rst_n),
        .rd_valid     (m_awvalid),
        .rd_ready     (m_awready),
        .rd_data      (aw_rd_payload),
        .rd_link_run  (sm_m_run),
        .rd_ptr_zero  (aw_rd_ptr_zero)
    );

    // W 通道异步 FIFO（s_clk -> m_clk）
    axi4_bridge_cdc_fifo #(
        .WIDTH (W_PAY_W),    // W 通道拼接负载总位宽（DATA+STRB+LAST）
        .DEPTH (FIFO_DEPTH)  // 透传顶层跨时钟通道缓冲深度配置（8 或 16）
    ) u_w_afifo (
        .wr_clk       (s_clk),
        .wr_rst_n     (s_rst_n),
        .wr_push      (w_wr_push),
        .wr_data      (w_wr_payload),
        .wr_link_run  (sm_s_run),
        .wr_full_next (w_wr_full_next),
        .wr_ptr_zero  (w_wr_ptr_zero),
        .rd_clk       (m_clk),
        .rd_rst_n     (m_rst_n),
        .rd_valid     (m_wvalid),
        .rd_ready     (m_wready),
        .rd_data      (w_rd_payload),
        .rd_link_run  (sm_m_run),
        .rd_ptr_zero  (w_rd_ptr_zero)
    );

    // B 通道异步 FIFO（m_clk -> s_clk）
    axi4_bridge_cdc_fifo #(
        .WIDTH (B_PAY_W),    // B 通道拼接负载总位宽（BID+BRESP）
        .DEPTH (FIFO_DEPTH)  // 透传顶层跨时钟通道缓冲深度配置（8 或 16）
    ) u_b_afifo (
        .wr_clk       (m_clk),
        .wr_rst_n     (m_rst_n),
        .wr_push      (b_wr_push),
        .wr_data      (b_wr_payload),
        .wr_link_run  (sm_m_run),
        .wr_full_next (b_wr_full_next),
        .wr_ptr_zero  (b_wr_ptr_zero),
        .rd_clk       (s_clk),
        .rd_rst_n     (s_rst_n),
        .rd_valid     (s_bvalid),
        .rd_ready     (s_bready),
        .rd_data      (b_rd_payload),
        .rd_link_run  (sm_s_run),
        .rd_ptr_zero  (b_rd_ptr_zero)
    );

    // AR 通道异步 FIFO（s_clk -> m_clk）
    axi4_bridge_cdc_fifo #(
        .WIDTH (AX_PAY_W),   // AR 通道拼接负载总位宽（ID+ADDR+LEN+SIZE+BURST）
        .DEPTH (FIFO_DEPTH)  // 透传顶层跨时钟通道缓冲深度配置（8 或 16）
    ) u_ar_afifo (
        .wr_clk       (s_clk),
        .wr_rst_n     (s_rst_n),
        .wr_push      (ar_wr_push),
        .wr_data      (ar_wr_payload),
        .wr_link_run  (sm_s_run),
        .wr_full_next (ar_wr_full_next),
        .wr_ptr_zero  (ar_wr_ptr_zero),
        .rd_clk       (m_clk),
        .rd_rst_n     (m_rst_n),
        .rd_valid     (m_arvalid),
        .rd_ready     (m_arready),
        .rd_data      (ar_rd_payload),
        .rd_link_run  (sm_m_run),
        .rd_ptr_zero  (ar_rd_ptr_zero)
    );

    // R 通道异步 FIFO（m_clk -> s_clk）
    axi4_bridge_cdc_fifo #(
        .WIDTH (R_PAY_W),    // R 通道拼接负载总位宽（RID+RDATA+RRESP+RLAST）
        .DEPTH (FIFO_DEPTH)  // 透传顶层跨时钟通道缓冲深度配置（8 或 16）
    ) u_r_afifo (
        .wr_clk       (m_clk),
        .wr_rst_n     (m_rst_n),
        .wr_push      (r_wr_push),
        .wr_data      (r_wr_payload),
        .wr_link_run  (sm_m_run),
        .wr_full_next (r_wr_full_next),
        .wr_ptr_zero  (r_wr_ptr_zero),
        .rd_clk       (s_clk),
        .rd_rst_n     (s_rst_n),
        .rd_valid     (s_rvalid),
        .rd_ready     (s_rready),
        .rd_data      (r_rd_payload),
        .rd_link_run  (sm_s_run),
        .rd_ptr_zero  (r_rd_ptr_zero)
    );

    // ------------------------------------------------------------------------
    // 3. m_clk 域下游 B/R 就绪寄存器
    // ------------------------------------------------------------------------
    logic m_bready_q;
    logic m_rready_q;

    always_comb begin
        b_wr_push = m_bvalid && m_bready_q;
        r_wr_push = m_rvalid && m_rready_q;
    end

    always_ff @(posedge m_clk or negedge m_rst_n) begin
        if (!m_rst_n) begin
            m_bready_q <= 1'b0;
            m_rready_q <= 1'b0;
        end else begin
            m_bready_q <= !b_wr_full_next;
            m_rready_q <= !r_wr_full_next;
        end
    end

    assign m_bready = m_rst_n ? m_bready_q : 1'b0;
    assign m_rready = m_rst_n ? m_rready_q : 1'b0;

    // ------------------------------------------------------------------------
    // 4. 三路单向 4-bit 格雷码遥测事件计数 2-FF 同步链（s_clk -> cfg_clk）
    // ------------------------------------------------------------------------
    logic [3:0] wr_ev_gray_s;
    logic [3:0] rd_ev_gray_s;
    logic [3:0] err_ev_gray_s;
    logic       s_ev_zero_s;
    logic       cfg_ev_zero_cfg;

    (* keep = "true" *) logic [3:0] wr_ev_c1_q;
    (* keep = "true" *) logic [3:0] wr_ev_c2_q;
    (* keep = "true" *) logic [3:0] rd_ev_c1_q;
    (* keep = "true" *) logic [3:0] rd_ev_c2_q;
    (* keep = "true" *) logic [3:0] err_ev_c1_q;
    (* keep = "true" *) logic [3:0] err_ev_c2_q;

    always_ff @(posedge cfg_clk or negedge cfg_rst_n) begin
        if (!cfg_rst_n) begin
            wr_ev_c1_q  <= 4'd0;
            wr_ev_c2_q  <= 4'd0;
            rd_ev_c1_q  <= 4'd0;
            rd_ev_c2_q  <= 4'd0;
            err_ev_c1_q <= 4'd0;
            err_ev_c2_q <= 4'd0;
        end else begin
            wr_ev_c1_q  <= wr_ev_gray_s;
            wr_ev_c2_q  <= wr_ev_c1_q;
            rd_ev_c1_q  <= rd_ev_gray_s;
            rd_ev_c2_q  <= rd_ev_c1_q;
            err_ev_c1_q <= err_ev_gray_s;
            err_ev_c2_q <= err_ev_c1_q;
        end
    end

    assign scfg_s_local_zero = s_qack_zero_s && s_ev_zero_s;
    assign scfg_c_local_zero = cfg_qstate_zero_cfg && cfg_ev_zero_cfg;

    // ------------------------------------------------------------------------
    // 5. s_clk 域控制子模块与 cfg_clk 域静默/遥测子模块例化
    // ------------------------------------------------------------------------
    axi4_bridge_s_ctrl #(
        .ID_W (ID_W) // 透传顶层 AXI4 事务 ID 位宽（2/3/4）用于按 RID 跟踪读突发错误
    ) u_s_ctrl (
        .s_clk              (s_clk),
        .s_rst_n            (s_rst_n),
        .s_awvalid          (s_awvalid),
        .s_awready          (s_awready),
        .s_wvalid           (s_wvalid),
        .s_wlast            (s_wlast),
        .s_wready           (s_wready),
        .s_bvalid           (s_bvalid),
        .s_bready           (s_bready),
        .s_bresp            (s_bresp),
        .s_arvalid          (s_arvalid),
        .s_arready          (s_arready),
        .s_rvalid           (s_rvalid),
        .s_rready           (s_rready),
        .s_rid              (s_rid),
        .s_rresp            (s_rresp),
        .s_rlast            (s_rlast),
        .aw_wr_push         (aw_wr_push),
        .aw_wr_full_next    (aw_wr_full_next),
        .w_wr_push          (w_wr_push),
        .w_wr_full_next     (w_wr_full_next),
        .ar_wr_push         (ar_wr_push),
        .ar_wr_full_next    (ar_wr_full_next),
        .wr_ev_gray_o       (wr_ev_gray_s),
        .rd_ev_gray_o       (rd_ev_gray_s),
        .err_ev_gray_o      (err_ev_gray_s),
        .ev_zero_o          (s_ev_zero_s),
        .cfg_qstate_gray_s  (cfg_qstate_gray_s),
        .s_qack_gray_o      (s_qack_gray_s),
        .s_qack_zero_o      (s_qack_zero_s),
        .s_busy_o           (s_busy_s),
        .sm_link_run        (sm_s_run),
        .scfg_link_run      (scfg_s_run)
    );

    axi4_bridge_cfg_ctrl u_cfg_ctrl (
        .cfg_clk             (cfg_clk),
        .cfg_rst_n           (cfg_rst_n),
        .cfg_quiesce_req     (cfg_quiesce_req),
        .cfg_stat_clr        (cfg_stat_clr),
        .stat_quiesced       (stat_quiesced),
        .stat_busy           (stat_busy),
        .stat_wr_done_pulse  (stat_wr_done_pulse),
        .stat_rd_done_pulse  (stat_rd_done_pulse),
        .stat_err_resp_pulse (stat_err_resp_pulse),
        .stat_wr_cnt         (stat_wr_cnt),
        .stat_rd_cnt         (stat_rd_cnt),
        .stat_err_cnt        (stat_err_cnt),
        .wr_ev_gray_cfg      (wr_ev_c2_q),
        .rd_ev_gray_cfg      (rd_ev_c2_q),
        .err_ev_gray_cfg     (err_ev_c2_q),
        .cfg_ev_zero_o       (cfg_ev_zero_cfg),
        .cfg_qstate_gray_o   (cfg_qstate_gray_cfg),
        .cfg_qstate_zero_o   (cfg_qstate_zero_cfg),
        .s_qack_gray_cfg     (s_qack_gray_cfg),
        .s_busy_cfg          (s_busy_cfg),
        .scfg_link_run       (scfg_c_run),
        .scfg_link_ready     (scfg_c_ready)
    );
endmodule
