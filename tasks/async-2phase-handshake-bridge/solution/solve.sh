#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK_DIR="${WORK_DIR:-/work}"

rm -rf "${WORK_DIR}/rtl"
mkdir -p "${WORK_DIR}/rtl"
cp -r "${SCRIPT_DIR}/rtl/." "${WORK_DIR}/rtl/"
