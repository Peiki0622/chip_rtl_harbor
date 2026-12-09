---
doc_id: DOC-INTENT
status: active
authority: normative
owner: arch-team
---

# 3-Clock Asynchronous 2-Phase NRZ / 4-Phase RZ Bundled-Data Bidirectional Handshake Bridge Intent

## Architectural Intent and Six Asynchronous Dimensions {#INTENT-001}
<!-- ndf: kind=architecture modality=must refinement=L0 domain=core status=active -->

`async_2phase_handshake_bridge` `MUST` implement a bidirectional bundled-data handshake protocol bridge across three mutually asynchronous clock domains: `src_clk` carries two mutually independent `VALID`/`READY` streaming channels that accept forward beats (`fwd_in_valid`/`fwd_in_ready`/`fwd_in_data`/`fwd_in_last`) and deliver backward beats (`bwd_out_valid`/`bwd_out_ready`/`bwd_out_data`); `dst_clk` carries classic asynchronous bundled-data handshake channels statically selected by `cfg_4phase_en` to emit forward beats (`dst_req`/`dst_ack`/`dst_data`/`dst_last`) and receive backward beats (`rsp_req`/`rsp_ack`/`rsp_data`); `cfg_clk` hosts protocol mode configuration, synchronous counter clearing, and telemetry outputs reporting completed forward beats, completed forward packets, completed backward beats, and forward, backward, and global busy status. Across arbitrary frequency ratios, phase relationships, and reset release orderings, forward and backward paths `MUST` operate independently, losslessly, and in order, allowing either direction to run at full throughput even while the opposite direction is stalled indefinitely.

| Dimension | Contract Summary |
|---|---|
| Delay Model | `Async-CDC + Bundled-Data`: `src_clk`, `dst_clk`, and `cfg_clk` are mutually asynchronous with no fixed phase, harmonic, or frequency ratio and allow independent drift and jitter (per `ENV-001`); `dst`-side bundled payload updates on the same `dst_clk` rising edge as its handshake initiation |
| Handshake Protocol | `src_clk` uses two independent `VALID`/`READY` channels; `dst_clk` uses a statically selectable bundled-data handshake (`0` = 2-phase NRZ transition toggle, `1` = 4-phase RZ return-to-zero level), with independent forward `dst_req`/`dst_ack` and backward `rsp_req`/`rsp_ack` (per `T04`–`T06`) |
| Persistency Contract | `src_clk` obeys standard `VALID`/`READY` persistency (per `T03`); `dst` downstream changes `dst_ack` only after observing a valid `dst_req` initiation, and `rsp` upstream holds `rsp_req` and `rsp_data` stable until `rsp_ack` acknowledges (per `ENV-003`) |
| Reset Policy | Three active-low resets assert asynchronously and release synchronously to their local clock rising edges; during active reset all controlled outputs in that domain immediately drive deterministic `0`, supporting staggered release in any order (per `T01`, `T02`, `ENV-002`) |
| Hazard & Liveness | Handshake and telemetry outputs update solely on their local clock rising edges without glitches or spurious transitions (per `T01`, `T06`); directions never block each other, guaranteeing delivery under eventual peer response and bounded latency under bounded response (per `F04`, `ENV-005`) |
| Primitives Boundary | Pure synthesizable SystemVerilog without dedicated asynchronous primitives or vendor technology macros; deliverable and synthesis gates per `SYN-001` and `SYN-002` |

## Top-Level Interface Contract {#IFACE-001}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

The top-level module name `MUST` be `async_2phase_handshake_bridge`, exposing all and only the parameters and ports listed below; port names, directions, widths, and clock-domain ownership `MUST` match the tables below and `public/interface.sv` 1:1, where `DATA_W` refers to the declared top-level parameter.

**Top-Level Parameters**

| Parameter | Default | Legal Values | Description |
|---|---|---|---|
| `DATA_W` | `32` | `16` / `32` / `64` | Bit width of forward and backward bundled data payloads |
| `CHAN_CAP` | `8` | `4` / `8` / `16` | Maximum number of simultaneous in-flight uncompleted beats per direction (power of 2, per `F05`) |

**Port Definitions (28 Ports)**

