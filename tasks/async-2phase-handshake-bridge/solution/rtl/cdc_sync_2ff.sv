// 参数化两级触发器跨时钟域同步器
module cdc_sync_2ff #(
    parameter integer WIDTH = 1 // 同步信号位宽
) (
    input  logic             dst_clk,
    input  logic             dst_rst_n,
    input  logic [WIDTH-1:0] din,
    output logic [WIDTH-1:0] dout
);
    logic [WIDTH-1:0] sync_ff0;
    logic [WIDTH-1:0] sync_ff1;

    always_ff @(posedge dst_clk or negedge dst_rst_n) begin
        if (!dst_rst_n) begin
            sync_ff0 <= {WIDTH{1'b0}};
            sync_ff1 <= {WIDTH{1'b0}};
        end else begin
            sync_ff0 <= din;
            sync_ff1 <= sync_ff0;
        end
    end

    assign dout = sync_ff1;
endmodule
