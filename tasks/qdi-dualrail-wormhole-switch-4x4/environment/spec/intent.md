---
doc_id: DOC-QDI-INTENT
status: active
authority: normative
owner: async-bench
---

# Design Intent, Scope, and Top-Level Interface (L0 / Interface Contract)

## Design Intent and Scope {#QDI-INTENT-001}
<!-- ndf: kind=architecture modality=must refinement=L0 domain=core status=active -->

The top-level module `qdi_wormhole_switch_4x4` `MUST` implement a purely synthesizable, clockless, Quasi-Delay-Insensitive (`QDI`) 4-phase return-to-zero (`4-Phase RZ`) `1-of-2` dual-rail `4x4` wormhole packet asynchronous crossbar switch connecting four upstream push input channels (`s_flit_*` / `s_ack`, index `i = 0..3`), four downstream push output channels (`m_flit_*` / `m_ack`, index `j = 0..3`), and one abnormal-packet audit push output channel (`err_flit_*` / `err_ack`). The design contains no clock signals and relies solely on a global active-low asynchronous reset `rst_n`, supporting variable-length `1..16`-flit wormhole packet switching, parameterized destination port enable masking and head-flit `TTL` decrement, draining and auditing of expired or disabled-destination packets, whole-packet payload `CRC-8` verification, and starvation-free equal-share arbitration. Packet priority classes, multicast replication, virtual-channel (`VC`) splitting, and per-port local hot reset are outside the scope of this module.

## Parameters, Dual-Rail Encoding, Flit Layouts, and Ports {#QDI-IFACE-001}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=QDI-INTENT-001 -->

The top-level module name, parameter names and defaults, and all 10 port names, directions, and bit widths `MUST` match `/work/public/interface.sv` 1:1; in all 4-lane packed vectors, port index `k` (`0 <= k <= 3`) maps to bit slice `[k*W +: W]` (where `W` is the single-lane logical width, or bit `k` for 4-bit control vectors).

### Parameter Table

| Parameter | Type | Default | Legal Values | Description |
| --- | --- | --- | --- | --- |
| `DATA_W` | `integer` | `8` | `8`, `16` | Logical payload bit width per flit; upstream lane width `S_FLIT_W = DATA_W + 8`, downstream lane width `M_FLIT_W = DATA_W + 9` |
| `PORT_EN_MASK` | `[3:0]` | `4'b1111` | Any 4-bit mask `4'h0 .. 4'hF` | Downstream port enable mask: `PORT_EN_MASK[j] == 1'b1` enables downstream port `j`, `1'b0` disables it |

### 1-of-2 Dual-Rail Signal Encoding

Each logical bit `b` of a dual-rail channel is encoded by its true rail `*_t[b]` and false rail `*_f[b]`:

| `{*_t[b], *_f[b]}` | Symbol | Description |
| --- | --- | --- |
| `2'b00` | `Spacer` (`NULL`) | Return-to-zero empty spacer state during idle and return-to-zero handshake phases |
| `2'b01` | Valid Logic `0` | Data-phase valid codeword representing logical `1'b0` |
| `2'b10` | Valid Logic `1` | Data-phase valid codeword representing logical `1'b1` |
| `2'b11` | `Illegal` | Forbidden codeword; `MUST NOT` appear on any output bit at any time |

### Logical Flit and Error-Audit Frame Bit Layouts

1. **Upstream Input Flit `s_flit` (single-lane logical width `S_FLIT_W = DATA_W + 8`)**:

| Logical Slice | Width | Field | Description |
| --- | --- | --- | --- |
| `[DATA_W+7]` | `1` | `sop` | Start-of-packet flag (`1'b1` indicates head flit) |
| `[DATA_W+6]` | `1` | `eop` | End-of-packet flag (`1'b1` indicates tail flit) |
| `[DATA_W+5 : DATA_W+4]` | `2` | `dst` | Target downstream port index (`2'd0 .. 2'd3`) |
| `[DATA_W+3 : DATA_W]` | `4` | `ttl` | Remaining hop time-to-live (`4'd0 .. 4'd15`) |
| `[DATA_W-1 : 0]` | `DATA_W` | `data` | Flit payload data |

