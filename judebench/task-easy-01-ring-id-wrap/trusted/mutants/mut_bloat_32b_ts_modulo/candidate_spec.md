# `uarch_stid_wrap_core` Design Specification: `mut_bloat_32b_ts_modulo`

## Wide timestamp and modulo implementation

Uses a 32-bit global monotonic timestamp and wide timestamp storage in physical SB and RAW slots (more than 1,200 flops at `s20`), plus a 32-bit `% SB_SIZE` modulo operator for ring indices. It still masks `raw_tag_flat_i & valid_q` for four-state safety and avoids combinational feedback from `st_fire_grant_i`.

## Microarchitecture diagram

```mermaid
flowchart LR
  TS["32-bit Global Timestamp"] --> MOD["32-bit % SB_SIZE Modulo Divider"]
  TS --> SBARR["SB_SIZE x 32-bit Timestamp Table"]
  TS --> RAWARR["RAW_ENTRIES x 64-bit Timestamp Table"]
  SBARR --> CMP["32-bit Unsigned Subtractor Age Check"]
  RAWARR --> CMP
```
