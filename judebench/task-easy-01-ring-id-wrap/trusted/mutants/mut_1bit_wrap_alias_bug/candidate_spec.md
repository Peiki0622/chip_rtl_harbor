# `uarch_stid_wrap_core` Design Specification: `mut_1bit_wrap_alias_bug`

## One-bit wrap aliasing

Uses only `{wrap_1b, idx}` to compare ages, as in a single FIFO. It ignores the active span `SB_SIZE + 8 > SB_SIZE` caused by early front-end slot release and the parent's four-cycle post-commit RMW pipeline, so stores on different laps can alias.

## Microarchitecture diagram

```mermaid
flowchart LR
  RING["1-bit Wrap Ring"] --> RAW["RAW Table (1-bit Wrap)"]
  RAW --> CMP["1-bit XOR Age Compare (Aliases at >= 1 Lap!)"]
```
