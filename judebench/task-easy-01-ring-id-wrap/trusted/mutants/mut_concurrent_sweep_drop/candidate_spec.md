# `uarch_stid_wrap_core` Design Specification: `mut_concurrent_sweep_drop`

## Concurrent sweep/allocation loss

Implements 2-bit-wrap ring allocation, but reverses the valid-bit update priority during same-cycle `st_l1d_done` sweeping and new `ld_exec` allocation. Clearing overrides allocation and loses the newly inserted entry.

## Microarchitecture diagram

```mermaid
flowchart LR
  SWEEP["st_l1d_done Sweep"] --> V["valid_q (clear overrides concurrent alloc!)"]
  ALLOC["ld_exec Alloc"] --> V
```
