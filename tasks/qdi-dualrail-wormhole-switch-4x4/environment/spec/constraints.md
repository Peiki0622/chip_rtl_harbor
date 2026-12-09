---
doc_id: DOC-QDI-CONSTRAINTS
status: active
authority: normative
owner: async-bench
---

# Submission Boundary, Clockless QDI Synthesizability Gates, and Environment Assumptions (L1)

## SYN01 Deliverable Directory and Filelist Boundary {#SYN-001}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

All candidate Verilog/SystemVerilog source files `MUST` reside inside `/work/rtl/` (subdirectories and multi-module hierarchy are permitted) and be listed in compilation order, one relative regular-file path per line (blank lines and `#` comment lines allowed), in `/work/rtl/filelist.f`. Submissions `MUST NOT` use absolute paths, `..` parent traversal, symbolic links, or read/include any file outside `/work/rtl/`; `/work/public/` and `/work/spec/` are read-only.

## SYN02 Clockless Synthesizability Boundary, Async State Stability, and SKY130HD Limits {#SYN-002}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

The RTL `MUST` be purely clockless, synthesizable QDI digital logic: `#` delay statements, `initial`/`final` blocks, variable or port declaration initializers (except `parameter`/`localparam` and continuous `assign` nets), `always_ff`, `posedge`/`negedge` edge events and edge-triggered flip-flops, memory macros, self-oscillating combinational loops, undriven or multiply-driven nets, `force`/`release`/`bind`, DPI imports, and `$` system tasks/functions other than `$clog2`/`$bits`/`$signed`/`$unsigned` are strictly forbidden. On the SKY130HD synthesized gate-level netlist (default parameters), maximum inter-stage propagation delay `MUST NOT` exceed `8.0 ns` and total mapped standard-cell area `MUST NOT` exceed `350,000` `NAND2`-equivalent gates (`GE`).

## ENV01 External Upstream and Downstream 4-Phase Dual-Rail Persistency Assumption {#ENV-001}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

While `rst_n == 1'b1`, all external upstream senders and downstream/audit receivers `MUST` obey standard 4-phase return-to-zero `1-of-2` dual-rail input persistency (upstream never drives illegal `2'b11` codewords and holds dual-rail inputs stable until `s_ack` completes the corresponding phase; downstream `m_ack` and `err_ack` transition monotonically only after observing all rails valid or all rails returned to spacer on the corresponding output channel).

## ENV02 Asynchronous Reset Hold and Pre-Release Input Quiescence Assumption {#ENV-002}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

During every reset assertion, the external environment `MUST` hold `rst_n == 1'b0` until internal state settles, and prior to deasserting `rst_n` (`0 -> 1`) `MUST` drive and hold `s_flit_t`, `s_flit_f`, `m_ack`, and `err_ack` all at `0` until reset release completes.

## ENV03 Upstream Wormhole Packet Framing Validity and Bounded Response Assumption {#ENV-003}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

Unless interrupted by a mid-packet reset, every packet injected on an upstream port `MUST` be a well-formed `1 .. 16`-flit `sop`/`eop` wormhole frame; in scenarios evaluating `T06` bounded waiting and `F08` equal-share fairness, external in-flight multi-flit supply and downstream acknowledgments complete within finite time.
