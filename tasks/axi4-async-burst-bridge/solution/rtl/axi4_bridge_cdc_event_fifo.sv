// ============================================================================
// 模块：axi4_bridge_cdc_event_fifo
// 功能：零比特负载格雷码异步事件计数 FIFO（无损跨时钟域逐事件递送，支持单比特格雷跳变快速归零）。
// 约束：DEPTH 必须为 2 的幂且 >= 4。
// ============================================================================
module axi4_bridge_cdc_event_fifo #(
    parameter integer DEPTH = 8 // 事件计数 FIFO 深度（事件数，须为 2 的幂且 >= 4）
) (
    // 写时钟域时钟与复位
    input  logic wr_clk,      // 事件产生侧异步时钟，上升沿采样
    input  logic wr_rst_n,    // 事件产生侧低有效异步复位

    // 写侧事件提交与状态接口
    input  logic wr_push,     // 事件提交请求（每拍最多提交 1 个事件）
    input  logic wr_link_run, // 写侧链路运行标志（低电平时禁止写入并按单比特格雷跳变归零）
    output logic wr_accepted, // 本拍事件实际写入异步 FIFO 确认
    output logic wr_ptr_zero, // 写侧格雷码指针已归零标志

    // 读时钟域时钟与复位
    input  logic rd_clk,      // 事件消费侧异步时钟，上升沿采样
    input  logic rd_rst_n,    // 事件消费侧低有效异步复位

    // 读侧事件消费与状态接口
    output logic rd_valid,    // 读侧存在待上报事件指示
    input  logic rd_pop,      // 读侧消费 1 个事件确认
    input  logic rd_link_run, // 读侧链路运行标志（低电平时禁止消费并按单比特格雷跳变归零）
    output logic rd_ptr_zero  // 读侧格雷码指针已归零标志
);
    localparam integer ADDR_W = $clog2(DEPTH); // 事件计数索引位宽，由 DEPTH 派生
    localparam integer PTR_W  = ADDR_W + 1;    // 格雷码指针位宽，含 1 位回绕区分位

    // 写时钟域指针与读指针同步链
    logic [PTR_W-1:0] wptr_gray_q;
    (* keep = "true" *) logic [PTR_W-1:0] rptr_sync1_q;
    (* keep = "true" *) logic [PTR_W-1:0] rptr_sync2_q;

    // 读时钟域指针与写指针同步链
    logic [PTR_W-1:0] rptr_gray_q;
    (* keep = "true" *) logic [PTR_W-1:0] wptr_sync1_q;
    (* keep = "true" *) logic [PTR_W-1:0] wptr_sync2_q;

    // 读指针格雷码同步至写域
    always_ff @(posedge wr_clk or negedge wr_rst_n) begin
        if (!wr_rst_n) begin
            rptr_sync1_q <= {PTR_W{1'b0}};
            rptr_sync2_q <= {PTR_W{1'b0}};
        end else begin
            rptr_sync1_q <= rptr_gray_q;
            rptr_sync2_q <= rptr_sync1_q;
        end
    end

    // 写指针格雷码同步至读域
    always_ff @(posedge rd_clk or negedge rd_rst_n) begin
        if (!rd_rst_n) begin
            wptr_sync1_q <= {PTR_W{1'b0}};
            wptr_sync2_q <= {PTR_W{1'b0}};
        end else begin
            wptr_sync1_q <= wptr_gray_q;
            wptr_sync2_q <= wptr_sync1_q;
        end
    end

    // 写侧满判断、事件提交与格雷码指针更新
    logic [PTR_W-1:0] full_mask;
    logic             wr_full;
    logic             do_push;
    logic [PTR_W-1:0] wptr_bin;
    logic [PTR_W-1:0] wptr_bin_inc;
    logic [PTR_W-1:0] wptr_gray_inc;
    logic [PTR_W-1:0] wptr_gray_clr;
    logic [PTR_W-1:0] wptr_gray_next;
    integer           wb;

    always_comb begin
        wptr_bin[PTR_W-1] = wptr_gray_q[PTR_W-1];
        for (wb = PTR_W - 2; wb >= 0; wb = wb - 1) begin
            wptr_bin[wb] = wptr_bin[wb + 1] ^ wptr_gray_q[wb];
        end

        full_mask     = {~rptr_sync2_q[PTR_W-1:PTR_W-2], rptr_sync2_q[PTR_W-3:0]};
        wr_full       = (wptr_gray_q == full_mask);
        do_push       = wr_push && wr_link_run && (!wr_full);
        wptr_bin_inc  = wptr_bin + {{(PTR_W - 1){1'b0}}, do_push};
        wptr_gray_inc = (wptr_bin_inc >> 1) ^ wptr_bin_inc;

        wptr_gray_clr = wptr_gray_q & (wptr_gray_q - {{(PTR_W - 1){1'b0}}, 1'b1});

        if (!wr_link_run) begin
            wptr_gray_next = wptr_gray_clr;
        end else begin
            wptr_gray_next = wptr_gray_inc;
        end

        wr_accepted = do_push;
        wr_ptr_zero = (wptr_gray_q == {PTR_W{1'b0}});
    end

    always_ff @(posedge wr_clk or negedge wr_rst_n) begin
        if (!wr_rst_n) begin
            wptr_gray_q <= {PTR_W{1'b0}};
        end else begin
            wptr_gray_q <= wptr_gray_next;
        end
    end

    // 读侧空判断、事件消费与格雷码指针更新
    logic             raw_empty;
    logic             do_pop;
    logic [PTR_W-1:0] rptr_bin;
    logic [PTR_W-1:0] rptr_bin_inc;
    logic [PTR_W-1:0] rptr_gray_inc;
    logic [PTR_W-1:0] rptr_gray_clr;
    logic [PTR_W-1:0] rptr_gray_next;
    integer           rb;

    always_comb begin
        rptr_bin[PTR_W-1] = rptr_gray_q[PTR_W-1];
        for (rb = PTR_W - 2; rb >= 0; rb = rb - 1) begin
            rptr_bin[rb] = rptr_bin[rb + 1] ^ rptr_gray_q[rb];
        end

        raw_empty     = (rptr_gray_q == wptr_sync2_q);
        rd_valid      = rd_link_run && (!raw_empty);
        do_pop        = rd_valid && rd_pop;
        rptr_bin_inc  = rptr_bin + {{(PTR_W - 1){1'b0}}, do_pop};
        rptr_gray_inc = (rptr_bin_inc >> 1) ^ rptr_bin_inc;

        rptr_gray_clr = rptr_gray_q & (rptr_gray_q - {{(PTR_W - 1){1'b0}}, 1'b1});

        if (!rd_link_run) begin
            rptr_gray_next = rptr_gray_clr;
        end else begin
            rptr_gray_next = rptr_gray_inc;
        end

        rd_ptr_zero = (rptr_gray_q == {PTR_W{1'b0}});
    end

    always_ff @(posedge rd_clk or negedge rd_rst_n) begin
        if (!rd_rst_n) begin
            rptr_gray_q <= {PTR_W{1'b0}};
        end else begin
            rptr_gray_q <= rptr_gray_next;
        end
    end
endmodule
