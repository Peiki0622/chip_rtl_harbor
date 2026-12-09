#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK_DIR="${WORK_DIR:-/work}"

mkdir -p "$WORK_DIR/rtl"
cp -f "$HERE/rtl/"*.sv "$WORK_DIR/rtl/"
cp -f "$HERE/rtl/filelist.f" "$WORK_DIR/rtl/filelist.f"