2. **Downstream Output Flit `m_flit` (single-lane logical width `M_FLIT_W = DATA_W + 9`)**:

| Logical Slice | Width | Field | Description |
| --- | --- | --- | --- |
| `[DATA_W+8]` | `1` | `crc_ok` | Whole-packet payload `CRC-8` status flag (see `F05`) |
| `[DATA_W+7]` | `1` | `sop` | Start-of-packet flag |
| `[DATA_W+6]` | `1` | `eop` | End-of-packet flag |
| `[DATA_W+5 : DATA_W+4]` | `2` | `dst` | Target downstream port index (see `F02`) |
| `[DATA_W+3 : DATA_W]` | `4` | `ttl` | Decremented remaining hop time-to-live (see `F02`) |
| `[DATA_W-1 : 0]` | `DATA_W` | `data` | Flit payload data |

3. **Abnormal-Packet Audit Frame `err_flit` (logical width `ERR_W = 10`)**:

| Logical Slice | Width | Field | Description |
| --- | --- | --- | --- |
| `[9:8]` | `2` | `src_port` | Upstream input port index `i` (`2'd0 .. 2'd3`) where the dropped packet arrived |
| `[7:6]` | `2` | `orig_dst` | Original `dst[1:0]` carried by the dropped packet's head flit (`sop == 1'b1`) |
| `[5:4]` | `2` | `err_flags` | Head-flit drop cause bitmap: `bit 1` = target port disabled, `bit 0` = head-flit `ttl == 0` |
| `[3:0]` | `4` | `flit_cnt_m1` | Total flit count of the dropped packet minus one (`total_flits - 1`, `4'd0 .. 4'd15`) |

### Port Table

| Port | Direction | Width | Role | Description |
| --- | --- | --- | --- | --- |
| `rst_n` | `input` | `1` | Global Async Reset | Active-low asynchronous reset (`1'b0` asserted, `1'b1` normal operation) |
| `s_flit_t` | `input` | `[4*(DATA_W+8)-1:0]` | Upstream True Rail | Upstream channel `i = 0..3` true rail, lane `i` at `[i*(DATA_W+8) +: (DATA_W+8)]` |
| `s_flit_f` | `input` | `[4*(DATA_W+8)-1:0]` | Upstream False Rail | Upstream channel `i = 0..3` false rail, lane `i` at `[i*(DATA_W+8) +: (DATA_W+8)]` |
| `s_ack` | `output` | `[3:0]` | Upstream 4-Phase Ack | Upstream channel `i = 0..3` completion acknowledge output, lane `i` at `s_ack[i]` |
| `m_flit_t` | `output` | `[4*(DATA_W+9)-1:0]` | Downstream True Rail | Downstream channel `j = 0..3` true rail, lane `j` at `[j*(DATA_W+9) +: (DATA_W+9)]` |
| `m_flit_f` | `output` | `[4*(DATA_W+9)-1:0]` | Downstream False Rail | Downstream channel `j = 0..3` false rail, lane `j` at `[j*(DATA_W+9) +: (DATA_W+9)]` |
| `m_ack` | `input` | `[3:0]` | Downstream 4-Phase Ack | Downstream channel `j = 0..3` completion acknowledge input, lane `j` at `m_ack[j]` |
| `err_flit_t` | `output` | `[9:0]` | Audit True Rail | Abnormal-packet audit output 10-bit true rail |
| `err_flit_f` | `output` | `[9:0]` | Audit False Rail | Abnormal-packet audit output 10-bit false rail |
| `err_ack` | `input` | `1` | Audit 4-Phase Ack | Abnormal-packet audit output completion acknowledge input |
