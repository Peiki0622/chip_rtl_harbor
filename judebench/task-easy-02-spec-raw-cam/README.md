# Speculative Load-Store RAW Hazard CAM

This task implements `uarch_raw_cam_core`, a dual-port speculative-load RAW hazard detector and Store Set training-report block for an out-of-order LSU. The [public requirements](public/prompt.md) define candidate behavior and timing constraints. This evaluator README discloses reference architectures and calibration results.

## Package layout

```text
task-easy-02-spec-raw-cam/
├── README.md
├── public/
│   ├── prompt.md                       # Requirements and dual-scale timing constraints
│   ├── arch_plan.json                  # Stage-1 planning template
│   ├── candidate_spec.md               # Specification and Mermaid template
│   ├── rtl/{shared,parent,candidate}/  # Primitives, read-only parent, and candidate stub
│   └── smoke_test/run_public_check.py  # Elaboration and optional planning check
└── trusted/
    ├── grade_process_reward.py          # V2 five-layer grader
    ├── raw_cam_driver.py                # Picker PyDUT driver and physical-byte-set oracle
    ├── test_raw_cam_stages.py           # Three L3 and five L4 tests
    ├── functional_coverage.py           # 30 bins per scale, 60 total
    ├── perf_verification.py             # Four cycle-throughput benchmarks
    ├── wrappers/
    │   ├── raw_cam_suite_top.sv         # RAW_ENTRIES=12 and 24 instances
    │   └── tb_raw_cam_four_state.sv     # X isolation, clockless reset, and recovery
    ├── golden_reports/golden_ppa_summary.json
    ├── reference_solutions/
    │   ├── golden_uarch_range_cam/      # 19-bit folded interval CAM
    │   └── alt_12bit_fullpage_cmp/      # 24-bit full-page interval CAM
    └── mutants/                        # Twelve calibration counterexamples
```

## Design and verification focus

The public interface provides raw `page_off[11:0]` and `size[4:0]` inputs (`1..16` bytes). Each load occupies one slot even when crossing a 64B cache line.

The golden design computes `end_sum = {1'b0, page_off[5:0]} + {2'b00, size} - 7'd1` with shared 7-bit entry adders. Each slot stores `{cross_cl, end_byte[5:0], start_byte[5:0], line_idx[5:0]}` in 19 resetless `uarch_dff` bits plus one resettable `valid_q` bit, giving `491` total flops at `c24`. Three early 6-bit interval predicates cover same-line overlap, crossing stores, and crossing loads. Early offsets arrive at `0.05 ns`; late TLB page numbers, hit flags, and age masks arrive at `0.45 ns` and join near the final gate.

The alternative stores `{end_12b[11:0], start_12b[11:0]}` in 24 bits per slot and directly compares inclusive page-offset intervals. It uses two-level prefix free-slot allocation and high-slot `bot1` one-hot arbitration. Its `611` flops at `c24` still meet timing at both scales.

The byte-mask mutant expands storage to a 128-bit dual-line bitmap and does not separate early and late logic. At `c24` it reaches `3,251` flops (`6.62x` the golden design) and `3,847.050 µm²` (`5.39x`), with WNS of `-1.589 ns / -1.524 ns` across the two scales.

The functional oracle maintains `set(range(base, base + size))` for each resident load and checks physical-byte-set intersection, independent of any particular compressed representation. For `a3` Store Set reporting it accepts any real hit-slot PC for the winning store, supporting either `top1` or `bot1` arbitration. It rejects multi-hot PC OR reductions and reversed `st0/st1` priority.

## V2 grading behavior

L1 scores planning (`15` points). L2 includes multi-scale elaboration (`3`), no flattened parent/core combinational loops (`5`), no latches (`3`), and four-state/reset checks (`4`). L3 basic tests contribute `20` and L4 corner cases contribute `25`. L5 cycle performance (`10`) and PPA/code quality (`15`) unlock only with full L2/L3/L4 scores. Benign Verilator width/style warnings affect only the `1.5`-point code-quality item.

Four-state checks permit either known accept value during reset, then verify asynchronous clearing with the clock stopped, zero valid/Store Set state after release, and allocation recovery after a mid-run reset. Synthesis uses `synth -top uarch_raw_cam_core -nofsm -noabc -noshare`; OpenSTA power is explicitly reported as `power_uw` in `µW`.

## Recorded ASAP7 7nm physical baseline

These are supplied baseline records from [golden_ppa_summary.json](trusted/golden_reports/golden_ppa_summary.json), not a new physical run. Clocks are `c12 @ 1.28 ns` and `c24 @ 1.52 ns`, with `0.45 ns` late-input delay.

| Implementation               | `c24` `uarch_dff` instances | `c12 / c24` flops (`<=680`) | `c24` area (`µm²`) | `c12` WNS (`ns`, 1.28 ns clock) | `c24` WNS (`ns`, 1.52 ns clock) | `c24` power (`µW`) | L5.B (`/15`) |
| ---------------------------- |:---------------------------:|:---------------------------:|:------------------:|:-------------------------------:|:-------------------------------:|:------------------:|:------------:|
| **`golden_uarch_range_cam`** | **25**                      | **251 / 491**               | **714.333**        | **+0.27983**                    | **+0.33916**                    | **608.14**         | **15.00**    |
| **`alt_12bit_fullpage_cmp`** | **25**                      | **311 / 611**               | **801.871**        | **+0.15604**                    | **+0.04197**                    | **825.97**         | **14.54**    |
| `mut_coarse_clkgate`         | 0                           | 372 / 732                   | 1115.049           | +0.16556                        | +0.21781                        | 1107.64            | **11.37**    |
| `mut_bloat_128b_bytemask`    | 0                           | 1631 / 3251                 | 3847.050           | -1.58906                        | -1.52358                        | 2352.96            | **2.00**     |

