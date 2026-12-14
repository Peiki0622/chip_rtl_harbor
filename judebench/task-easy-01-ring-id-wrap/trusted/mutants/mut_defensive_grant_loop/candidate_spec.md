# `uarch_stid_wrap_core` Design Specification: `mut_defensive_grant_loop`

## Cross-boundary combinational loop

Gates `st_alloc_can_accept_o` with the combinational feedback signal `st_fire_grant_i`, creating a combinational loop through the parent module.

## Microarchitecture diagram

```mermaid
flowchart LR
  ACC["st_alloc_can_accept_o"] --> PGRANT["Parent st_fire_grant_o"]
  PGRANT --> ACC
```
