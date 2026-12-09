// ============================================================================
// 模块：axi4_bridge_cdc_fifo
// 功能：格雷码异步数据 FIFO（带读域寄存 FWFT 输出级与对端复位单调指针重同步）。
// 约束：DEPTH 必须为 2 的幂且 >= 4。
// ============================================================================
module axi4_bridge_cdc_fifo #(
    parameter integer WIDTH = 32, // FIFO 单拍负载位宽（比特，须 >= 1）
    parameter integer DEPTH = 8   // FIFO 缓冲深度（拍数，须为 2 的幂且 >= 4）
) (
    // 写时钟域时钟与复位
    input  logic             wr_clk,        // 写侧异步时钟，上升沿采样
    input  logic             wr_rst_n,      // 写侧低有效异步复位

    // 写侧控制、数据与链路运行协同接口
    input  logic             wr_push,       // 写侧入队请求（调用方保证仅在非满时置高）
    input  logic [WIDTH-1:0] wr_data,       // 写侧待入队负载数据
    input  logic             wr_link_run,   // 写侧链路运行标志（低电平时禁止写入并按单比特格雷跳变归零）
    output logic             wr_full_next,  // 写侧下一拍不可写标志（用于调用方寄存化生成 ready）
    output logic             wr_ptr_zero,   // 写侧格雷码指针已归零标志

    // 读时钟域时钟与复位
    input  logic             rd_clk,        // 读侧异步时钟，上升沿采样
    input  logic             rd_rst_n,      // 读侧低有效异步复位

    // 读侧寄存 FWFT 输出与链路运行协同接口
    output logic             rd_valid,      // 读侧寄存输出有效指示（高电平期间 rd_data 稳定保持）
    input  logic             rd_ready,      // 读侧下游就绪指示，与 rd_valid 同高时成交 1 拍
    output logic [WIDTH-1:0] rd_data,       // 读侧寄存输出负载数据
    input  logic             rd_link_run,   // 读侧链路运行标志（低电平时禁止出队并按单比特格雷跳变归零）
    output logic             rd_ptr_zero    // 读侧格雷码指针及输出级均已归零标志
);
    localparam integer ADDR_W = $clog2(DEPTH); // 存储阵列索引位宽，由 DEPTH 派生（2^ADDR_W == DEPTH）
    localparam integer PTR_W  = ADDR_W + 1;    // 读写指针位宽，比索引多 1 位用于区分空满回绕

    // ------------------------------------------------------------------------
    // 写时钟域寄存器与同步链
    // ------------------------------------------------------------------------
    logic [PTR_W-1:0] wptr_gray_q;
    (* keep = "true" *) logic [PTR_W-1:0] rptr_sync1_q;
    (* keep = "true" *) logic [PTR_W-1:0] rptr_sync2_q;
    logic [WIDTH-1:0] mem_q [0:DEPTH-1];

    // ------------------------------------------------------------------------
    // 读时钟域寄存器与同步链
    // ------------------------------------------------------------------------
    logic [PTR_W-1:0] rptr_gray_q;
    (* keep = "true" *) logic [PTR_W-1:0] wptr_sync1_q;
    (* keep = "true" *) logic [PTR_W-1:0] wptr_sync2_q;
    logic             rd_valid_q;
    logic [WIDTH-1:0] rd_data_q;

    // 读指针格雷码同步至写时钟域（双触发器）
    always_ff @(posedge wr_clk or negedge wr_rst_n) begin
        if (!wr_rst_n) begin
            rptr_sync1_q <= {PTR_W{1'b0}};
            rptr_sync2_q <= {PTR_W{1'b0}};
        end else begin
            rptr_sync1_q <= rptr_gray_q;
            rptr_sync2_q <= rptr_sync1_q;
        end
    end

    // 写指针格雷码同步至读时钟域（双触发器）
    always_ff @(posedge rd_clk or negedge rd_rst_n) begin
        if (!rd_rst_n) begin
            wptr_sync1_q <= {PTR_W{1'b0}};
            wptr_sync2_q <= {PTR_W{1'b0}};
        end else begin
            wptr_sync1_q <= wptr_gray_q;
            wptr_sync2_q <= wptr_sync1_q;
        end
    end

    // ------------------------------------------------------------------------
    // 写侧满判断、入队控制与格雷码指针更新
    // ------------------------------------------------------------------------
    logic [PTR_W-1:0] full_mask;
    logic             wr_full;
    logic             wr_want;
    logic             wr_step;
    logic             do_push;
    logic [PTR_W-1:0] wptr_bin;
    logic [PTR_W-1:0] wptr_bin_next;
    logic [PTR_W-1:0] wptr_gray_next;
    integer           wb;

    always_comb begin
        wptr_bin[PTR_W-1] = wptr_gray_q[PTR_W-1];
        for (wb = PTR_W - 2; wb >= 0; wb = wb - 1) begin
            wptr_bin[wb] = wptr_bin[wb + 1] ^ wptr_gray_q[wb];
        end

        full_mask      = {~rptr_sync2_q[PTR_W-1:PTR_W-2], rptr_sync2_q[PTR_W-3:0]};
        wr_full        = (wptr_gray_q == full_mask);
        // 链路重建期间仅在非满且未归零时单调前向递增回绕至 0，始终维持 0 <= wptr - rptr <= DEPTH
        wr_want        = wr_link_run ? wr_push : (wptr_gray_q != {PTR_W{1'b0}});
        wr_step        = wr_want && (!wr_full);
        do_push        = wr_link_run && wr_step;
        wptr_bin_next  = wptr_bin + {{(PTR_W - 1){1'b0}}, wr_step};
        wptr_gray_next = (wptr_bin_next >> 1) ^ wptr_bin_next;

        wr_full_next = (!wr_link_run) || (wptr_gray_next == full_mask);
        wr_ptr_zero  = (wptr_gray_q == {PTR_W{1'b0}}) && (rptr_sync2_q == {PTR_W{1'b0}});
    end

    // 写侧格雷码指针寄存器
    always_ff @(posedge wr_clk or negedge wr_rst_n) begin
        if (!wr_rst_n) begin
            wptr_gray_q <= {PTR_W{1'b0}};
        end else begin
            wptr_gray_q <= wptr_gray_next;
        end
    end

    // 写侧存储寄存器阵列，每个表项独立复位并按写索引更新
    genvar g;
    generate
        for (g = 0; g < DEPTH; g = g + 1) begin : gen_mem_slot
            always_ff @(posedge wr_clk or negedge wr_rst_n) begin
                if (!wr_rst_n) begin
                    mem_q[g] <= {WIDTH{1'b0}};
                end else if (do_push && (wptr_bin[ADDR_W-1:0] == g[ADDR_W-1:0])) begin
                    mem_q[g] <= wr_data;
                end
            end
        end
    endgenerate

    // ------------------------------------------------------------------------
    // 读侧存储多路选择、空判断、预取输出级与格雷码指针更新
    // ------------------------------------------------------------------------
    logic [WIDTH-1:0] rd_mux_data;
    logic             raw_empty;
    logic             stage_can_ld;
    logic             rd_want;
    logic             rd_step;
    logic             do_pop;
    logic [PTR_W-1:0] rptr_bin;
    logic [PTR_W-1:0] rptr_bin_next;
    logic [PTR_W-1:0] rptr_gray_next;
    integer           idx;
    integer           rb;

    always_comb begin
        rptr_bin[PTR_W-1] = rptr_gray_q[PTR_W-1];
        for (rb = PTR_W - 2; rb >= 0; rb = rb - 1) begin
            rptr_bin[rb] = rptr_bin[rb + 1] ^ rptr_gray_q[rb];
        end

        rd_mux_data = {WIDTH{1'b0}};
        for (idx = 0; idx < DEPTH; idx = idx + 1) begin
            if (rptr_bin[ADDR_W-1:0] == idx[ADDR_W-1:0]) begin
                rd_mux_data = mem_q[idx];
            end
        end

        raw_empty      = (rptr_gray_q == wptr_sync2_q);
        stage_can_ld   = (!rd_valid_q) || rd_ready;
        // 链路重建期间非空时静默排空追赶写指针直至双侧归零，且不驱动 rd_valid_q
        rd_want        = (!rd_link_run) || stage_can_ld;
        rd_step        = rd_want && (!raw_empty);
        do_pop         = rd_link_run && rd_step;
        rptr_bin_next  = rptr_bin + {{(PTR_W - 1){1'b0}}, rd_step};
        rptr_gray_next = (rptr_bin_next >> 1) ^ rptr_bin_next;

        rd_ptr_zero = (rptr_gray_q == {PTR_W{1'b0}}) && (wptr_sync2_q == {PTR_W{1'b0}}) && (!rd_valid_q);
    end

    // 读侧格雷码指针寄存器
    always_ff @(posedge rd_clk or negedge rd_rst_n) begin
        if (!rd_rst_n) begin
            rptr_gray_q <= {PTR_W{1'b0}};
        end else begin
            rptr_gray_q <= rptr_gray_next;
        end
    end

    // 读侧寄存 FWFT 输出级（保证本地沿更新、背压严格保持与复位即时清零）
    always_ff @(posedge rd_clk or negedge rd_rst_n) begin
        if (!rd_rst_n) begin
            rd_valid_q <= 1'b0;
            rd_data_q  <= {WIDTH{1'b0}};
        end else if (!rd_link_run) begin
            rd_valid_q <= 1'b0;
            rd_data_q  <= {WIDTH{1'b0}};
        end else if (do_pop) begin
            rd_valid_q <= 1'b1;
            rd_data_q  <= rd_mux_data;
        end else if (rd_ready) begin
            rd_valid_q <= 1'b0;
        end
    end

    assign rd_valid = rd_valid_q;
    assign rd_data  = rd_data_q;
endmodule
