---
doc_id: DOC-QDI-TIMING
status: active
authority: normative
owner: async-bench
---

# Delay Model, Asynchronous Reset, and 4-Phase Handshake Timing (L1, T01–T06)

This document specifies the 4-phase dual-rail handshake protocol under the clockless QDI delay model, asynchronous reset precedence, in-flight slack capacity, cut-through flit progression, and starvation-free liveness. Except for `T02` and `T03` which govern `rst_n == 1'b0`, all clauses apply during normal operation (`rst_n == 1'b1`); asserting `rst_n == 1'b0` at any instant has highest asynchronous precedence and unconditionally overrides normal handshake retention and channel locks.

## T01 Quasi-Delay-Insensitive (QDI) Model and Hazard-Free 4-Phase Dual-Rail Compliance {#T01}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

The module operates under the clockless Quasi-Delay-Insensitive (`QDI`) delay model (arbitrary finite positive gate delays, assuming isochronic forks only on local fanouts). While `rst_n == 1'b1`, all upstream input ports, downstream output ports, and the error-audit output port `MUST` strictly obey the hazard-free 4-phase return-to-zero `1-of-2` dual-rail push handshake protocol; no dual-rail output bit `MUST` ever emit the illegal codeword `2'b11` or exhibit non-monotonic glitches.

## T02 Immediate All-Spacer and Zero-Ack Quiescence During Active Reset {#T02}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

`rst_n` is the global active-low asynchronous reset. Whenever `rst_n == 1'b0` (including power-on initialization and asynchronous assertion mid-operation during any 4-phase handshake phase), the module `MUST` immediately drive and hold all outputs to their deterministic empty state without waiting for any external input or `ack` transition: `s_ack[3:0] == 4'b0000`, `m_flit_t == '0`, `m_flit_f == '0`, `err_flit_t == 10'h0`, and `err_flit_f == 10'h0`. No output port `MUST` ever be high-impedance (`Z`), nor emit unknown (`X`) values during normal operation under deterministic binary inputs.

## T03 Mid-Transaction Asynchronous Reset Flush and Clean Recovery {#T03}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

If `rst_n == 1'b0` is asserted asynchronously in the middle of any active transfer or arbitration contention and subsequently deasserted (`0 -> 1`) once the input quiescence precondition of `ENV-002` holds, the module `MUST` cleanly return to its initial idle state; packets injected on any port after reset release `MUST NOT` suffer any stall, misalignment, or `CRC-8` corruption from aborted pre-reset transactions.

## T04 Per-Channel Clockless In-Flight Elastic Slack Lower Bound {#T04}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

Starting from the idle state after reset release, when any single upstream port `i` (`0 <= i <= 3`) consecutively injects valid packet flits destined for an enabled downstream port `j` while downstream port `j` holds `m_ack[j] == 1'b0` without acknowledging the first output flit (and all other ports remain idle), upstream port `i` `MUST` be able to complete at least `4` full 4-phase input flit handshakes.

## T05 Flit-by-Flit Cut-Through Progression for Multi-Flit Wormhole Packets {#T05}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

When the switch is idle without contention and the target downstream port is ready, once upstream port `i` injects any non-tail flit (`eop == 1'b0`) of a valid multi-flit packet toward an enabled downstream port `j`, downstream port `j` `MUST` emit that flit and complete its 4-phase handshake even if upstream port `i` has not yet injected subsequent flits of the packet.

## T06 Deadlock-Free and Starvation-Free Bounded Waiting Under Contention {#T06}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

Under sustained concurrent contention from multiple upstream ports targeting the same enabled downstream port `j` (or concurrent abnormal packets contending for `err_flit`) while the external environment satisfies bounded response (`ENV-003`), every valid packet injected on any upstream port `i` (or every fully absorbed abnormal packet) `MUST` be granted and transmitted within a finite number of competing packets (or audit frames) on that output channel, without deadlock, livelock, or starvation.
