//-----------------------------------------------------------------------------
// Standard Register Delay & 4-State Simulation X-Propagation Macros
// SystemVerilog-2012 (IEEE Std 1800-2012)
//-----------------------------------------------------------------------------

`ifndef UARCH_UNDEFINE

`define UARCH_DFF_DELAY
`define UARCH_LATCH_DELAY

`ifdef VAL_SENSITIZE
  `define UARCH_XPROP_FLOP
  `define UARCH_XPROP_CASE
`endif

`else

`undef UARCH_DFF_DELAY
`undef UARCH_LATCH_DELAY
`undef UARCH_XPROP_FLOP
`undef UARCH_XPROP_CASE

`endif
