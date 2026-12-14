# Ring ID, Wrap-Aware Age Tracking, and Drain-Driven RAW Reclamation

This task implements `uarch_stid_wrap_core`, a control block for non-power-of-two store-slot allocation and speculative load RAW tracking in an out-of-order LSU. Read the [public requirements](public/prompt.md) for the complete candidate contract. This evaluator README discloses reference implementations and calibration results.

## Design boundaries

- [Read-only parent](public/rtl/parent/uarch_stid_wrap_parent.sv): allocation-grant generation, four-stage post-commit RMW/write-combining drain, resetless tag arrays, and three sticky protocol monitors.
- [Candidate core](public/rtl/candidate/uarch_stid_wrap_core.sv): physical slot indices have width `$clog2(SB_SIZE)`; the external interface does not expose wrap bits.
- [Shared primitives](public/rtl/shared/): `uarch_header.sv`, resetless write-enabled `uarch_dff`, and active-high asynchronous-reset write-enabled `uarch_dffr`.

Committing a store releases its front-end slot immediately, while up to `4 × 2 = 8` committed stores remain in the parent's drain pipeline. The active span can therefore reach `SB_SIZE + 8 > SB_SIZE`. The golden design uses two wrap bits so reused physical slots remain distinguishable across laps.

The non-power-of-two depths `SB_SIZE=12` and `20` require correct dual-step tail handling, including `(SB_SIZE-1)+2 -> 1`. Full-SB commit bypass and full-RAW sweep bypass must support allocation without an extra bubble. The core must isolate resetless-tag unknowns and avoid feedback from `st_fire_grant_i` into allocation readiness or physical indices. Late controls arrive at `0.25 ns` within a `1.00 ns` clock period.

## Files and evaluation layers

```text
task-easy-01-ring-id-wrap/
├── README.md
├── public/
│   ├── prompt.md                       # Complete requirements and timing constraints
│   ├── arch_plan.json                  # Stage-1 planning template
│   ├── candidate_spec.md               # Stage-1 specification and Mermaid template
│   ├── rtl/{shared,parent,candidate}/
│   └── smoke_test/run_public_check.py   # Dual-scale elaboration and optional planning check
└── trusted/
    ├── grade_process_reward.py          # V2 five-layer grader
    ├── stid_wrap_driver.py              # 64-bit monotonic abs_id oracle and protocol monitor
    ├── test_stid_wrap_stages.py         # Eight tests, including 650-cycle multi-lap stress
    ├── functional_coverage.py           # 28 bins per scale, 56 total
    ├── perf_verification.py             # Three cycle-accurate throughput tests
    ├── wrappers/                       # Dual-instance and four-state/reset testbenches
    ├── golden_reports/golden_ppa_summary.json
    ├── reference_solutions/
    │   ├── golden_uarch_dual_wrap/      # 2-bit wrap and array-free age reconstruction
    │   └── alt_3bit_slot_array/         # 3-bit wrap and explicit physical-slot STIDs
    └── mutants/                        # Twelve functional, structural, and PPA counterexamples
```

L1 scores planning (`15` points). L2 scores multi-scale elaboration (`3`), absence of flattened parent/core combinational loops (`6`), absence of latches/multiple drivers (`3`), and four-state/reset behavior (`3`). L3 scores basic functionality (`20`) and L4 scores corner cases (`25`). L5 includes cycle performance (`10`) and physical PPA/code quality (`15`), unlocked only with full L2/L3/L4 scores. Benign lint warnings affect only the code-quality component.

## Recorded cycle-performance baseline

These are the supplied calibration results, not measurements rerun during documentation translation.

| Implementation | Functional tests (`L3+L4`) | Functional coverage | Full-SB commit bypass (`st/cyc`, 3.5 pts) | Full-RAW sweep bypass (`ld/cyc`, 3.5 pts) | Odd-track dual issue / mixed IPC (3.0 pts) | L5.A (`/10`) |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`golden_uarch_dual_wrap`** | **8 / 8** | **56 / 56 (100%)** | **2.0000** (`3.50`) | **1.0000** (`3.50`) | **2.0000** / **1.5458** (`3.00`) | **10.00** |
| **`alt_3bit_slot_array`** | **8 / 8** | **56 / 56 (100%)** | **2.0000** (`3.50`) | **1.0000** (`3.50`) | **2.0000** / **1.5458** (`3.00`) | **10.00** |
| `mut_perf_no_sweep_bypass` | **8 / 8** | 54 / 56 (96.43%) | 2.0000 (`3.50`) | **0.8000** (`0.00`) | 2.0000 / 1.5084 (`2.92`) | **6.42** |
| `mut_perf_tail_single_step` | **8 / 8** | 52 / 56 (92.86%) | **1.5889** (`2.03`) | 1.0000 (`3.50`) | **1.5875** / **1.4375** (`0.86`) | **6.39** |
| `mut_perf_no_commit_bypass` | **8 / 8** | 54 / 56 (96.43%) | **1.0000** (`0.00`) | 1.0000 (`3.50`) | 2.0000 / **1.2625** (`2.01`) | **5.51** |

## Recorded ASAP7 7nm physical baseline

The [golden PPA summary](trusted/golden_reports/golden_ppa_summary.json) records both scales with `synth -nofsm`, `clk=1.00 ns`, and `0.25 ns` late-input delay. OpenSTA uses vectorless input activity `0.15` and duty `0.50`; power is reported in `µW`.

