#!/usr/bin/env bash
# Sealed verifier entry point for `qdi-dualrail-wormhole-switch-4x4`.
# Guarantees a reward artifact even when a stage crashes or times out.
set -u -o pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERIFIER_LOGS_DIR="${VERIFIER_LOGS_DIR:-/logs/verifier}"
WORK_DIR="${WORK_DIR:-/work}"
mkdir -p "$VERIFIER_LOGS_DIR"

env -u MAKEFLAGS -u MFLAGS -u GNUMAKEFLAGS make -j1 -C "$HERE" all WORK_DIR="$WORK_DIR" LOGS_DIR="$VERIFIER_LOGS_DIR"
rc=$?
if [ "$rc" -ne 0 ]; then
  echo "[test.sh] make returned $rc; verifier stages may have degraded" >&2
fi

if [ ! -s "$VERIFIER_LOGS_DIR/reward.txt" ]; then
  echo "[test.sh] no reward produced by stages; writing 0.0 fallback" >&2
  printf '0.0\n' > "$VERIFIER_LOGS_DIR/reward.txt"
  printf '{"reward": 0.0}\n' > "$VERIFIER_LOGS_DIR/reward.json"
  if [ ! -s "$VERIFIER_LOGS_DIR/grade_report.json" ]; then
    printf '{"reward": 0.0, "reason": "verifier produced no stage score"}\n' > "$VERIFIER_LOGS_DIR/grade_report.json"
  fi
fi

cat "$VERIFIER_LOGS_DIR/reward.txt"
exit 0
