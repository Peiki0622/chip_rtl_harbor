# Sealed Harbor 1.4 verifier driver for `async-2phase-handshake-bridge`.
# Every stage writes `$(LOGS_DIR)/stage_reports/<stage>.json`; `score` always runs last and
# owns `reward.txt` / `reward.json`. Candidate failures exit 0 (recorded as fail/skip); only
# evaluator infrastructure crashes exit non-zero, and `test.sh` still writes a fallback reward.

HERE := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
TRUSTED := $(HERE)/trusted

WORK_DIR ?= /work
LOGS_DIR ?= /logs/verifier
PCS_JOBS ?= 3
PYTHON ?= python3

export WORK_DIR
export LOGS_DIR
export VERIFIER_LOGS_DIR := $(LOGS_DIR)
export PYTHONPATH := $(TRUSTED)
export PYTHONDONTWRITEBYTECODE := 1
export PCS_JOBS

STAGES := env check cdc formal sim_xz sim_verilator ppa score
SCRIPT_env := env/run_env.py
SCRIPT_check := check/run_check.py
SCRIPT_cdc := cdc/run_cdc.py
SCRIPT_formal := formal/run_formal.py
SCRIPT_sim_xz := sim_xz/run_sim_xz.py
SCRIPT_sim_verilator := sim_verilator/run_sim_verilator.py
SCRIPT_ppa := ppa/run_ppa.py
SCRIPT_score := score/aggregate_score.py

.NOTPARALLEL:
.PHONY: all $(STAGES) clean-stage-reports

all: $(STAGES)

$(STAGES):
	@mkdir -p "$(LOGS_DIR)/stage_reports"
	@if [ -f "$(TRUSTED)/$(SCRIPT_$@)" ]; then \
	  echo "[stage $@] $(PYTHON) $(SCRIPT_$@)"; \
	  rc=0; "$(PYTHON)" "$(TRUSTED)/$(SCRIPT_$@)" --work-dir "$(WORK_DIR)" --logs-dir "$(LOGS_DIR)" \
	    >"$(LOGS_DIR)/$@.log" 2>&1 || rc=$$?; \
	  echo "[stage $@] exit $$rc"; \
	  if [ "$$rc" -ne 0 ]; then echo "[stage $@] evaluator error (see $@.log); continuing to score" >&2; fi; \
	else \
	  echo "[stage $@] sealed script absent; recording skip" | tee "$(LOGS_DIR)/$@.log"; \
	  "$(PYTHON)" -c "import sys; sys.path.insert(0, '$(TRUSTED)'); \
from pathlib import Path; from common.report_io import write_stage_report; \
write_stage_report(Path('$(LOGS_DIR)'), stage='$@', status='skip', reason='stage implementation not present')" ; \
	fi

clean-stage-reports:
	rm -rf "$(LOGS_DIR)/stage_reports" "$(LOGS_DIR)/check_work"
