# 3-Clock Asynchronous 2-Phase NRZ / 4-Phase RZ Bundled-Data Bidirectional Handshake Bridge: `async_2phase_handshake_bridge`

Read the complete public specification under `/work/spec/` and the interface declarations under `/work/public/` before implementing the design:

- **Design intent and complete parameter/port tables (NDF L0/L1)**: `/work/spec/intent.md`
- **Clock, reset, and timing requirements (`T01–T07`)**: `/work/spec/timing.md`
- **Functional requirements (`F01–F09`)**: `/work/spec/functions.md`
- **Submission boundary, synthesizability/physical constraints, and environment assumptions (`SYN` / `ENV`)**: `/work/spec/constraints.md`
- **Top-level module interface declaration**: `/work/public/interface.sv` (machine-readable summary in `/work/public/interface.json`)

## Deliverable and Scoring

1. **Deliverable location**: Implement purely synthesizable Verilog / SystemVerilog under `/work/rtl/`, preserving the exact top-level module name `async_2phase_handshake_bridge`, parameter defaults, and all port definitions, and list every design source file in compilation order (one path relative to `/work/rtl/` per line) in `/work/rtl/filelist.f` (remove any temporary build or simulation artifacts from `/work/rtl/` before finishing).
2. **Score breakdown (100 points total, normalized to `[0.0, 1.0]`)**: **Total Score = Coupled Functional & CDC-Safety Score (60 pts) + PPA Score (40 pts)**.
   - **Hard gates**: Deliverable boundary (`SYN-001`), top-level interface and multi-parameter consistency (`IFACE-001`), and synthesizable syntax rules (`SYN-002`) are whole-task hard gates; failing any hard gate yields a total score of `0`.
   - **Coupled Functional & CDC-Safety Score (60 pts)**: Scored per public timing clause (`T01–T07`) and functional clause (`F01–F09`) and coupled with structural CDC/RDC and formal safety verification; a clause earns its base weight if and only if all hidden verification points under that clause pass.
   - **PPA Score (40 pts)**: Unlocked only when all functional clauses pass (`60 / 60`) with zero CDC/formal safety violations, and the SKY130HD synthesized netlist (default parameters) closes `20.0 ns` static timing across all `3` clock domains within the `250,000` equivalent-gate (`GE`) area limit (otherwise PPA scores `0`):
     - **Standard-cell area** (`15` pts, lower is better)
     - **Physical completion time = worst synthesized effective clock period × benchmark workload completion cycles** (`15` pts, lower is better)
     - **Fixed-activity estimated power** (`10` pts, lower is better)
