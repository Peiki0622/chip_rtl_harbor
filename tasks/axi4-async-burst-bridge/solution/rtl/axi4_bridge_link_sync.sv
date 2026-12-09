// ============================================================================
// 模块：axi4_bridge_link_sync
// 功能：双异步时钟域 4 态格雷码链路重同步控制器。
//       仅使用各自本地低有效异步复位，确保任一单域短脉冲复位或错峰释放时，
//       双侧均在进入 RUN 态前将本地异步 FIFO 指针与状态安全归零，消除伪事务与伪脉冲。
// ============================================================================
module axi4_bridge_link_sync (
    // 时钟域 A 接口
    input  logic a_clk,           // 域 A 异步时钟，上升沿采样
    input  logic a_rst_n,         // 域 A 低有效异步复位
    input  logic a_local_zero,    // 域 A 本地所有跨该链路的指针/状态均已归零标志
    output logic a_run,           // 域 A 链路处于正常运行态（允许正常收发）
    output logic a_ready_or_run,  // 域 A 链路处于就绪或运行态

    // 时钟域 B 接口
    input  logic b_clk,           // 域 B 异步时钟，上升沿采样
    input  logic b_rst_n,         // 域 B 低有效异步复位
    input  logic b_local_zero,    // 域 B 本地所有跨该链路的指针/状态均已归零标志
    output logic b_run,           // 域 B 链路处于正常运行态（允许正常收发）
    output logic b_ready_or_run   // 域 B 链路处于就绪或运行态
);
    // 2-bit 二进制与格雷码链路状态编码（每条合法边仅 +1，对应格雷码单比特翻转）
    localparam [1:0] BIN_CLEAR  = 2'd0; // 复位与指针归零态（格雷码 2'b00）
    localparam [1:0] BIN_READY  = 2'd1; // 本地已归零，等待对端就绪（格雷码 2'b01）
    localparam [1:0] BIN_RUN    = 2'd2; // 链路已对齐，正常运行态（格雷码 2'b11）
    localparam [1:0] BIN_ABORT  = 2'd3; // 检测到对端复位，经单比特跳变回到 CLEAR（格雷码 2'b10）

    localparam [1:0] GRAY_CLEAR = 2'b00;
    localparam [1:0] GRAY_READY = 2'b01;
    localparam [1:0] GRAY_RUN   = 2'b11;
    localparam [1:0] GRAY_ABORT = 2'b10;

    // 域 A 格雷码状态与对端同步链（对端同步链复位为 GRAY_RUN，确保短脉冲复位不丢失）
    logic [1:0] a_st_gray_q;
    logic [1:0] a_st_bin;
    logic       a_step;
    logic [1:0] a_st_bin_next;
    logic [1:0] a_st_gray_next;
    (* keep = "true" *) logic [1:0] b_st_a1_q;
    (* keep = "true" *) logic [1:0] b_st_a2_q;

    // 域 B 格雷码状态与对端同步链
    logic [1:0] b_st_gray_q;
    logic [1:0] b_st_bin;
    logic       b_step;
    logic [1:0] b_st_bin_next;
    logic [1:0] b_st_gray_next;
    (* keep = "true" *) logic [1:0] a_st_b1_q;
    (* keep = "true" *) logic [1:0] a_st_b2_q;

    // 域 B 格雷码状态同步至域 A（2-FF）
    always_ff @(posedge a_clk or negedge a_rst_n) begin
        if (!a_rst_n) begin
            b_st_a1_q <= GRAY_RUN;
            b_st_a2_q <= GRAY_RUN;
        end else begin
            b_st_a1_q <= b_st_gray_q;
            b_st_a2_q <= b_st_a1_q;
        end
    end

    // 域 A 格雷码状态同步至域 B（2-FF）
    always_ff @(posedge b_clk or negedge b_rst_n) begin
        if (!b_rst_n) begin
            a_st_b1_q <= GRAY_RUN;
            a_st_b2_q <= GRAY_RUN;
        end else begin
            a_st_b1_q <= a_st_gray_q;
            a_st_b2_q <= a_st_b1_q;
        end
    end

    // 域 A 4 态单调格雷码状态转移
    always_comb begin
        a_st_bin[1] = a_st_gray_q[1];
        a_st_bin[0] = a_st_gray_q[1] ^ a_st_gray_q[0];
        case (a_st_bin)
            BIN_CLEAR: a_step = a_local_zero && ((b_st_a2_q == GRAY_CLEAR) || (b_st_a2_q == GRAY_READY));
            BIN_READY: a_step = a_local_zero && ((b_st_a2_q == GRAY_READY) || (b_st_a2_q == GRAY_RUN));
            BIN_RUN:   a_step = (b_st_a2_q == GRAY_CLEAR) || (b_st_a2_q == GRAY_ABORT);
            default:   a_step = 1'b1; // BIN_ABORT：下一拍单比特返回 BIN_CLEAR
        endcase
        a_st_bin_next  = a_st_bin + {1'b0, a_step};
        a_st_gray_next = (a_st_bin_next >> 1) ^ a_st_bin_next;
    end

    // 域 B 4 态单调格雷码状态转移
    always_comb begin
        b_st_bin[1] = b_st_gray_q[1];
        b_st_bin[0] = b_st_gray_q[1] ^ b_st_gray_q[0];
        case (b_st_bin)
            BIN_CLEAR: b_step = b_local_zero && ((a_st_b2_q == GRAY_CLEAR) || (a_st_b2_q == GRAY_READY));
            BIN_READY: b_step = b_local_zero && ((a_st_b2_q == GRAY_READY) || (a_st_b2_q == GRAY_RUN));
            BIN_RUN:   b_step = (a_st_b2_q == GRAY_CLEAR) || (a_st_b2_q == GRAY_ABORT);
            default:   b_step = 1'b1; // BIN_ABORT：下一拍单比特返回 BIN_CLEAR
        endcase
        b_st_bin_next  = b_st_bin + {1'b0, b_step};
        b_st_gray_next = (b_st_bin_next >> 1) ^ b_st_bin_next;
    end

    always_ff @(posedge a_clk or negedge a_rst_n) begin
        if (!a_rst_n) begin
            a_st_gray_q <= GRAY_CLEAR;
        end else begin
            a_st_gray_q <= a_st_gray_next;
        end
    end

    always_ff @(posedge b_clk or negedge b_rst_n) begin
        if (!b_rst_n) begin
            b_st_gray_q <= GRAY_CLEAR;
        end else begin
            b_st_gray_q <= b_st_gray_next;
        end
    end

    assign a_run          = (a_st_bin_next == BIN_RUN);
    assign a_ready_or_run = (a_st_bin_next == BIN_READY) || (a_st_bin_next == BIN_RUN);
    assign b_run          = (b_st_bin_next == BIN_RUN);
    assign b_ready_or_run = (b_st_bin_next == BIN_READY) || (b_st_bin_next == BIN_RUN);
endmodule