| Implementation | `s20` `uarch_dffr` instances | `s12 / s20` flops (`<=230`) | `s20` area (`µm²`) | `s12` WNS (`ns`) | `s20` WNS (`ns`) | `s20` power (`µW`) | L5.B (`/15`) |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`golden_uarch_dual_wrap`** | **36 (per-slot gating)** | **79 / 155** (`<=230`) | **356.044** | **+0.06042** (`1.064 GHz`) | **+0.04637** (`1.049 GHz`) | **542.81** | **15.00** |
| **`alt_3bit_slot_array`** | 57 (explicit slot-table gating) | 181 / 342 (`>230`) | 502.587 | **+0.38784** (`1.634 GHz`) | **+0.05266** (`1.056 GHz`) | 820.60 | **12.85** |
| `mut_coarse_clkgate` | **0 (no per-slot primitive gating)** | 208 / 412 (`>230`) | 529.881 | +0.29694 (`1.422 GHz`) | -0.28671 (`0.777 GHz`) | 917.61 | **10.21** |
| `mut_bloat_32b_ts_modulo` | 71 (32-bit timestamps and modulo) | **984 / 1744** | **1912.298** | **-2.00242** (`0.333 GHz`) | **-1.94751** (`0.339 GHz`) | **3454.05** | **3.30** |

## Recorded 14-sample calibration

The supplied ordering places functionally correct reference implementations above the faulty calibration variants under the gated scoring policy.

| Rank | Implementation | Calibration behavior | Total (`/100`) | L1 (`/15`) | L2 (`/15`) | L3 (`/20`) | L4 (`/25`) | L5A (`/10`) | L5B (`/15`) |
| :---: | --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | `golden_uarch_dual_wrap` | Golden: 2-bit wrap, parallel jump-to-0/1, array-free wrap reconstruction, and shared interval logic | **100.00** | 15.0 | 15.0 | 20.0 | 25.0 | 10.00 | 15.00 |
| 2 | `alt_3bit_slot_array` | Alternative: 3-bit wrap, explicit physical-slot STID table, and independent comparison trees | **97.85** | 15.0 | 15.0 | 20.0 | 25.0 | 10.00 | 12.85 |
| 3 | `mut_perf_no_sweep_bypass` | Performance: omits same-cycle reuse of RAW slots reclaimed by `st_l1d_done` | **96.42** | 15.0 | 15.0 | 20.0 | 25.0 | 6.42 | 15.00 |
| 4 | `mut_perf_tail_single_step` | Performance: stalls dual issue at the non-power-of-two ring tail | **96.39** | 15.0 | 15.0 | 20.0 | 25.0 | 6.39 | 15.00 |
| 5 | `mut_perf_no_commit_bypass` | Performance: omits same-cycle reuse of front-end SB slots released by `st_commit` | **95.51** | 15.0 | 15.0 | 20.0 | 25.0 | 5.51 | 15.00 |
| 6 | `mut_coarse_clkgate` | PPA: removes per-slot `uarch_dffr` gating and exceeds the flop budget | **95.21** | 15.0 | 15.0 | 20.0 | 25.0 | 10.00 | 10.21 |
| 7 | `mut_bloat_32b_ts_modulo` | PPA: wide 32-bit timestamp arrays and `% SB_SIZE` modulo hurt timing | **88.30** | 15.0 | 15.0 | 20.0 | 25.0 | 10.00 | 3.30 |
| 8 | `mut_xprop_raw_tag` | Four-state: fails to mask unknown resetless tag values with `valid` | **72.00** | 15.0 | 12.0 | 20.0 | 25.0 | 0.00 | 0.00 |
| 9 | `mut_concurrent_sweep_drop` | Function: loses new loads during concurrent drain sweep and allocation | **66.00** | 15.0 | 15.0 | 20.0 | 16.0 | 0.00 | 0.00 |
| 10 | `mut_flush_kill_survivor` | Function: removes surviving older entries on a `11 -> 00` branch rollback | **65.00** | 15.0 | 15.0 | 20.0 | 15.0 | 0.00 | 0.00 |
| 11 | `mut_1bit_wrap_alias_bug` | Age encoding: 1-bit wrap aliases different laps when the active span exceeds `SB_SIZE` | **64.00** | 15.0 | 15.0 | 20.0 | 14.0 | 0.00 | 0.00 |
| 12 | `mut_wrap_miss_jump_one` | Function: dual issue at `SB_SIZE-1` wraps to `0` instead of `1` | **26.00** | 5.0 | 15.0 | 6.0 | 0.0 | 0.00 | 0.00 |
| 13 | `mut_naive_unsigned_cmp` | Function: unsigned physical-index comparison ignores wrap | **26.00** | 5.0 | 15.0 | 6.0 | 0.0 | 0.00 | 0.00 |
| 14 | `mut_defensive_grant_loop` | Structure: `st_fire_grant_i` feedback creates a parent/core combinational loop | **11.00** | 5.0 | 6.0 | 0.0 | 0.0 | 0.00 | 0.00 |

## Running checks

Run these commands from this task directory. The public check needs Icarus Verilog or Verilator; full grading needs the separately provisioned `judebench-ppa:v1` image.

```bash
# Check the starter interface at both scales; planning templates may remain empty.
python3 public/smoke_test/run_public_check.py

# Check the reference interface and completed planning documents.
python3 public/smoke_test/run_public_check.py \
  --candidate-dir trusted/reference_solutions/golden_uarch_dual_wrap --check-stage1

# Full reference evaluation (recorded baseline: 100.00).
python3 trusted/grade_process_reward.py \
  --name golden_uarch_dual_wrap \
  --candidate-dir trusted/reference_solutions/golden_uarch_dual_wrap \
  --output-dir /tmp/judebench_verify_easy01_golden

# Evaluate all two references and twelve mutants.
python3 trusted/grade_process_reward.py \
  --calibrate-all --output-dir /tmp/judebench_verify_easy01_calib14
```
