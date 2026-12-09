---
doc_id: DOC-QDI-FUNCTIONS
status: active
authority: normative
owner: async-bench
---

# Functional Requirements (L1, F01–F08)

This document specifies parameterized width scaling, destination decoding and `TTL` decrement, wormhole packet locking, abnormal-packet draining and auditing, `CRC-8` payload verification, non-blocking spatial isolation, ordering, and fair arbitration during normal operation (`rst_n == 1'b1`).

## F01 Parameterized Flit Payload Width and Dual-Rail Channel Scaling {#F01}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

The module `MUST` support both `DATA_W = 8` and `DATA_W = 16` parameterizations, scaling all dual-rail input/output channels and whole-packet payload `CRC-8` verification across the configured payload width.

## F02 Port Enable Mask Decoding and Head-Flit `TTL` Decrement {#F02}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

A packet's target port and forwarding eligibility are determined by `dst` and `ttl` on its head flit (`sop == 1'b1`), supporting default `PORT_EN_MASK = 4'b1111` and any `4'h0 .. 4'hF` override: packets with `PORT_EN_MASK[dst] == 1'b1` and `ttl != 4'd0` `MUST` be routed to downstream port `j = dst` with the head flit's `ttl` decremented by `1` (all other head fields preserved), while subsequent flits (`sop == 1'b0`) of a multi-flit packet pass all fields unchanged except `crc_ok`.

## F03 Variable-Length Wormhole Atomic Channel Locking without Interleaving {#F03}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

The module `MUST` support variable-length wormhole packets of `1` to `16` flits; once any downstream port `j` begins emitting a packet's head flit, it `MUST` emit all flits of that packet consecutively in original order through the completion of the tail flit's (`eop == 1'b1`) 4-phase handshake, strictly forbidding flit interleaving from any other packet.

## F04 Expired or Disabled-Destination Packet Draining and Single-Frame `err` Audit {#F04}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

An abnormal packet whose head flit (`sop == 1'b1`) has `ttl == 4'd0` or targets a disabled port (`PORT_EN_MASK[dst] == 1'b0`) `MUST NOT` emit any transfer on `m_flit` or consume downstream bandwidth; the module `MUST` absorb all flits of that abnormal packet through `eop == 1'b1` and then emit exactly `1` corresponding audit summary frame on `err_flit` (field encoding per `QDI-IFACE-001`).

## F05 Whole-Packet Payload `CRC-8` Verification and Tail-Flit `crc_ok` Flag {#F05}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

For every valid packet forwarded to `m_flit`, the module `MUST` compute the remainder over all flits' `data[DATA_W-1:0]` fields from head to tail (concatenated MSB-first from `data[DATA_W-1]` down to `data[0]` within each flit) using standard `CRC-8/SMBus` (`poly = 0x07`, `init = 0x00`, `RefIn = false`, `RefOut = false`, `XorOut = 0x00`): non-tail flits (`eop == 1'b0`) `MUST` drive `crc_ok = 1'b0`; tail flits (`eop == 1'b1`) `MUST` drive `crc_ok = 1'b1` if and only if the whole-packet `CRC-8` remainder equals `8'h00`, and `1'b0` otherwise.

## F06 Non-Conflicting Full-Permutation Concurrency and Backpressure Isolation {#F06}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

The switch `MUST` support spatial concurrency across non-conflicting input-output port pairs (including any `4x4` bijection permutation) with non-blocking backpressure isolation: stalling a downstream `m_ack[j]` or `err_ack` `MUST NOT` block valid packets or audit frames on other paths that do not target the stalled port and whose source input port is not occupied by its own head-of-line stalled packet.

## F07 Strict FIFO Ordering per Source-Destination Pair {#F07}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

All packets (or audit frames) injected sequentially on the same upstream port `i` and targeting the same output channel (any downstream `m_flit` lane `j` or `err_flit`) `MUST` exit in strict upstream injection order with zero reordering, zero packet loss, and zero duplication.

## F08 Work-Conserving Output Arbitration and Multi-Source Equal-Share Fairness {#F08}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

Arbiters on every downstream port `j` (`0 <= j <= 3`) and on `err_flit` `MUST` be work-conserving; whenever any `M` (`M` in `{2, 3, 4}`) upstream ports continuously offer back-to-back equal-length valid packets to the same enabled downstream port `j` while the remaining `4 - M` upstream ports stay idle, over any window of `N >= 200` consecutive packets completed on port `j`, each active contending port `m`'s completed packet share `MUST` deviate from `1 / M` by at most `5%` (`|pkt_count_m / N - 1.0 / M| <= 0.05`).
