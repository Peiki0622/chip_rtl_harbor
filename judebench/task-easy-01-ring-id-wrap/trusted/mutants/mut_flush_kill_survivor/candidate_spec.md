# `uarch_stid_wrap_core` Design Specification: `mut_flush_kill_survivor`

## Incorrect rollback across wrap

Implements 2-bit-wrap age tracking, but uses a linear surviving-interval comparison for branch rollback. It fails to handle the `11 -> 00` wrap boundary and incorrectly removes older surviving RAW entries.

## Microarchitecture diagram

```mermaid
flowchart LR
  RING["2-bit Wrap Ring"] --> RAW["RAW Table"]
  FLUSH["Linear Range br_flush Check (Bug on 11->00)"] --> RAW
```
