// 3 时钟域异步 2-phase NRZ / 4-phase RZ 捆绑数据双向握手协议桥
module async_2phase_handshake_bridge #(
    parameter integer DATA_W   = 32,
    parameter integer CHAN_CAP = 8
) (
    input  logic               src_clk,
    input  logic               src_rst_n,
    input  logic               dst_clk,
    input  logic               dst_rst_n,
    input  logic               cfg_clk,
    input  logic               cfg_rst_n,
    input  logic               fwd_in_valid,
    output logic               fwd_in_ready,
    input  logic [DATA_W-1:0]  fwd_in_data,
    input  logic               fwd_in_last,
    output logic               bwd_out_valid,
    input  logic               bwd_out_ready,
    output logic [DATA_W-1:0]  bwd_out_data,
    output logic               dst_req,
    input  logic               dst_ack,
    output logic [DATA_W-1:0]  dst_data,
    output logic               dst_last,
    input  logic               rsp_req,
    output logic               rsp_ack,
    input  logic [DATA_W-1:0]  rsp_data,
    input  logic               cfg_4phase_en,
    input  logic               cfg_stat_clr,
    output logic               stat_busy,
    output logic               stat_fwd_busy,
    output logic               stat_bwd_busy,
    output logic [16-1:0]      stat_fwd_beats,
    output logic [16-1:0]      stat_fwd_pkts,
    output logic [16-1:0]      stat_bwd_beats
);
    localparam integer PTR_W  = $clog2(CHAN_CAP) + 1; // 异步 FIFO 格雷码指针位宽
    localparam integer EVT_W  = 12;                   // 跨时钟域事件格雷码计数器位宽
    localparam integer FWD_W  = DATA_W + 1;           // 前向 FIFO 负载位宽（含 last 位）

    // 前向 dst_clk 握手状态机编码
    localparam logic [1:0] FWD_IDLE           = 2'd0; // 空闲等待前向 FIFO 非空
    localparam logic [1:0] FWD_2P_WAIT_ACK    = 2'd1; // 2-phase 等待 dst_ack == dst_req
    localparam logic [1:0] FWD_4P_WAIT_ACK_HI = 2'd2; // 4-phase 等待 dst_ack == 1
    localparam logic [1:0] FWD_4P_WAIT_ACK_LO = 2'd3; // 4-phase 等待 dst_ack == 0

    // 三域同步释放复位信号
    logic src_rst_sync_n;
    logic dst_rst_sync_n;
    logic cfg_rst_sync_n;

    // 前向异步 FIFO 信号
    logic               fwd_fifo_wr_en;
    logic [FWD_W-1:0]   fwd_fifo_wr_data;
    logic               fwd_fifo_full;
    logic [PTR_W-1:0]   fwd_wr_ptr_gray;
    logic               fwd_fifo_rd_pop;
    logic               fwd_fifo_empty;
    logic               fwd_fifo_next_empty;
    logic [FWD_W-1:0]   fwd_fifo_rd_data;
    logic [FWD_W-1:0]   fwd_fifo_next_data;
    logic [PTR_W-1:0]   fwd_rd_ptr_gray;

    // 反向异步 FIFO 信号
    logic               bwd_fifo_wr_en;
    logic [DATA_W-1:0]  bwd_fifo_wr_data;
    logic               bwd_fifo_full;
    logic [PTR_W-1:0]   bwd_wr_ptr_gray;
    logic               bwd_fifo_rd_pop;
    logic               bwd_fifo_empty;
    logic               bwd_fifo_next_empty;
    logic [DATA_W-1:0]  bwd_fifo_rd_data;
    logic [DATA_W-1:0]  bwd_fifo_next_data;
    logic [PTR_W-1:0]   bwd_rd_ptr_gray;

    // src_clk 域寄存器
    logic               fwd_in_ready_q;
    logic               bwd_out_valid_q;
    logic [DATA_W-1:0]  bwd_out_data_q;

    // cfg_clk 域配置寄存器及其同步到 dst_clk 的信号
    logic               cfg_4phase_en_q;
    logic               dst_4phase_en;

    // dst_clk 域前向握手状态机与输出寄存器
    logic [1:0]         fwd_state;
    logic               dst_req_q;
    logic [DATA_W-1:0]  dst_data_q;
    logic               dst_last_q;
    logic               fwd_beat_done;
    logic               fwd_pkt_done;

    // dst_clk 域反向握手输出寄存器与事件
    logic               rsp_ack_q;
    logic               bwd_accept_2p;
    logic               bwd_accept_4p;
    logic               bwd_accept;

    // dst_clk 域跨时钟域事件格雷码计数器
    logic [EVT_W-1:0]   dst_fwd_beat_bin;
    logic [EVT_W-1:0]   dst_fwd_beat_bin_next;
    logic [EVT_W-1:0]   dst_fwd_beat_gray;
    logic [EVT_W-1:0]   dst_fwd_pkt_bin;
    logic [EVT_W-1:0]   dst_fwd_pkt_bin_next;
    logic [EVT_W-1:0]   dst_fwd_pkt_gray;
    logic [EVT_W-1:0]   dst_bwd_beat_bin;
    logic [EVT_W-1:0]   dst_bwd_beat_bin_next;
    logic [EVT_W-1:0]   dst_bwd_beat_gray;

    // cfg_clk 域同步后的指针与事件计数
    logic [PTR_W-1:0]   cfg_fwd_wr_ptr_gray;
    logic [PTR_W-1:0]   cfg_fwd_rd_ptr_gray;
    logic [PTR_W-1:0]   cfg_bwd_wr_ptr_gray;
    logic [PTR_W-1:0]   cfg_bwd_rd_ptr_gray;
    logic               cfg_fwd_busy_next;
    logic               cfg_bwd_busy_next;

    logic [EVT_W-1:0]   cfg_fwd_beat_gray;
    logic [EVT_W-1:0]   cfg_fwd_pkt_gray;
    logic [EVT_W-1:0]   cfg_bwd_beat_gray;
    logic [EVT_W-1:0]   cfg_fwd_beat_bin_sync;
    logic [EVT_W-1:0]   cfg_fwd_pkt_bin_sync;
    logic [EVT_W-1:0]   cfg_bwd_beat_bin_sync;
    logic [EVT_W-1:0]   cfg_fwd_beat_bin_prev;
    logic [EVT_W-1:0]   cfg_fwd_pkt_bin_prev;
    logic [EVT_W-1:0]   cfg_bwd_beat_bin_prev;
    logic [EVT_W-1:0]   cfg_fwd_beat_delta;
    logic [EVT_W-1:0]   cfg_fwd_pkt_delta;
    logic [EVT_W-1:0]   cfg_bwd_beat_delta;
    logic [16:0]        cfg_fwd_beat_sum;
    logic [16:0]        cfg_fwd_pkt_sum;
    logic [16:0]        cfg_bwd_beat_sum;

    // =========================================================================
    // 1. 三时钟域异步断言、同步释放复位桥
    // =========================================================================
    async_rst_sync u_src_rst_sync (
        .clk        (src_clk),
        .rst_n      (src_rst_n),
        .rst_sync_n (src_rst_sync_n)
    );

    async_rst_sync u_dst_rst_sync (
        .clk        (dst_clk),
        .rst_n      (dst_rst_n),
        .rst_sync_n (dst_rst_sync_n)
    );

    async_rst_sync u_cfg_rst_sync (
        .clk        (cfg_clk),
        .rst_n      (cfg_rst_n),
        .rst_sync_n (cfg_rst_sync_n)
    );

    // =========================================================================
    // 2. 前向与反向异步 FIFO
    // =========================================================================
    assign fwd_fifo_wr_en   = fwd_in_valid & fwd_in_ready_q;
    assign fwd_fifo_wr_data = {fwd_in_last, fwd_in_data};

    async_fifo #(
        .DATA_W (FWD_W),
        .DEPTH  (CHAN_CAP)
    ) u_fwd_fifo (
        .wr_clk          (src_clk),
        .wr_rst_n        (src_rst_sync_n),
        .wr_en           (fwd_fifo_wr_en),
        .wr_data         (fwd_fifo_wr_data),
        .wr_full         (fwd_fifo_full),
        .wr_ptr_gray_out (fwd_wr_ptr_gray),
        .rd_clk          (dst_clk),
        .rd_rst_n        (dst_rst_sync_n),
        .rd_pop          (fwd_fifo_rd_pop),
        .rd_empty        (fwd_fifo_empty),
        .rd_next_empty   (fwd_fifo_next_empty),
        .rd_data         (fwd_fifo_rd_data),
        .rd_next_data    (fwd_fifo_next_data),
        .rd_ptr_gray_out (fwd_rd_ptr_gray)
    );

    assign bwd_fifo_wr_en   = bwd_accept;
    assign bwd_fifo_wr_data = rsp_data;

    async_fifo #(
        .DATA_W (DATA_W),
        .DEPTH  (CHAN_CAP)
    ) u_bwd_fifo (
        .wr_clk          (dst_clk),
        .wr_rst_n        (dst_rst_sync_n),
        .wr_en           (bwd_fifo_wr_en),
        .wr_data         (bwd_fifo_wr_data),
        .wr_full         (bwd_fifo_full),
        .wr_ptr_gray_out (bwd_wr_ptr_gray),
        .rd_clk          (src_clk),
        .rd_rst_n        (src_rst_sync_n),
        .rd_pop          (bwd_fifo_rd_pop),
        .rd_empty        (bwd_fifo_empty),
        .rd_next_empty   (bwd_fifo_next_empty),
        .rd_data         (bwd_fifo_rd_data),
        .rd_next_data    (bwd_fifo_next_data),
        .rd_ptr_gray_out (bwd_rd_ptr_gray)
    );

    // =========================================================================
    // 3. src_clk 域：前向就绪输出与反向 VALID/READY 交付寄存器
    // =========================================================================
    // fwd_in_ready 在 src_rst_sync_n 为低期间立即为 0，释放后在 src_clk 上升沿更新
    // 注：fwd_fifo_full 已由 async_fifo 内部寄存并在写入当拍同步预判下一拍满状态
    assign fwd_in_ready_q = (~fwd_fifo_full) & src_rst_sync_n;
    assign fwd_in_ready   = fwd_in_ready_q;

    assign bwd_fifo_rd_pop = bwd_out_valid_q & bwd_out_ready;

    always_ff @(posedge src_clk or negedge src_rst_sync_n) begin
        if (!src_rst_sync_n) begin
            bwd_out_valid_q <= 1'b0;
            bwd_out_data_q  <= {DATA_W{1'b0}};
        end else begin
            if (!bwd_out_valid_q) begin
                if (!bwd_fifo_empty) begin
                    bwd_out_valid_q <= 1'b1;
                    bwd_out_data_q  <= bwd_fifo_rd_data;
                end
            end else begin
                if (bwd_out_ready) begin
                    if (!bwd_fifo_next_empty) begin
                        bwd_out_valid_q <= 1'b1;
                        bwd_out_data_q  <= bwd_fifo_next_data;
                    end else begin
                        bwd_out_valid_q <= 1'b0;
                    end
                end
            end
        end
    end

    assign bwd_out_valid = bwd_out_valid_q;
    assign bwd_out_data  = bwd_out_data_q;

    // =========================================================================
    // 4. dst_clk 域：模式同步、前向 2-phase/4-phase 握手与反向握手
    // =========================================================================
    cdc_sync_2ff #(
        .WIDTH (1)
    ) u_sync_4phase_en (
        .dst_clk   (dst_clk),
        .dst_rst_n (dst_rst_sync_n),
        .din       (cfg_4phase_en_q),
        .dout      (dst_4phase_en)
    );

    // 前向完成脉冲（在握手彻底完成当拍弹出 FIFO 并计数）
    assign fwd_beat_done = ((fwd_state == FWD_2P_WAIT_ACK) && (dst_ack == dst_req_q)) ||
                           ((fwd_state == FWD_4P_WAIT_ACK_LO) && (dst_ack == 1'b0));
    assign fwd_pkt_done  = fwd_beat_done & dst_last_q;
    assign fwd_fifo_rd_pop = fwd_beat_done;

    always_ff @(posedge dst_clk or negedge dst_rst_sync_n) begin
        if (!dst_rst_sync_n) begin
            fwd_state  <= FWD_IDLE;
            dst_req_q  <= 1'b0;
            dst_data_q <= {DATA_W{1'b0}};
            dst_last_q <= 1'b0;
        end else begin
            case (fwd_state)
                FWD_IDLE: begin
                    if (!fwd_fifo_empty) begin
                        dst_data_q <= fwd_fifo_rd_data[DATA_W-1:0];
                        dst_last_q <= fwd_fifo_rd_data[DATA_W];
                        if (!dst_4phase_en) begin
                            dst_req_q <= ~dst_req_q;
                            fwd_state <= FWD_2P_WAIT_ACK;
                        end else begin
                            dst_req_q <= 1'b1;
                            fwd_state <= FWD_4P_WAIT_ACK_HI;
                        end
                    end
                end

                FWD_2P_WAIT_ACK: begin
                    if (dst_ack == dst_req_q) begin
                        fwd_state <= FWD_IDLE;
                    end
                end

                FWD_4P_WAIT_ACK_HI: begin
                    if (dst_ack == 1'b1) begin
                        dst_req_q <= 1'b0;
                        fwd_state <= FWD_4P_WAIT_ACK_LO;
                    end
                end

                FWD_4P_WAIT_ACK_LO: begin
                    if (dst_ack == 1'b0) begin
                        fwd_state <= FWD_IDLE;
                    end
                end

                default: begin
                    fwd_state <= FWD_IDLE;
                end
            endcase
        end
    end

    assign dst_req  = dst_req_q;
    assign dst_data = dst_data_q;
    assign dst_last = dst_last_q;

    // 反向握手确认逻辑
    assign bwd_accept_2p = (!dst_4phase_en) && (rsp_req != rsp_ack_q) && (!bwd_fifo_full);
    assign bwd_accept_4p = dst_4phase_en && (rsp_req == 1'b1) && (rsp_ack_q == 1'b0) && (!bwd_fifo_full);
    assign bwd_accept    = bwd_accept_2p | bwd_accept_4p;

    always_ff @(posedge dst_clk or negedge dst_rst_sync_n) begin
        if (!dst_rst_sync_n) begin
            rsp_ack_q <= 1'b0;
        end else begin
            if (!dst_4phase_en) begin
                if (bwd_accept_2p) begin
                    rsp_ack_q <= rsp_req;
                end
            end else begin
                if (bwd_accept_4p) begin
                    rsp_ack_q <= 1'b1;
                end else if (rsp_ack_q && (rsp_req == 1'b0)) begin
                    rsp_ack_q <= 1'b0;
                end
            end
        end
    end

    assign rsp_ack = rsp_ack_q;

    // dst_clk 域事件格雷码计数器（无损跨时钟域传输至 cfg_clk）
    assign dst_fwd_beat_bin_next = dst_fwd_beat_bin + {{(EVT_W-1){1'b0}}, fwd_beat_done};
    assign dst_fwd_pkt_bin_next  = dst_fwd_pkt_bin  + {{(EVT_W-1){1'b0}}, fwd_pkt_done};
    assign dst_bwd_beat_bin_next = dst_bwd_beat_bin + {{(EVT_W-1){1'b0}}, bwd_accept};

    always_ff @(posedge dst_clk or negedge dst_rst_sync_n) begin
        if (!dst_rst_sync_n) begin
            dst_fwd_beat_bin  <= {EVT_W{1'b0}};
            dst_fwd_beat_gray <= {EVT_W{1'b0}};
            dst_fwd_pkt_bin   <= {EVT_W{1'b0}};
            dst_fwd_pkt_gray  <= {EVT_W{1'b0}};
            dst_bwd_beat_bin  <= {EVT_W{1'b0}};
            dst_bwd_beat_gray <= {EVT_W{1'b0}};
        end else begin
            dst_fwd_beat_bin  <= dst_fwd_beat_bin_next;
            dst_fwd_beat_gray <= (dst_fwd_beat_bin_next >> 1) ^ dst_fwd_beat_bin_next;
            dst_fwd_pkt_bin   <= dst_fwd_pkt_bin_next;
            dst_fwd_pkt_gray  <= (dst_fwd_pkt_bin_next >> 1) ^ dst_fwd_pkt_bin_next;
            dst_bwd_beat_bin  <= dst_bwd_beat_bin_next;
            dst_bwd_beat_gray <= (dst_bwd_beat_bin_next >> 1) ^ dst_bwd_beat_bin_next;
        end
    end

    // =========================================================================
    // 5. cfg_clk 域：模式采样、忙闲指示与饱和审计计数器
    // =========================================================================
    always_ff @(posedge cfg_clk or negedge cfg_rst_sync_n) begin
        if (!cfg_rst_sync_n) begin
            cfg_4phase_en_q <= 1'b0;
        end else begin
            cfg_4phase_en_q <= cfg_4phase_en;
        end
    end

    // 同步四个 FIFO 指针到 cfg_clk 用于忙闲判定
    cdc_sync_2ff #(
        .WIDTH (PTR_W)
    ) u_sync_cfg_fwd_wr (
        .dst_clk   (cfg_clk),
        .dst_rst_n (cfg_rst_sync_n),
        .din       (fwd_wr_ptr_gray),
        .dout      (cfg_fwd_wr_ptr_gray)
    );

    cdc_sync_2ff #(
        .WIDTH (PTR_W)
    ) u_sync_cfg_fwd_rd (
        .dst_clk   (cfg_clk),
        .dst_rst_n (cfg_rst_sync_n),
        .din       (fwd_rd_ptr_gray),
        .dout      (cfg_fwd_rd_ptr_gray)
    );

    cdc_sync_2ff #(
        .WIDTH (PTR_W)
    ) u_sync_cfg_bwd_wr (
        .dst_clk   (cfg_clk),
        .dst_rst_n (cfg_rst_sync_n),
        .din       (bwd_wr_ptr_gray),
        .dout      (cfg_bwd_wr_ptr_gray)
    );

    cdc_sync_2ff #(
        .WIDTH (PTR_W)
    ) u_sync_cfg_bwd_rd (
        .dst_clk   (cfg_clk),
        .dst_rst_n (cfg_rst_sync_n),
        .din       (bwd_rd_ptr_gray),
        .dout      (cfg_bwd_rd_ptr_gray)
    );

    assign cfg_fwd_busy_next = (cfg_fwd_wr_ptr_gray != cfg_fwd_rd_ptr_gray);
    assign cfg_bwd_busy_next = (cfg_bwd_wr_ptr_gray != cfg_bwd_rd_ptr_gray);

    always_ff @(posedge cfg_clk or negedge cfg_rst_sync_n) begin
        if (!cfg_rst_sync_n) begin
            stat_fwd_busy <= 1'b0;
            stat_bwd_busy <= 1'b0;
            stat_busy     <= 1'b0;
        end else begin
            stat_fwd_busy <= cfg_fwd_busy_next;
            stat_bwd_busy <= cfg_bwd_busy_next;
            stat_busy     <= cfg_fwd_busy_next | cfg_bwd_busy_next;
        end
    end

    // 同步三个事件格雷码计数器到 cfg_clk
    cdc_sync_2ff #(
        .WIDTH (EVT_W)
    ) u_sync_evt_fwd_beat (
        .dst_clk   (cfg_clk),
        .dst_rst_n (cfg_rst_sync_n),
        .din       (dst_fwd_beat_gray),
        .dout      (cfg_fwd_beat_gray)
    );

    cdc_sync_2ff #(
        .WIDTH (EVT_W)
    ) u_sync_evt_fwd_pkt (
        .dst_clk   (cfg_clk),
        .dst_rst_n (cfg_rst_sync_n),
        .din       (dst_fwd_pkt_gray),
        .dout      (cfg_fwd_pkt_gray)
    );

    cdc_sync_2ff #(
        .WIDTH (EVT_W)
    ) u_sync_evt_bwd_beat (
        .dst_clk   (cfg_clk),
        .dst_rst_n (cfg_rst_sync_n),
        .din       (dst_bwd_beat_gray),
        .dout      (cfg_bwd_beat_gray)
    );

    // 格雷码转二进制（纯组合逻辑，无自定义 function）
    always_comb begin
        integer idx;
        cfg_fwd_beat_bin_sync[EVT_W-1] = cfg_fwd_beat_gray[EVT_W-1];
        cfg_fwd_pkt_bin_sync[EVT_W-1]  = cfg_fwd_pkt_gray[EVT_W-1];
        cfg_bwd_beat_bin_sync[EVT_W-1] = cfg_bwd_beat_gray[EVT_W-1];
        for (idx = EVT_W - 2; idx >= 0; idx = idx - 1) begin
            cfg_fwd_beat_bin_sync[idx] = cfg_fwd_beat_bin_sync[idx+1] ^ cfg_fwd_beat_gray[idx];
            cfg_fwd_pkt_bin_sync[idx]  = cfg_fwd_pkt_bin_sync[idx+1]  ^ cfg_fwd_pkt_gray[idx];
            cfg_bwd_beat_bin_sync[idx] = cfg_bwd_beat_bin_sync[idx+1] ^ cfg_bwd_beat_gray[idx];
        end
    end

    assign cfg_fwd_beat_delta = cfg_fwd_beat_bin_sync - cfg_fwd_beat_bin_prev;
    assign cfg_fwd_pkt_delta  = cfg_fwd_pkt_bin_sync  - cfg_fwd_pkt_bin_prev;
    assign cfg_bwd_beat_delta = cfg_bwd_beat_bin_sync - cfg_bwd_beat_bin_prev;

    assign cfg_fwd_beat_sum = {1'b0, stat_fwd_beats} + {{(17-EVT_W){1'b0}}, cfg_fwd_beat_delta};
    assign cfg_fwd_pkt_sum  = {1'b0, stat_fwd_pkts}  + {{(17-EVT_W){1'b0}}, cfg_fwd_pkt_delta};
    assign cfg_bwd_beat_sum = {1'b0, stat_bwd_beats} + {{(17-EVT_W){1'b0}}, cfg_bwd_beat_delta};

    always_ff @(posedge cfg_clk or negedge cfg_rst_sync_n) begin
        if (!cfg_rst_sync_n) begin
            cfg_fwd_beat_bin_prev <= {EVT_W{1'b0}};
            cfg_fwd_pkt_bin_prev  <= {EVT_W{1'b0}};
            cfg_bwd_beat_bin_prev <= {EVT_W{1'b0}};
            stat_fwd_beats        <= 16'h0000;
            stat_fwd_pkts         <= 16'h0000;
            stat_bwd_beats        <= 16'h0000;
        end else begin
            cfg_fwd_beat_bin_prev <= cfg_fwd_beat_bin_sync;
            cfg_fwd_pkt_bin_prev  <= cfg_fwd_pkt_bin_sync;
            cfg_bwd_beat_bin_prev <= cfg_bwd_beat_bin_sync;
            if (cfg_stat_clr) begin
                stat_fwd_beats <= 16'h0000;
                stat_fwd_pkts  <= 16'h0000;
                stat_bwd_beats <= 16'h0000;
            end else begin
                if (cfg_fwd_beat_sum[16]) begin
                    stat_fwd_beats <= 16'hFFFF;
                end else begin
                    stat_fwd_beats <= cfg_fwd_beat_sum[15:0];
                end

                if (cfg_fwd_pkt_sum[16]) begin
                    stat_fwd_pkts <= 16'hFFFF;
                end else begin
                    stat_fwd_pkts <= cfg_fwd_pkt_sum[15:0];
                end

                if (cfg_bwd_beat_sum[16]) begin
                    stat_bwd_beats <= 16'hFFFF;
                end else begin
                    stat_bwd_beats <= cfg_bwd_beat_sum[15:0];
                end
            end
        end
    end
endmodule
