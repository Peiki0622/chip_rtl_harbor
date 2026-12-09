// 异步复位同步释放桥：异步断言、本地时钟上升沿两级同步释放
module async_rst_sync (
    input  logic clk,
    input  logic rst_n,
    output logic rst_sync_n
);
    logic sync_ff0;
    logic sync_ff1;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sync_ff0 <= 1'b0;
            sync_ff1 <= 1'b0;
        end else begin
            sync_ff0 <= 1'b1;
            sync_ff1 <= sync_ff0;
        end
    end

    assign rst_sync_n = sync_ff1;
endmodule
