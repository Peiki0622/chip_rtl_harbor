---
doc_id: DOC-TIMING
status: active
authority: normative
owner: rtl-team
---

# Timing Contract (L1)

## Three-Domain Immediate Reset Quiescence {#T01}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

Whenever any domain's active-low reset is low (including after power-up prior to the first rising edge of that domain's local clock), all controlled outputs in that domain `MUST` immediately hold deterministic `0` without `X`/`Z`: while `src_rst_n == 0`, `fwd_in_ready == 0` and `bwd_out_valid == 0`; while `dst_rst_n == 0`, `dst_req == 0` and `rsp_ack == 0`; while `cfg_rst_n == 0`, `stat_busy`, `stat_fwd_busy`, and `stat_bwd_busy` equal `0` and `stat_fwd_beats`, `stat_fwd_pkts`, and `stat_bwd_beats` equal `16'h0000`. All three domain resets `MUST` assert asynchronously and release synchronously to their respective local clock rising edges. After reset release, every controlled output in a domain `MUST` update solely on its local clock rising edge and remain stable and glitch-free between consecutive local clock rising edges.

## Staggered Reset Release without Spurious Events {#T02}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

The three domain resets `MUST` support staggered release in any order and with arbitrary inter-domain time intervals. Reset release `MUST NOT` induce any spurious `dst_req` or `rsp_ack` transition unrelated to an actual beat transfer, nor any spurious handshake beat or false telemetry counter increment. Once all three resets have released, all outputs `MUST` remain deterministic until the first valid transfer is initiated.

## `src_clk` Sampling and Output Persistency {#T03}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`fwd_in_valid`, `fwd_in_data`, `fwd_in_last`, and `bwd_out_ready` `MUST` be sampled solely on `src_clk` rising edges; a `src_clk` rising edge with `fwd_in_valid && fwd_in_ready` accepts 1 forward beat. `fwd_in_ready`, `bwd_out_valid`, and `bwd_out_data` `MUST` update solely on `src_clk` rising edges. Throughout every cycle in which `bwd_out_valid == 1` and `bwd_out_ready == 0`, both `bwd_out_valid` and `bwd_out_data` `MUST` remain strictly unchanged until `bwd_out_valid && bwd_out_ready` completes on a `src_clk` rising edge; `bwd_out_data` is unconstrained while `bwd_out_valid == 0`.

## 2-Phase NRZ Forward Handshake {#T04}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

When `cfg_4phase_en == 0`, the bridge `MUST` initiate 1 forward beat by toggling `dst_req` (`0 -> 1` or `1 -> 0`) and updating `dst_data` and `dst_last` on the same `dst_clk` rising edge; thereafter `dst_req`, `dst_data`, and `dst_last` `MUST` remain unchanged until a `dst_clk` rising edge samples `dst_ack == dst_req` (`dst_data` and `dst_last` remain held until the next beat's initiation edge). Sampling `dst_ack == dst_req` on a `dst_clk` rising edge completes that beat. Every beat `MUST` correspond to exactly one transition on `dst_req`, with zero extra transitions or glitches.

## 4-Phase RZ Forward Handshake {#T05}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

When `cfg_4phase_en == 1`, the bridge `MUST` drive `dst_req = 1` and update `dst_data` and `dst_last` on the same `dst_clk` rising edge, holding them unchanged until a `dst_clk` rising edge samples `dst_ack == 1`; it `MUST` then deassert `dst_req = 0` on a `dst_clk` rising edge and wait until a `dst_clk` rising edge samples `dst_ack == 0` before initiating the next beat. Completing all four phases (`req` rise, `ack` rise, `req` fall, `ack` fall) constitutes 1 completed beat. `dst_data` and `dst_last` `MUST` remain unchanged from the beat's initiation edge until the next beat's initiation edge.

## Backward Handshake {#T06}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

The bridge `MUST` sample `rsp_req` and `rsp_data` and update `rsp_ack` on `dst_clk` rising edges, keeping `rsp_ack` free of glitches and spurious transitions. Backward in-flight beats `MUST` never exceed `CHAN_CAP` (per `F05`); when a `bwd_out` handshake frees a slot, bounded propagation latency before `dst_clk` observes the freed capacity and acknowledges a pending request is permitted. When `cfg_4phase_en == 0`, a `dst_clk` rising edge sampling `rsp_req != rsp_ack` while capacity permits `MUST` capture `rsp_data` and toggle `rsp_ack` to equal `rsp_req`. When `cfg_4phase_en == 1`, a `dst_clk` rising edge sampling `rsp_req == 1 && rsp_ack == 0` while capacity permits `MUST` capture `rsp_data` and assert `rsp_ack = 1`, then deassert `rsp_ack = 0` on a `dst_clk` rising edge after sampling `rsp_req == 0`.

## `cfg_clk` Configuration Sampling and Telemetry Updates {#T07}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`cfg_4phase_en` and `cfg_stat_clr` `MUST` be sampled solely on `cfg_clk` rising edges. `stat_busy`, `stat_fwd_busy`, `stat_bwd_busy`, `stat_fwd_beats`, `stat_fwd_pkts`, and `stat_bwd_beats` `MUST` update solely on `cfg_clk` rising edges.
