// 参数化异步 FIFO：格雷码指针直出并经 2-FF 跨时钟域同步，读侧支持先窥视后弹出的精确在途容量控制
module async_fifo #(
    parameter integer DATA_W = 32, // 存储数据位宽
    parameter integer DEPTH  = 8   // FIFO 深度（必须为 2 的幂且 >= 4）
) (
    input  logic                      wr_clk,
    input  logic                      wr_rst_n,
    input  logic                      wr_en,
    input  logic [DATA_W-1:0]         wr_data,
    output logic                      wr_full,
    output logic [$clog2(DEPTH):0]    wr_ptr_gray_out,
    input  logic                      rd_clk,
    input  logic                      rd_rst_n,
    input  logic                      rd_pop,
    output logic                      rd_empty,
    output logic                      rd_next_empty,
    output logic [DATA_W-1:0]         rd_data,
    output logic [DATA_W-1:0]         rd_next_data,
    output logic [$clog2(DEPTH):0]    rd_ptr_gray_out
);
    localparam integer ADDR_W = $clog2(DEPTH); // 存储阵列的地址位宽
    localparam integer PTR_W  = ADDR_W + 1;    // 含回绕位在内的指针位宽

    // 双端口存储阵列
    logic [DATA_W-1:0] mem [0:DEPTH-1];

    // 写时钟域指针与满标志
    logic [PTR_W-1:0] wr_ptr_bin;
    logic [PTR_W-1:0] wr_ptr_bin_next;
    logic [PTR_W-1:0] wr_ptr_gray;
    logic [PTR_W-1:0] wr_ptr_gray_next;
    logic [PTR_W-1:0] rd_ptr_gray_sync_w;
    logic             wr_full_next;
    logic             wr_full_q;
    logic             wr_fire;

    // 读时钟域指针与空标志
    logic [PTR_W-1:0] rd_ptr_bin;
    logic [PTR_W-1:0] rd_ptr_bin_inc;
    logic [PTR_W-1:0] rd_ptr_bin_next;
    logic [PTR_W-1:0] rd_ptr_gray;
    logic [PTR_W-1:0] rd_ptr_gray_inc;
    logic [PTR_W-1:0] rd_ptr_gray_next;
    logic [PTR_W-1:0] wr_ptr_gray_sync_r;
    logic             rd_fire;

    // 写指针同步到读时钟域
    cdc_sync_2ff #(
        .WIDTH (PTR_W)
    ) u_sync_wr_ptr (
        .dst_clk   (rd_clk),
        .dst_rst_n (rd_rst_n),
        .din       (wr_ptr_gray),
        .dout      (wr_ptr_gray_sync_r)
    );

    // 读指针同步到写时钟域
    cdc_sync_2ff #(
        .WIDTH (PTR_W)
    ) u_sync_rd_ptr (
        .dst_clk   (wr_clk),
        .dst_rst_n (wr_rst_n),
        .din       (rd_ptr_gray),
        .dout      (rd_ptr_gray_sync_w)
    );

    // 写侧组合逻辑
    assign wr_fire          = wr_en & (~wr_full_q);
    assign wr_ptr_bin_next  = wr_ptr_bin + {{(PTR_W-1){1'b0}}, wr_fire};
    assign wr_ptr_gray_next = (wr_ptr_bin_next >> 1) ^ wr_ptr_bin_next;
    assign wr_full_next     = (wr_ptr_gray_next == {~rd_ptr_gray_sync_w[PTR_W-1:PTR_W-2], rd_ptr_gray_sync_w[PTR_W-3:0]});

    // 写侧寄存器与存储写入
    always_ff @(posedge wr_clk or negedge wr_rst_n) begin
        if (!wr_rst_n) begin
            wr_ptr_bin  <= {PTR_W{1'b0}};
            wr_ptr_gray <= {PTR_W{1'b0}};
            wr_full_q   <= 1'b0;
        end else begin
            wr_ptr_bin  <= wr_ptr_bin_next;
            wr_ptr_gray <= wr_ptr_gray_next;
            wr_full_q   <= wr_full_next;
        end
    end

    always_ff @(posedge wr_clk) begin
        if (wr_fire) begin
            mem[wr_ptr_bin[ADDR_W-1:0]] <= wr_data;
        end
    end

    assign wr_full         = wr_full_q;
    assign wr_ptr_gray_out = wr_ptr_gray;

    // 读侧组合逻辑
    assign rd_empty         = (rd_ptr_gray == wr_ptr_gray_sync_r);
    assign rd_fire          = rd_pop & (~rd_empty);
    assign rd_ptr_bin_inc   = rd_ptr_bin + {{(PTR_W-1){1'b0}}, 1'b1};
    assign rd_ptr_gray_inc  = (rd_ptr_bin_inc >> 1) ^ rd_ptr_bin_inc;
    assign rd_ptr_bin_next  = rd_fire ? rd_ptr_bin_inc : rd_ptr_bin;
    assign rd_ptr_gray_next = rd_fire ? rd_ptr_gray_inc : rd_ptr_gray;
    assign rd_next_empty    = (rd_ptr_gray_inc == wr_ptr_gray_sync_r);

    // 读侧指针寄存器
    always_ff @(posedge rd_clk or negedge rd_rst_n) begin
        if (!rd_rst_n) begin
            rd_ptr_bin  <= {PTR_W{1'b0}};
            rd_ptr_gray <= {PTR_W{1'b0}};
        end else begin
            rd_ptr_bin  <= rd_ptr_bin_next;
            rd_ptr_gray <= rd_ptr_gray_next;
        end
    end

    assign rd_data         = mem[rd_ptr_bin[ADDR_W-1:0]];
    assign rd_next_data    = mem[rd_ptr_bin_inc[ADDR_W-1:0]];
    assign rd_ptr_gray_out = rd_ptr_gray;
endmodule
