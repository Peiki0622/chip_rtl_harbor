// ============================================================================
// 模块：axi4_bridge_sync2
// 功能：单比特双触发器异步时钟域同步器（低有效异步复位、本地时钟上升沿同步采样）。
// ============================================================================
module axi4_bridge_sync2 (
    // 目标时钟域时钟与复位
    input  logic dst_clk,   // 目标时钟域时钟，上升沿采样
    input  logic dst_rst_n, // 目标时钟域低有效异步复位，复位期间输出确定 0

    // 跨时钟域单比特输入与同步输出
    input  logic src_d,     // 源时钟域寄存器直出单比特信号
    output logic dst_q      // 目标时钟域两级同步后的单比特输出
);
    // 两级同步触发器，保留属性以防止综合阶段被错误合并或移除
    (* keep = "true" *) logic sync1_q;
    (* keep = "true" *) logic sync2_q;

    // 目标时钟域双触发器同步链
    always_ff @(posedge dst_clk or negedge dst_rst_n) begin
        if (!dst_rst_n) begin
            sync1_q <= 1'b0;
            sync2_q <= 1'b0;
        end else begin
            sync1_q <= src_d;
            sync2_q <= sync1_q;
        end
    end

    assign dst_q = sync2_q;
endmodule
