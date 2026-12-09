---
doc_id: DOC-CONSTRAINTS
status: active
authority: normative
owner: rtl-team
---

# Deliverable Boundary, Synthesis Constraints, and Environment Assumptions (L1)

## RTL Deliverable Boundary {#SYN-001}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

All synthesizable RTL `MUST` reside under `/work/rtl/` and be listed in compilation order—one relative file path per line—in `/work/rtl/filelist.f`, implementing the complete top-level module `async_2phase_handshake_bridge`. The filelist `MUST NOT` reference files outside `/work/rtl/`, absolute paths, `..` parent paths, external cell libraries, or vendor primitives, and `MUST NOT` include testbenches, simulation-only code, or temporary build artifacts. The delivered top module `MUST` match the parameter and port tables of `IFACE-001` 1:1 across all legal parameter combinations.

## Synthesizability, Cross-Domain Safety, and Physical Constraints {#SYN-002}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

Delivered RTL `MUST` be purely synthesizable and CDC-safe SystemVerilog: it `MUST NOT` use `#delay`, `initial` / `final`, `force` / `release`, non-synthesizable system tasks, level-sensitive latches, or combinational loops, `MUST NOT` rely on dedicated asynchronous primitives or vendor technology macros, and `MUST` satisfy the reset quiescence and glitch-free requirements of `T01` and `T02`. On the SKY130HD synthesized gate-level netlist (default parameters, pre-place-and-route), all `3` asynchronous clock domains `MUST` close static timing at a `20.0 ns` clock period and total mapped area `MUST NOT` exceed `250,000` `NAND2`-equivalent gates (`GE`).

## Three-Domain Asynchronous Clock Independence Assumption {#ENV-001}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`src_clk`, `dst_clk`, and `cfg_clk` are supplied externally and are mutually asynchronous: no pair `MUST` have any fixed phase relationship, integer multiple, or divider ratio, and each clock may exhibit independent frequency offset and cycle jitter. All three clocks `MUST` toggle continuously from power-up without stopping.

## Reset Sequencing and Quiescent Window Assumption {#ENV-002}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

All three active-low resets `MUST` be stably asserted at power-up before local clocks begin toggling and may subsequently deassert at arbitrary times, in any order, with arbitrary intervals. Any runtime reset assertion `MUST` occur only after the bridge is completely drained and quiescent (zero in-flight beats in both directions and `stat_busy == 0`). From the assertion of any domain reset until all three resets have deasserted and passed their effective local clock release edges, the external environment `MUST` hold `fwd_in_valid == 0`, `cfg_stat_clr == 0`, `dst_ack == 0`, and `rsp_req == 0`, restarting cleanly from empty state.

## External Handshake Persistency Assumption {#ENV-003}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

External upstream logic `MUST` obey standard `VALID`/`READY` persistency: once `fwd_in_valid` asserts, it `MUST NOT` deassert prior to handshake completion, and `fwd_in_data` and `fwd_in_last` `MUST` remain stable until accepted. On `dst`, external downstream logic `MUST` transition `dst_ack` only after observing a valid `dst_req` initiation; on `rsp`, external upstream logic `MUST` hold `rsp_req` and `rsp_data` stable until observing the corresponding `rsp_ack` acknowledgment. `bwd_out_ready` may toggle arbitrarily in `src_clk`.

## Quasi-Static Protocol Mode Configuration Assumption {#ENV-004}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`cfg_4phase_en` `MUST` be quasi-static and switch only while the bridge is drained and quiescent: prior to switching, `stat_busy` `MUST` have remained `0` for `32` consecutive `cfg_clk` cycles with zero in-flight beats in both directions and `dst_req`, `dst_ack`, `rsp_req`, and `rsp_ack` all at `0`; after switching, the new value `MUST` remain stable with no traffic applied for at least `32` consecutive `cfg_clk` cycles.

## Fair Peer Response and Deterministic Input Assumption {#ENV-005}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

Under fair liveness evaluation environments, `dst_ack` and `bwd_out_ready` `MUST` eventually respond without stalling forever and `fwd_in_valid` and `rsp_req` supply `MUST NOT` stall permanently, guaranteeing eventual lossless in-order delivery without deadlock or starvation (and bounded end-to-end latency whenever peer response time is bounded). Instantiation parameters `MUST` be drawn from the legal sets in `IFACE-001`, and all non-clock/reset inputs `MUST` be deterministic binary values (free of `X`/`Z`) at their sampling clock edges.
