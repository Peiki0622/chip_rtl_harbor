# JudeBench: Two RTL Microarchitecture Tasks

This package contains two parameterized load/store microarchitecture design tasks: non-power-of-two ring age tracking and speculative read-after-write (RAW) hazard detection. Each task includes public design inputs, a private five-layer process-reward grader, two reference implementations, and twelve calibration mutants.

## Tasks

| Task | Design focus | Evaluated configurations | Recorded reference scores |
| --- | --- | --- | --- |
| [Ring ID and wrap tracking](task-easy-01-ring-id-wrap/README.md) | Multi-lap age comparisons, drain-driven RAW reclamation, selective branch rollback, and same-cycle bypass | `SB_SIZE=12 / RAW_ENTRIES=8` and `SB_SIZE=20 / RAW_ENTRIES=16`, both at `1.00 ns` | Golden: `100.00`; alternative: `97.85` |
| [Speculative RAW CAM](task-easy-02-spec-raw-cam/README.md) | Dual-load allocation, physical byte-range overlap across cache lines, late TLB inputs, and hazard-PC reporting | `RAW_ENTRIES=12` at `1.28 ns`; `RAW_ENTRIES=24` at `1.52 ns` | Golden: `100.00`; alternative: `99.54` |

Scores and PPA figures are the supplied baseline records; translating this package does not constitute a new physical evaluation.

## Package layout and submission boundary

```text
judebench/
├── README.md
├── SHA256SUMS
├── task-easy-01-ring-id-wrap/
│   ├── README.md
│   ├── public/       # Task prompt, planning templates, RTL interface, and smoke check
│   └── trusted/      # Private grader, tests, reference solutions, and mutants
└── task-easy-02-spec-raw-cam/
    ├── README.md
    ├── public/
    └── trusted/
```

Give the evaluated agent only the task's `public/` directory. Keep `trusted/`, the task README, and this package README on the evaluator side: they disclose reference architectures and calibration results. The candidate completes `arch_plan.json`, `candidate_spec.md`, and the core RTL under `rtl/candidate/`; the parent and shared primitives are read-only.

The layout separates public inputs from private verification, reference implementations, and calibration cases. It is a standalone task package; it does not include a Harbor runner adapter.

## Evaluation

The V2 grader scores planning (L1), structure and four-state behavior (L2), basic functionality (L3), corner cases (L4), and cycle performance plus physical PPA (L5). L5 unlocks only when L2, L3, and L4 pass completely. Benign lint warnings affect the code-hygiene subscore rather than the functional gate.

Four-state checks cover uninitialized resetless data, clockless asynchronous reset, and recovery after reset release. Ready/accept outputs may be either known `0` or known `1` during reset, as specified by each task.

## Quick start

Run from this package directory. Full evaluation requires the separately provisioned `judebench-ppa:v1` toolchain image, including the ASAP7 libraries and simulation/synthesis dependencies used by the grader.

```bash
# Verify package integrity (use shasum -a 256 -c SHA256SUMS on macOS).
sha256sum -c SHA256SUMS

# Evaluate the ring-tracking reference.
python3 task-easy-01-ring-id-wrap/trusted/grade_process_reward.py \
  --name golden_uarch_dual_wrap \
  --candidate-dir task-easy-01-ring-id-wrap/trusted/reference_solutions/golden_uarch_dual_wrap \
  --output-dir /tmp/judebench_verify_easy01

# Evaluate the RAW CAM reference.
python3 task-easy-02-spec-raw-cam/trusted/grade_process_reward.py \
  --name golden_uarch_range_cam \
  --candidate-dir task-easy-02-spec-raw-cam/trusted/reference_solutions/golden_uarch_range_cam \
  --output-dir /tmp/judebench_verify_easy02
```