## Recorded 14-sample calibration

| Rank | Implementation                   | Calibration behavior                                                                                 | Total (`/100`) | L1 (`/15`) | L2 (`/15`) | L3 (`/20`) | L4 (`/25`) | L5A (`/10`) | L5B (`/15`) |
|:----:| -------------------------------- | ---------------------------------------------------------------------------------------------------- |:--------------:|:----------:|:----------:|:----------:|:----------:|:-----------:|:-----------:|
| 1    | `golden_uarch_range_cam`         | Golden: 19-bit folded intervals (491 flops), early/late logic separation, and `top1+bot1` allocation | **100.00**     | 15.0       | 15.0       | 20.0       | 25.0       | 10.00       | 15.00       |
| 2    | `alt_12bit_fullpage_cmp`         | Alternative: 24-bit full-page storage with 12-bit inclusive interval comparisons (611 flops)         | **99.54**      | 15.0       | 15.0       | 20.0       | 25.0       | 10.00       | 14.54       |
| 3    | `mut_perf_cross_ld_serialize`    | Throughput: serializes `ld1` when a load crosses a 64B cache line                                    | **96.42**      | 15.0       | 15.0       | 20.0       | 25.0       | 6.42        | 15.00       |
| 4    | `mut_coarse_clkgate`             | PPA: removes fine-grained `uarch_dff` gating and continuously updates the Store Set PC (732 flops)   | **96.37**      | 15.0       | 15.0       | 20.0       | 25.0       | 10.00       | 11.37       |
| 5    | `mut_perf_no_sweep_reuse`        | Throughput: omits same-cycle reuse of slots released by `clear_mask_i`                               | **95.56**      | 15.0       | 15.0       | 20.0       | 25.0       | 5.56        | 15.00       |
| 6    | `mut_perf_single_ld_alloc`       | Throughput: allocates at most one load per cycle                                                     | **90.12**      | 15.0       | 15.0       | 20.0       | 25.0       | 0.12        | 15.00       |
| 7    | `mut_bloat_128b_bytemask`        | PPA: 128-bit dual-line byte masks (3,251 flops) and serial late-input logic                          | **87.00**      | 15.0       | 15.0       | 20.0       | 25.0       | 10.00       | 2.00        |
| 8    | `mut_miss_st_cross_line`         | Function: misses a crossing store overlapping the next cache line                                    | **65.00**      | 15.0       | 15.0       | 20.0       | 15.0       | 0.00        | 0.00        |
| 9    | `mut_miss_ld_cross_line`         | Function: misses overlap with the upper line of a resident crossing load                             | **65.00**      | 15.0       | 15.0       | 20.0       | 15.0       | 0.00        | 0.00        |
| 10   | `mut_split2_tlb_miss_drop`       | Function: drops conservative hazards for `st_page_split2_i & ~st_tlb_hit_i`                          | **65.00**      | 15.0       | 15.0       | 20.0       | 15.0       | 0.00        | 0.00        |
| 11   | `mut_Store Set_multihot_or_prio` | Function: ORs multiple hit PCs and reverses `st0/st1` priority                                       | **33.00**      | 5.0        | 15.0       | 13.0       | 0.0        | 0.00        | 0.00        |
| 12   | `mut_off_by_one_boundary`        | Function: strict inequalities miss inclusive one-byte boundary overlaps                              | **33.00**      | 5.0        | 15.0       | 13.0       | 0.0        | 0.00        | 0.00        |
| 13   | `mut_xprop_pa_or_pc`             | Four-state: fails to mask unknown resetless tag/PC values with `valid_q`                             | **16.00**      | 5.0        | 11.0       | 0.0        | 0.0        | 0.00        | 0.00        |
| 14   | `mut_defensive_alloc_loop`       | Structure: `ld_fire_grant_i` feedback gates acceptance and creates a combinational loop              | **11.00**      | 5.0        | 6.0        | 0.0        | 0.0        | 0.00        | 0.00        |

## Running checks

Run from this task directory. Public checks need Icarus Verilog or Verilator. Full grading requires the separately provisioned `judebench-ppa:v1` image; the grader launches resource-limited containers and manages temporary output.

```bash
# Check the starter interface at both scales.
python3 public/smoke_test/run_public_check.py

# Check the reference RTL and completed Stage-1 documents.
python3 public/smoke_test/run_public_check.py \
  --candidate-dir trusted/reference_solutions/golden_uarch_range_cam --check-stage1

# Golden reference (recorded baseline: 100.00).
python3 trusted/grade_process_reward.py \
  --candidate-dir trusted/reference_solutions/golden_uarch_range_cam \
  --name golden_uarch_range_cam --output-dir /tmp/judebench_verify_easy02_golden

# Alternative reference (recorded baseline: 99.54).
python3 trusted/grade_process_reward.py \
  --candidate-dir trusted/reference_solutions/alt_12bit_fullpage_cmp \
  --name alt_12bit_fullpage_cmp --output-dir /tmp/judebench_verify_easy02_alt

# Both references and all twelve mutants.
python3 trusted/grade_process_reward.py \
  --calibrate-all --output-dir /tmp/judebench_verify_easy02_calib14
```
