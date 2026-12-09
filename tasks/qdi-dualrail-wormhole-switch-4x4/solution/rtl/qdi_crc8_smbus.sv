// Pure Dual-Rail Monotonic CRC-8/SMBus (poly = 0x07, init = 0x00, refin = false, refout = false, xorout = 0x00)

module qdi_crc8_byte_dr (
    input  logic [7:0] crc_in_t,
    input  logic [7:0] crc_in_f,
    input  logic [7:0] byte_t,
    input  logic [7:0] byte_f,
    output logic [7:0] crc_out_t,
    output logic [7:0] crc_out_f
);
    logic [7:0] x_t;
    logic [7:0] x_f;

    logic x06_t, x06_f;
    logic x12_t, x12_f;
    logic x34_t, x34_f;
    logic x56_t, x56_f;
    logic x37_t, x37_f;

    genvar b;
    generate
        for (b = 0; b < 8; b = b + 1) begin : g_x
            qdi_dr_xor2 u_x (
                .a_t (crc_in_t[b]),
                .a_f (crc_in_f[b]),
                .b_t (byte_t[b]),
                .b_f (byte_f[b]),
                .y_t (x_t[b]),
                .y_f (x_f[b])
            );
        end
    endgenerate

    // Shared sub-XORs (balanced depth 3 total)
    qdi_dr_xor2 u_x06 (.a_t(x_t[0]), .a_f(x_f[0]), .b_t(x_t[6]), .b_f(x_f[6]), .y_t(x06_t), .y_f(x06_f));
    qdi_dr_xor2 u_x12 (.a_t(x_t[1]), .a_f(x_f[1]), .b_t(x_t[2]), .b_f(x_f[2]), .y_t(x12_t), .y_f(x12_f));
    qdi_dr_xor2 u_x34 (.a_t(x_t[3]), .a_f(x_f[3]), .b_t(x_t[4]), .b_f(x_f[4]), .y_t(x34_t), .y_f(x34_f));
    qdi_dr_xor2 u_x56 (.a_t(x_t[5]), .a_f(x_f[5]), .b_t(x_t[6]), .b_f(x_f[6]), .y_t(x56_t), .y_f(x56_f));
    qdi_dr_xor2 u_x37 (.a_t(x_t[3]), .a_f(x_f[3]), .b_t(x_t[7]), .b_f(x_f[7]), .y_t(x37_t), .y_f(x37_f));

    // next[0] = x[0] ^ x[6] ^ x[7]
    qdi_dr_xor2 u_n0 (.a_t(x06_t),  .a_f(x06_f),  .b_t(x_t[7]), .b_f(x_f[7]), .y_t(crc_out_t[0]), .y_f(crc_out_f[0]));
    // next[1] = x[0] ^ x[1] ^ x[6]
    qdi_dr_xor2 u_n1 (.a_t(x06_t),  .a_f(x06_f),  .b_t(x_t[1]), .b_f(x_f[1]), .y_t(crc_out_t[1]), .y_f(crc_out_f[1]));
    // next[2] = x[0] ^ x[1] ^ x[2] ^ x[6]
    qdi_dr_xor2 u_n2 (.a_t(x06_t),  .a_f(x06_f),  .b_t(x12_t),  .b_f(x12_f),  .y_t(crc_out_t[2]), .y_f(crc_out_f[2]));
    // next[3] = x[1] ^ x[2] ^ x[3] ^ x[7]
    qdi_dr_xor2 u_n3 (.a_t(x12_t),  .a_f(x12_f),  .b_t(x37_t),  .b_f(x37_f),  .y_t(crc_out_t[3]), .y_f(crc_out_f[3]));
    // next[4] = x[2] ^ x[3] ^ x[4]
    qdi_dr_xor2 u_n4 (.a_t(x_t[2]), .a_f(x_f[2]), .b_t(x34_t),  .b_f(x34_f),  .y_t(crc_out_t[4]), .y_f(crc_out_f[4]));
    // next[5] = x[3] ^ x[4] ^ x[5]
    qdi_dr_xor2 u_n5 (.a_t(x34_t),  .a_f(x34_f),  .b_t(x_t[5]), .b_f(x_f[5]), .y_t(crc_out_t[5]), .y_f(crc_out_f[5]));
    // next[6] = x[4] ^ x[5] ^ x[6]
    qdi_dr_xor2 u_n6 (.a_t(x_t[4]), .a_f(x_f[4]), .b_t(x56_t),  .b_f(x56_f),  .y_t(crc_out_t[6]), .y_f(crc_out_f[6]));
    // next[7] = x[5] ^ x[6] ^ x[7]
    qdi_dr_xor2 u_n7 (.a_t(x56_t),  .a_f(x56_f),  .b_t(x_t[7]), .b_f(x_f[7]), .y_t(crc_out_t[7]), .y_f(crc_out_f[7]));
endmodule

module qdi_crc8_flit_dr #(
    parameter integer DATA_W = 8
) (
    input  logic [7:0]        crc_in_t,
    input  logic [7:0]        crc_in_f,
    input  logic [DATA_W-1:0] data_t,
    input  logic [DATA_W-1:0] data_f,
    output logic [7:0]        crc_out_t,
    output logic [7:0]        crc_out_f
);
    generate
        if (DATA_W == 16) begin : g_w16
            logic [7:0] mid_t;
            logic [7:0] mid_f;

            qdi_crc8_byte_dr u_hi (
                .crc_in_t  (crc_in_t),
                .crc_in_f  (crc_in_f),
                .byte_t    (data_t[15:8]),
                .byte_f    (data_f[15:8]),
                .crc_out_t (mid_t),
                .crc_out_f (mid_f)
            );

            qdi_crc8_byte_dr u_lo (
                .crc_in_t  (mid_t),
                .crc_in_f  (mid_f),
                .byte_t    (data_t[7:0]),
                .byte_f    (data_f[7:0]),
                .crc_out_t (crc_out_t),
                .crc_out_f (crc_out_f)
            );
        end else begin : g_w8
            qdi_crc8_byte_dr u_b0 (
                .crc_in_t  (crc_in_t),
                .crc_in_f  (crc_in_f),
                .byte_t    (data_t[7:0]),
                .byte_f    (data_f[7:0]),
                .crc_out_t (crc_out_t),
                .crc_out_f (crc_out_f)
            );
        end
    endgenerate
endmodule
