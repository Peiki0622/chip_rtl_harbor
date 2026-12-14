# `uarch_stid_wrap_core` Design Specification: `mut_naive_unsigned_cmp`

## Unsigned physical-index comparison

Omits wrap bits and compares physical slot indices directly with unsigned `<` to determine age. The first ring wrap invalidates that ordering.

## Microarchitecture diagram

```mermaid
flowchart LR
  RING["0-Wrap Index Ring"] --> RAW["RAW Table (IDX_W only)"]
  RAW --> CMP["Naive Unsigned agu_idx < nxt_idx"]
```
