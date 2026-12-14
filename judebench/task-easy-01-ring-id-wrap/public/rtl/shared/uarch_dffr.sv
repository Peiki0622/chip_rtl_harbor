//-----------------------------------------------------------------------------
// Shared Standard Primitive: `uarch_dffr`
// Parameterized active-high asynchronous-reset positive-edge D flip-flop
// with write-enable (`en`). Under `-DVAL_SENSITIZE`, unknown `reset` or `en`
// drives `q` to `'bx`.
// Standard: IEEE Std 1800-2012 (SystemVerilog-2012)
//-----------------------------------------------------------------------------

`include "uarch_header.sv"

module uarch_dffr #(parameter W=2)
(
  input  wire         reset,
  input  wire         clk,
  input  wire         en,
  input  wire [W-1:0] din,
  output reg  [W-1:0] q
);

  always_ff @(posedge clk or posedge reset)
  begin: u_q_w_1_0
    if (reset == 1'b1)
      q[(W-1):0] <= `UARCH_DFF_DELAY {(((W-1))-(0)+1){1'b0}};
`ifdef UARCH_XPROP_FLOP
    else if (reset == 1'b0 && en == 1'b1)
      q[(W-1):0] <= `UARCH_DFF_DELAY din[(W-1):0];
    else if (reset == 1'b0 && en == 1'b0)
    begin
    end
    else
      q[(W-1):0] <= `UARCH_DFF_DELAY {(((W-1))-(0)+1){1'bx}};
`else
    else if (en == 1'b1)
      q[(W-1):0] <= `UARCH_DFF_DELAY din[(W-1):0];
`endif
  end

endmodule

`define UARCH_UNDEFINE
`include "uarch_header.sv"
`undef UARCH_UNDEFINE
