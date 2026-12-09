// Top-Level Clockless 4-Phase Dual-Rail QDI 4x4 Wormhole Packet Switch

module qdi_wormhole_switch_4x4 #(
    parameter integer       DATA_W       = 8,
    parameter [3:0]         PORT_EN_MASK = 4'b1111
) (
    // Global active-low asynchronous reset
    input  logic                        rst_n,

    // 4 upstream 4-phase dual-rail Push input channels (S_FLIT_W = DATA_W + 8)
    input  logic [4*(DATA_W+8)-1:0]     s_flit_t,
    input  logic [4*(DATA_W+8)-1:0]     s_flit_f,
    output logic [3:0]                  s_ack,

    // 4 downstream 4-phase dual-rail Push output channels (M_FLIT_W = DATA_W + 9)
    output logic [4*(DATA_W+9)-1:0]     m_flit_t,
    output logic [4*(DATA_W+9)-1:0]     m_flit_f,
    input  logic [3:0]                  m_ack,

    // Dropped-packet audit 4-phase dual-rail Push output channel (ERR_W = 10)
    output logic [9:0]                  err_flit_t,
    output logic [9:0]                  err_flit_f,
    input  logic                        err_ack
);
    localparam integer S_FLIT_W = DATA_W + 8;
    localparam integer M_FLIT_W = DATA_W + 9;
    localparam integer ERR_W    = 10;

    // Flat packed crossbar interconnect buses (zero unpacked arrays)
    logic [16*M_FLIT_W-1:0] in_to_m_t;
    logic [16*M_FLIT_W-1:0] in_to_m_f;
    logic [15:0]            in_to_m_req;
    logic [15:0]            in_to_m_ack;

    logic [4*ERR_W-1:0]     xbar_err_t;
    logic [4*ERR_W-1:0]     xbar_err_f;
    logic [3:0]             in_to_err_req;
    logic [3:0]             in_to_err_ack;

    genvar i, j;
    generate
        for (i = 0; i < 4; i = i + 1) begin : g_in_port
            qdi_input_engine #(
                .DATA_W       (DATA_W),
                .PORT_EN_MASK (PORT_EN_MASK),
                .PORT_ID      (i[1:0]),
                .FIFO_STAGES  (6)
            ) u_in (
                .rst_n      (rst_n),
                .s_flit_t   (s_flit_t[i*S_FLIT_W +: S_FLIT_W]),
                .s_flit_f   (s_flit_f[i*S_FLIT_W +: S_FLIT_W]),
                .s_ack      (s_ack[i]),
                .tx_m_t     (in_to_m_t[i*4*M_FLIT_W +: 4*M_FLIT_W]),
                .tx_m_f     (in_to_m_f[i*4*M_FLIT_W +: 4*M_FLIT_W]),
                .tx_m_req   (in_to_m_req[i*4 +: 4]),
                .tx_m_ack   (in_to_m_ack[i*4 +: 4]),
                .tx_err_t   (xbar_err_t[i*ERR_W +: ERR_W]),
                .tx_err_f   (xbar_err_f[i*ERR_W +: ERR_W]),
                .tx_err_req (in_to_err_req[i]),
                .tx_err_ack (in_to_err_ack[i])
            );
        end

        for (j = 0; j < 4; j = j + 1) begin : g_out_port
            logic [4*M_FLIT_W-1:0] xbar_m_t;
            logic [4*M_FLIT_W-1:0] xbar_m_f;
            logic [3:0]            xbar_m_req;
            logic [3:0]            xbar_m_ack;

            for (i = 0; i < 4; i = i + 1) begin : g_xbar_lane
                assign xbar_m_t[i*M_FLIT_W +: M_FLIT_W] = in_to_m_t[(i*4 + j)*M_FLIT_W +: M_FLIT_W];
                assign xbar_m_f[i*M_FLIT_W +: M_FLIT_W] = in_to_m_f[(i*4 + j)*M_FLIT_W +: M_FLIT_W];
                assign xbar_m_req[i]                    = in_to_m_req[i*4 + j];
                assign in_to_m_ack[i*4 + j]             = xbar_m_ack[i];
            end

            qdi_wormhole_output_port #(
                .FLIT_W      (M_FLIT_W),
                .IS_WORMHOLE (1'b1)
            ) u_out_m (
                .rst_n      (rst_n),
                .in_flit_t  (xbar_m_t),
                .in_flit_f  (xbar_m_f),
                .in_req     (xbar_m_req),
                .in_ack     (xbar_m_ack),
                .out_flit_t (m_flit_t[j*M_FLIT_W +: M_FLIT_W]),
                .out_flit_f (m_flit_f[j*M_FLIT_W +: M_FLIT_W]),
                .out_ack    (m_ack[j])
            );
        end
    endgenerate

    qdi_wormhole_output_port #(
        .FLIT_W      (ERR_W),
        .IS_WORMHOLE (1'b0)
    ) u_out_err (
        .rst_n      (rst_n),
        .in_flit_t  (xbar_err_t),
        .in_flit_f  (xbar_err_f),
        .in_req     (in_to_err_req),
        .in_ack     (in_to_err_ack),
        .out_flit_t (err_flit_t),
        .out_flit_f (err_flit_f),
        .out_ack    (err_ack)
    );
endmodule