| Port | Direction | Width Expr | Default Width | Clock Domain | Description |
|---|---|---|---|---|---|
| `src_clk` | `input` | `1` | `1` | `src_clk` | Source-side bidirectional `VALID`/`READY` interface clock |
| `src_rst_n` | `input` | `1` | `1` | `src_clk` | `src_clk`-domain active-low reset (async assert, sync release on `src_clk` rising edge) |
| `dst_clk` | `input` | `1` | `1` | `dst_clk` | Destination-side bundled-data handshake clock |
| `dst_rst_n` | `input` | `1` | `1` | `dst_clk` | `dst_clk`-domain active-low reset (async assert, sync release on `dst_clk` rising edge) |
| `cfg_clk` | `input` | `1` | `1` | `cfg_clk` | Protocol mode configuration and bidirectional telemetry clock |
| `cfg_rst_n` | `input` | `1` | `1` | `cfg_clk` | `cfg_clk`-domain active-low reset (async assert, sync release on `cfg_clk` rising edge) |
| `fwd_in_valid` | `input` | `1` | `1` | `src_clk` | Forward valid input (held `0` externally while `src_rst_n` is low) |
| `fwd_in_ready` | `output` | `1` | `1` | `src_clk` | Forward ready output (immediately `0` while `src_rst_n` is low) |
| `fwd_in_data` | `input` | `[DATA_W-1:0]` | `32` | `src_clk` | Forward payload data, sampled only on a handshake edge (per `T03`) |
| `fwd_in_last` | `input` | `1` | `1` | `src_clk` | Forward end-of-packet flag (`1` marks the final beat of a packet) |
| `bwd_out_valid` | `output` | `1` | `1` | `src_clk` | Backward valid output (immediately `0` while `src_rst_n` is low) |
| `bwd_out_ready` | `input` | `1` | `1` | `src_clk` | Backward ready input (`0` applies backpressure to backward delivery) |
| `bwd_out_data` | `output` | `[DATA_W-1:0]` | `32` | `src_clk` | Backward payload data, valid and held stable while `bwd_out_valid == 1` (per `T03`) |
| `dst_req` | `output` | `1` | `1` | `dst_clk` | Forward handshake request output (immediately `0` while `dst_rst_n` is low) |
| `dst_ack` | `input` | `1` | `1` | `dst_clk` | Forward handshake acknowledge input driven by downstream per active mode (held `0` while `dst_rst_n` is low) |
| `dst_data` | `output` | `[DATA_W-1:0]` | `32` | `dst_clk` | Forward bundled data, updated on the same edge as `dst_req` initiation and held stable (per `T04`, `T05`) |
| `dst_last` | `output` | `1` | `1` | `dst_clk` | Forward bundled packet-last flag, updated and held stable together with `dst_data` |
| `rsp_req` | `input` | `1` | `1` | `dst_clk` | Backward handshake request input initiating 1 beat per active mode (held `0` while `dst_rst_n` is low) |
| `rsp_ack` | `output` | `1` | `1` | `dst_clk` | Backward handshake acknowledge output (immediately `0` while `dst_rst_n` is low) |
| `rsp_data` | `input` | `[DATA_W-1:0]` | `32` | `dst_clk` | Backward bundled data, sampled only on the backward acknowledgment edge (per `T06`) |
| `cfg_4phase_en` | `input` | `1` | `1` | `cfg_clk` | Handshake protocol mode select (quasi-static, per `F03`, `ENV-004`) |
| `cfg_stat_clr` | `input` | `1` | `1` | `cfg_clk` | Synchronous telemetry counter clear input (held `0` while `cfg_rst_n` is low) |
| `stat_busy` | `output` | `1` | `1` | `cfg_clk` | Global busy indicator (immediately `0` while `cfg_rst_n` is low) |
| `stat_fwd_busy` | `output` | `1` | `1` | `cfg_clk` | Forward busy indicator (immediately `0` while `cfg_rst_n` is low) |
| `stat_bwd_busy` | `output` | `1` | `1` | `cfg_clk` | Backward busy indicator (immediately `0` while `cfg_rst_n` is low) |
| `stat_fwd_beats` | `output` | `[16-1:0]` | `16` | `cfg_clk` | Forward completed-beat 16-bit saturating counter (immediately `0` while `cfg_rst_n` is low) |
| `stat_fwd_pkts` | `output` | `[16-1:0]` | `16` | `cfg_clk` | Forward completed-packet 16-bit saturating counter (immediately `0` while `cfg_rst_n` is low) |
| `stat_bwd_beats` | `output` | `[16-1:0]` | `16` | `cfg_clk` | Backward completed-beat 16-bit saturating counter (immediately `0` while `cfg_rst_n` is low) |

**Protocol Encoding Definitions**

| Item | Encoding Definition |
|---|---|
| Forward Handshake | `fwd_in_valid && fwd_in_ready` on a `src_clk` rising edge accepts 1 forward beat (per `T03`) |
| Backward Handshake | `bwd_out_valid && bwd_out_ready` on a `src_clk` rising edge delivers 1 backward beat (per `T03`) |
| 2-Phase NRZ (`cfg_4phase_en == 0`) | Forward: each `dst_req` toggle initiates 1 beat and sampling `dst_ack == dst_req` on `dst_clk` rising edge completes it; Backward: acknowledging 1 beat per `T06` toggles `rsp_ack` to equal `rsp_req` (per `T04`, `T06`) |
| 4-Phase RZ (`cfg_4phase_en == 1`) | Forward: `req` rise -> `ack` rise -> `req` fall -> `ack` fall completes 1 beat; Backward: acknowledging 1 beat per `T06` sets `rsp_ack = 1`, then clears `rsp_ack = 0` after sampling `rsp_req == 0` (per `T05`, `T06`) |
| Packet Last Flag | `fwd_in_last == 1` and `dst_last == 1` mark the final beat of a packet; packet length may be any positive integer number of beats |
| In-Flight Beat | Forward: accepted on `fwd_in` but handshake not yet completed on `dst`; Backward: acknowledged on `rsp` but not yet delivered on `bwd_out` (per `F05`, `F09`) |
| Telemetry Counters | `stat_fwd_beats`, `stat_fwd_pkts`, and `stat_bwd_beats` are 16-bit unsigned saturating counters capping at `16'hFFFF` without wraparound, with priority synchronous clear via `cfg_stat_clr` (per `F06`–`F08`) |
