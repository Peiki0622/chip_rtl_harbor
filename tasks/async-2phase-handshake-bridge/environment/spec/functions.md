---
doc_id: DOC-FUNCTIONS
status: active
authority: normative
owner: rtl-team
---

# Functional Contract (L1)

## Forward End-to-End Lossless In-Order Delivery {#F01}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

Once all three domain resets have released, every forward beat accepted on `fwd_in` `MUST` complete a `dst`-side handshake delivery (per `T04` or `T05`) exactly once—with zero beat loss, zero duplication, and zero reordering. On each delivered beat, `dst_data` and `dst_last` `MUST` match the corresponding accepted beat's `fwd_in_data` and `fwd_in_last` bit-for-bit, preserving exact packet boundaries.

## Backward End-to-End Lossless In-Order Delivery {#F02}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

Once all three domain resets have released, every backward beat acknowledged on `rsp` per `T06` `MUST` be delivered on `src_clk` via `bwd_out_valid && bwd_out_ready` exactly once—with zero beat loss, zero duplication, and zero reordering. On each delivered beat, `bwd_out_data` `MUST` match the `rsp_data` value captured when that beat was acknowledged bit-for-bit.

## Protocol Mode Switching {#F03}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`cfg_4phase_en` `MUST` switch only during idle quiescence when `stat_busy == 0` (per `ENV-004`). Following a switch, all subsequent forward transfers `MUST` obey `T04` or `T05` and all subsequent backward transfers `MUST` obey `T06` for the selected mode. Switching `cfg_4phase_en` `MUST NOT` emit any uninitiated spurious handshake, nor duplicate or drop any beat.

## Full-Duplex Bidirectional Independence {#F04}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

While forward delivery is stalled indefinitely because `dst_ack` does not acknowledge, the backward path `MUST` continue acknowledging on `rsp` per `T06` and delivering all backward beats in order on `bwd_out`. Conversely, while backward delivery is stalled indefinitely because `bwd_out_ready == 0`, the forward path `MUST` continue completing `dst`-side deliveries per `T04` or `T05`. Handshakes, backpressure, and telemetry tracking across the two directions `MUST` be mutually non-blocking.

## In-Flight Beat Capacity and Backpressure {#F05}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

Forward in-flight capacity (beats accepted on `fwd_in` whose `dst`-side handshake has not yet completed) `MUST` equal `CHAN_CAP`: when `dst` never acknowledges, exactly `CHAN_CAP` beats can be accepted, after which `fwd_in_ready` `MUST` remain `0` until at least one beat completes on `dst`. Backward in-flight capacity (beats acknowledged on `rsp` not yet delivered on `bwd_out`) `MUST` likewise equal `CHAN_CAP`: while `bwd_out_ready == 0`, exactly `CHAN_CAP` beats can be acknowledged, after which no new backward request `MUST` be acknowledged until `bwd_out` drains. Zero accepted or acknowledged beats `MUST` be lost at full capacity, and normal in-order delivery `MUST` resume once backpressure clears.

## Forward Telemetry Counters {#F06}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`stat_fwd_beats` `MUST` count forward beats whose `dst`-side handshake has completed since the last clear, and `stat_fwd_pkts` `MUST` count those completed beats having `dst_last == 1`. Except when cleared, both counters `MUST` be monotonically non-decreasing and saturate at `16'hFFFF` without wraparound. After both directions have zero in-flight beats and remain quiescent for `32` consecutive `cfg_clk` cycles, both counters `MUST` equal `min(attributed completion events in the interval, 65535)` (boundary attribution across clear edges per `F08`).

## Backward Telemetry Counter {#F07}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`stat_bwd_beats` `MUST` count backward beats acknowledged on `rsp` since the last clear; except when cleared, it `MUST` be monotonically non-decreasing and saturate at `16'hFFFF` without wraparound. After both directions have zero in-flight beats and remain quiescent for `32` consecutive `cfg_clk` cycles, `stat_bwd_beats` `MUST` equal `min(attributed backward acknowledgments in the interval, 65535)` (boundary attribution across clear edges per `F08`).

## Priority Synchronous Clear {#F08}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

When `cfg_stat_clr` is sampled as `1` on a `cfg_clk` rising edge, `stat_fwd_beats`, `stat_fwd_pkts`, and `stat_bwd_beats` `MUST` read as `0` immediately after that `cfg_clk` edge (clear takes priority over any same-edge telemetry increment). Asserting `cfg_stat_clr` `MUST NOT` disturb in-flight beat forwarding or delivery; a remote completion that occurred prior to the clear edge but had not yet reached `cfg_clk` `MUST` be counted once in either the pre-clear or post-clear interval, whereas any completion occurring after the clear edge `MUST` be counted in the new post-clear interval.

## Busy Status Indicators {#F09}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`stat_fwd_busy` `MUST` assert to `1` within a bounded number of `cfg_clk` cycles whenever forward beats remain in flight, and `stat_bwd_busy` `MUST` assert to `1` within a bounded number of `cfg_clk` cycles whenever backward beats remain in flight; after both directions have zero in-flight beats and remain quiescent for `32` consecutive `cfg_clk` cycles, both `stat_fwd_busy` and `stat_bwd_busy` `MUST` read as `0`. `stat_busy` `MUST` always equal `stat_fwd_busy || stat_bwd_busy`.
