//-----------------------------------------------------------------------------
// Shared Standard Primitive: `uarch_dff`
// Parameterized resetless positive-edge D flip-flop with write-enable (`en`).
// Under `-DVAL_SENSITIZE`, unwritten state remains `'bx` and unknown `en`
// corrupts `q` to `'bx`, requiring explicit valid-bit qualification downstream.
// Standard: IEEE Std 1800-2012 (SystemVerilog-2012)
//-----------------------------------------------------------------------------

`include "uarch_header.sv"

module uarch_dff #(parameter W=2)
(
  input  wire         clk,
  input  wire         en,
  input  wire [W-1:0] din,
  output reg  [W-1:0] q
);

  always_ff @(posedge clk)
  begin: u_q_w_1_0
    if (en == 1'b1)
      q[(W-1):0] <= `UARCH_DFF_DELAY din[(W-1):0];
`ifdef UARCH_XPROP_FLOP
    else if (en == 1'b0)
    begin
    end
    else
      q[(W-1):0] <= `UARCH_DFF_DELAY {(((W-1))-(0)+1){1'bx}};
`endif
  end

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
