# Clockless 4-Phase Dual-Rail QDI 4x4 Wormhole Packet Switch: `qdi_wormhole_switch_4x4`

Read the complete public specification under `/work/spec/` and the interface declarations under `/work/public/` before implementing the design:

- **Design intent, dual-rail encoding, flit layouts, and parameter/port tables (NDF L0/L1)**: `/work/spec/intent.md`
- **QDI delay model, asynchronous reset, and 4-phase handshake timing (`T01–T06`)**: `/work/spec/timing.md`
- **Functional requirements (`F01–F08`)**: `/work/spec/functions.md`
- **Deliverable boundary, clockless synthesizability gates, and environment assumptions (`SYN` / `ENV`)**: `/work/spec/constraints.md`
- **Top-level module interface declaration**: `/work/public/interface.sv` (machine-readable summary in `/work/public/interface.json`)

## Deliverable and Scoring

1. **Deliverable location**: Implement purely clockless, Quasi-Delay-Insensitive (`QDI`) synthesizable Verilog / SystemVerilog under `/work/rtl/`, preserving the exact top-level module name `qdi_wormhole_switch_4x4`, parameters, defaults, and ports, and list all design source files in compilation order (one path relative to `/work/rtl/` per line) in `/work/rtl/filelist.f`.
2. **Score breakdown (100 points total, normalized to `[0.0, 1.0]`)**: **Total Score = Functional Score (60 pts) + PPA Score (40 pts)**.
   - **Whole-task hard gates**: Deliverable boundary (`SYN-001`), top-level interface and multi-parameter elaboration (`QDI-IFACE-001`), and clockless asynchronous structural safety (`SYN-002`) are hard gates; failing any hard gate yields a total score of `0`.
   - **Functional Score (60 pts)**: Scored per public timing clause (`T01–T06`) and functional clause (`F01–F08`); a clause earns its weight if and only if all hidden verification points mapped to that clause pass.
   - **PPA Score (40 pts)**: Unlocked only when all functional clauses pass (`60 / 60`) and the SKY130HD synthesized gate-level netlist meets the `8.0 ns` maximum inter-stage propagation delay and equivalent gate-count limits (otherwise PPA scores `0`):
     - **Total standard-cell area** (`15` pts, lower is better)
     - **Physical completion time = worst synthesized inter-stage propagation delay × benchmark concurrent wormhole completion steps** (`15` pts, lower is better)
     - **Fixed-activity estimated power** (`10` pts, lower is better)
