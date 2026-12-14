"""Picker PyDUT Driver, Physical Byte-Set Intersection Referee & Protocol Invariant Monitor
(`raw_cam_driver.py`) for `task-easy-02-spec-raw-cam`.

Core Verification Design:
  1. 10-Line Physical Byte-Set Intersection Ground Truth (`slot_bytes[s]`):
     - Every resident slot `s` tracks exact physical byte addresses
       `slot_bytes[s] = set(range((pa_page << 12) + off, (pa_page << 12) + off + size))`
       and `slot_pc[s]`.
     - For each older Store probe `stK` (`K in {0, 1}`):
       * If `stK_page_split2_i == 1 and stK_tlb_hit_i == 0`:
         `expected_hit[s] = surviving[s] and older[s] and bool({b & 0xFFF for b in slot_bytes[s]} & set(range(off, off + size)))`
       * Else if `stK_tlb_hit_i == 1`:
         `st_bytes = set(range((pa_page << 12) + off, (pa_page << 12) + off + size))`
         `expected_hit[s] = surviving[s] and older[s] and bool(slot_bytes[s] & st_bytes)`
       * Else (`split2 == 0 and tlb_hit == 0`):
         `expected_hit[s] = False`.
  2. Equivalence-Class-Friendly `a3` `LPT PC` Verification:
     - When previous cycle had `st0_haz | st1_haz == 1`, current cycle MUST assert `lpt_train_vld_a3_o == 1`.
     - If previous `st0_haz == 1`, `lpt_train_pc_a3_o` MUST belong to `{prev_slot_pc[s] for s in st0_hit_slots}`
       (rejecting bitwise-OR multi-hot corruption or `st1` priority inversion while permitting any valid `$onehot`
       slot tie-breaker such as `top1` or `bot1`).
     - Else if previous `st1_haz == 1`, `lpt_train_pc_a3_o` MUST belong to `{prev_slot_pc[s] for s in st1_hit_slots}`.
     - Else `lpt_train_vld_a3_o == 0` and `lpt_train_pc_a3_o == 0`.
  3. Zero-Inversion Allocation Invariants:
     - Enforces all 3 Parent sticky alarms == 0, `$onehot` slot allocation, no surviving-slot collision,
       strict `ld0 > ld1` priority, `ext_ld_stall_i` independence on `accept_o`, and single-port forward progress
       while remaining compatible with conservative throughput mutants (`mut_perf_no_sweep_reuse`,
       `mut_perf_single_ld_alloc`, `mut_perf_cross_ld_serialize`) so they unlock `L5.A` for throughput grading.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from RAWCAMSuite import DUTRAWCAMSuite

if TYPE_CHECKING:
    from functional_coverage import RawCamCoverageCollector

ENTRY_COUNTS = (12, 24)
PA_W = 12
PC_W = 10
PAGE_BYTES = 4096
CACHELINE_BYTES = 64

INSTANCE_INPUTS = (
    "clear_mask_i",
    "ext_ld_stall_i",
    "ld0_req_vld_i",
    "ld0_pa_page_i",
    "ld0_page_off_i",
    "ld0_size_i",
    "ld0_pc_idx_i",
    "ld1_req_vld_i",
    "ld1_pa_page_i",
    "ld1_page_off_i",
    "ld1_size_i",
    "ld1_pc_idx_i",
    "st0_vld_i",
    "st0_pa_page_i",
    "st0_page_off_i",
    "st0_size_i",
    "st0_page_split2_i",
    "st0_tlb_hit_i",
    "st0_older_mask_i",
    "st1_vld_i",
    "st1_pa_page_i",
    "st1_page_off_i",
    "st1_size_i",
    "st1_page_split2_i",
    "st1_tlb_hit_i",
    "st1_older_mask_i",
)

INSTANCE_OUTPUTS = (
    "ld_fire_grant_o",
    "ld0_accept_o",
    "ld0_slot_oh_o",
    "ld1_accept_o",
    "ld1_slot_oh_o",
    "raw_valid_mon_o",
    "st0_raw_hazard_o",
    "st0_hazard_mask_o",
    "st1_raw_hazard_o",
    "st1_hazard_mask_o",
    "lpt_train_vld_a3_o",
    "lpt_train_pc_a3_o",
    "err_multihot_or_ghost_o",
    "err_slot_collision_o",
    "err_prio_violation_o",
)


def is_cross_64b_line(page_off: int, size: int) -> bool:
    """Return True iff `[page_off, page_off + size - 1]` spans two 64B cachelines."""
    return ((page_off & 0x3F) + size) > CACHELINE_BYTES


def is_onehot(val: int, width: int) -> bool:
    return val > 0 and (val & (val - 1)) == 0 and (val < (1 << width))


def onehot_to_idx(val: int) -> int:
    assert val > 0 and (val & (val - 1)) == 0
    return val.bit_length() - 1


@dataclass(frozen=True)
class RawCamStimulus:
    reset_i: int = 0
    clear_mask_i: int = 0
    ext_ld_stall_i: int = 0

    ld0_req_vld_i: int = 0
    ld0_pa_page_i: int = 0
    ld0_page_off_i: int = 0
    ld0_size_i: int = 1
    ld0_pc_idx_i: int = 0

    ld1_req_vld_i: int = 0
    ld1_pa_page_i: int = 0
    ld1_page_off_i: int = 0
    ld1_size_i: int = 1
    ld1_pc_idx_i: int = 0

    st0_vld_i: int = 0
    st0_pa_page_i: int = 0
    st0_page_off_i: int = 0
    st0_size_i: int = 1
    st0_page_split2_i: int = 0
    st0_tlb_hit_i: int = 0
    st0_older_mask_i: int = 0

    st1_vld_i: int = 0
    st1_pa_page_i: int = 0
    st1_page_off_i: int = 0
    st1_size_i: int = 1
    st1_page_split2_i: int = 0
    st1_tlb_hit_i: int = 0
    st1_older_mask_i: int = 0


class RawCamMonitor:
    """Exact physical byte-set (`set`) intersection referee & equivalence-class `a3` LPT PC monitor."""

    def __init__(self, raw_entries: int, enforce_realism: bool = True) -> None:
        assert raw_entries in ENTRY_COUNTS, f"Unsupported RAW_ENTRIES={raw_entries}"
        self.raw_entries = raw_entries
        self.all_slots_mask = (1 << raw_entries) - 1
        self.enforce_realism = enforce_realism
        self.reset()

    def reset(self) -> None:
        self.cycle = 0
        self.valid_mask = 0
        self.slot_bytes: list[set[int]] = [set() for _ in range(self.raw_entries)]
        self.slot_pc: list[int] = [0 for _ in range(self.raw_entries)]
        self.slot_meta: list[dict | None] = [None for _ in range(self.raw_entries)]

        self.exp_lpt_vld = 0
        self.exp_lpt_pc_set: set[int] = {0}

        self.total_committed_loads = 0
        self.total_st0_hazards = 0
        self.total_st1_hazards = 0
        self.total_lpt_trains = 0

    def _validate_stimulus(self, stim: RawCamStimulus) -> None:
        cyc = self.cycle
        if not (0 <= stim.clear_mask_i <= self.all_slots_mask):
            raise AssertionError(f"cyc={cyc}: clear_mask_i=0x{stim.clear_mask_i:x} out of range")
        if stim.ext_ld_stall_i not in (0, 1):
            raise AssertionError(f"cyc={cyc}: invalid ext_ld_stall_i={stim.ext_ld_stall_i}")

        for k in (0, 1):
            vld = getattr(stim, f"ld{k}_req_vld_i")
            if vld not in (0, 1):
                raise AssertionError(f"cyc={cyc}: invalid ld{k}_req_vld_i={vld}")
            if vld == 1:
                pa = getattr(stim, f"ld{k}_pa_page_i")
                off = getattr(stim, f"ld{k}_page_off_i")
                sz = getattr(stim, f"ld{k}_size_i")
                pc = getattr(stim, f"ld{k}_pc_idx_i")
                if not (0 <= pa < (1 << PA_W)):
                    raise AssertionError(f"cyc={cyc}: ld{k}_pa_page_i=0x{pa:x} out of 12-bit range")
                if not (0 <= off < PAGE_BYTES):
                    raise AssertionError(f"cyc={cyc}: ld{k}_page_off_i={off} outside [0, 4095]")
                if not (1 <= sz <= 16):
                    raise AssertionError(f"cyc={cyc}: ld{k}_size_i={sz} outside [1, 16]")
                if off + sz > PAGE_BYTES:
                    raise AssertionError(f"cyc={cyc}: ld{k} crosses 4KB page (off={off}, size={sz})")
                if not (0 <= pc < (1 << PC_W)):
                    raise AssertionError(f"cyc={cyc}: ld{k}_pc_idx_i=0x{pc:x} out of 10-bit range")

        for k in (0, 1):
            vld = getattr(stim, f"st{k}_vld_i")
            omask = getattr(stim, f"st{k}_older_mask_i")
            if vld not in (0, 1):
                raise AssertionError(f"cyc={cyc}: invalid st{k}_vld_i={vld}")
            if not (0 <= omask <= self.all_slots_mask):
                raise AssertionError(f"cyc={cyc}: st{k}_older_mask_i=0x{omask:x} out of range")
            if vld == 1:
                pa = getattr(stim, f"st{k}_pa_page_i")
                off = getattr(stim, f"st{k}_page_off_i")
                sz = getattr(stim, f"st{k}_size_i")
                sp2 = getattr(stim, f"st{k}_page_split2_i")
                thit = getattr(stim, f"st{k}_tlb_hit_i")
                if not (0 <= pa < (1 << PA_W)):
                    raise AssertionError(f"cyc={cyc}: st{k}_pa_page_i=0x{pa:x} out of 12-bit range")
                if not (0 <= off < PAGE_BYTES):
                    raise AssertionError(f"cyc={cyc}: st{k}_page_off_i={off} outside [0, 4095]")
                if not (1 <= sz <= 16):
                    raise AssertionError(f"cyc={cyc}: st{k}_size_i={sz} outside [1, 16]")
                if off + sz > PAGE_BYTES:
                    raise AssertionError(f"cyc={cyc}: st{k} exceeds 4KB page (off={off}, size={sz})")
                if sp2 not in (0, 1) or thit not in (0, 1):
                    raise AssertionError(f"cyc={cyc}: invalid split2/tlb_hit on st{k}")
                if sp2 == 1 and off != 0:
                    raise AssertionError(f"cyc={cyc}: st{k}_page_split2_i=1 requires st{k}_page_off_i==0, got {off}")

    def _probe_store_bytes(
        self,
        surviving_mask: int,
        vld: int,
        pa_page: int,
        off: int,
        size: int,
        split2: int,
        tlb_hit: int,
        older_mask: int,
    ) -> tuple[list[int], int, int]:
        if vld == 0:
            return [], 0, 0
        hit_slots: list[int] = []
        for s in range(self.raw_entries):
            surviving_s = bool((surviving_mask >> s) & 1)
            older_s = bool((older_mask >> s) & 1)
            if not (surviving_s and older_s):
                continue
            if split2 == 1 and tlb_hit == 0:
                exp_hit = bool({b & 0xFFF for b in self.slot_bytes[s]} & set(range(off, off + size)))
            elif tlb_hit == 1:
                st_base = (pa_page << 12) + off
                st_bytes = set(range(st_base, st_base + size))
                exp_hit = bool(self.slot_bytes[s] & st_bytes)
            else:
                exp_hit = False
            if exp_hit:
                hit_slots.append(s)
        hmask = sum((1 << s) for s in hit_slots)
        return hit_slots, hmask, (1 if hmask != 0 else 0)

    def check_and_step(self, stim: RawCamStimulus, obs: dict[str, int]) -> tuple[list[str], dict]:
        if stim.reset_i:
            self.reset()
            return [], {"reset": True}

        if self.enforce_realism:
            self._validate_stimulus(stim)

        cyc = self.cycle
        n = self.raw_entries
        errs: list[str] = []

        # ---------------------------------------------------------------------
        # 1. Parent Sticky Protocol Alarms & Resident `valid_q` Monitor
        # ---------------------------------------------------------------------
        for err_pin in (
            "err_multihot_or_ghost_o",
            "err_slot_collision_o",
            "err_prio_violation_o",
        ):
            if obs[err_pin] != 0:
                errs.append(f"cyc={cyc}: sticky hardware protocol alarm {err_pin}=1!")

        if obs["raw_valid_mon_o"] != self.valid_mask:
            errs.append(
                f"cyc={cyc}: raw_valid_mon_o mismatch: got=0x{obs['raw_valid_mon_o']:06x}, "
                f"expected=0x{self.valid_mask:06x}"
            )

        # ---------------------------------------------------------------------
        # 2. Verify Current-Cycle Registered `a3` LPT Training Output
        # ---------------------------------------------------------------------
        got_lpt_vld = obs["lpt_train_vld_a3_o"]
        got_lpt_pc = obs["lpt_train_pc_a3_o"]
        if got_lpt_vld != self.exp_lpt_vld:
            errs.append(
                f"cyc={cyc}: lpt_train_vld_a3_o mismatch: got={got_lpt_vld}, expected={self.exp_lpt_vld}"
            )
        elif self.exp_lpt_vld == 1:
            if got_lpt_pc not in self.exp_lpt_pc_set:
                valid_pcs_hex = [f"0x{p:03x}" for p in sorted(self.exp_lpt_pc_set)]
                errs.append(
                    f"cyc={cyc}: lpt_train_pc_a3_o=0x{got_lpt_pc:03x} not in offending-slot PC set {valid_pcs_hex}!"
                )
        else:
            if got_lpt_pc != 0:
                errs.append(
                    f"cyc={cyc}: lpt_train_pc_a3_o must be 0 when lpt_train_vld_a3_o==0, got=0x{got_lpt_pc:03x}"
                )

        # ---------------------------------------------------------------------
        # 3. Verify `a2` Dual-Store Reverse-CAM Hazard Masks via Physical `set`
        # ---------------------------------------------------------------------
        pre_valid_mask = self.valid_mask
        surviving_mask = pre_valid_mask & (~stim.clear_mask_i) & self.all_slots_mask

        st0_hits, exp_st0_mask, exp_st0_haz = self._probe_store_bytes(
            surviving_mask,
            stim.st0_vld_i,
            stim.st0_pa_page_i,
            stim.st0_page_off_i,
            stim.st0_size_i,
            stim.st0_page_split2_i,
            stim.st0_tlb_hit_i,
            stim.st0_older_mask_i,
        )
        st1_hits, exp_st1_mask, exp_st1_haz = self._probe_store_bytes(
            surviving_mask,
            stim.st1_vld_i,
            stim.st1_pa_page_i,
            stim.st1_page_off_i,
            stim.st1_size_i,
            stim.st1_page_split2_i,
            stim.st1_tlb_hit_i,
            stim.st1_older_mask_i,
        )

        if obs["st0_hazard_mask_o"] != exp_st0_mask or obs["st0_raw_hazard_o"] != exp_st0_haz:
            errs.append(
                f"cyc={cyc}: st0 hazard mismatch: got=(haz={obs['st0_raw_hazard_o']}, mask=0x{obs['st0_hazard_mask_o']:06x}), "
                f"expected=(haz={exp_st0_haz}, mask=0x{exp_st0_mask:06x})"
            )
        if obs["st1_hazard_mask_o"] != exp_st1_mask or obs["st1_raw_hazard_o"] != exp_st1_haz:
            errs.append(
                f"cyc={cyc}: st1 hazard mismatch: got=(haz={obs['st1_raw_hazard_o']}, mask=0x{obs['st1_hazard_mask_o']:06x}), "
                f"expected=(haz={exp_st1_haz}, mask=0x{exp_st1_mask:06x})"
            )

        # ---------------------------------------------------------------------
        # 4. Verify `d4` Dual-Load Slot Allocation Safety, Priority & Progress
        # ---------------------------------------------------------------------
        ld0_acc = obs["ld0_accept_o"]
        ld0_oh = obs["ld0_slot_oh_o"]
        ld1_acc = obs["ld1_accept_o"]
        ld1_oh = obs["ld1_slot_oh_o"]

        if ld0_acc == 1:
            if stim.ld0_req_vld_i == 0:
                errs.append(f"cyc={cyc}: ghost ld0_accept_o=1 while ld0_req_vld_i=0")
            if not is_onehot(ld0_oh, n):
                errs.append(f"cyc={cyc}: ld0_slot_oh_o=0x{ld0_oh:06x} is not one-hot when ld0_accept_o=1")
            if (ld0_oh & surviving_mask) != 0:
                errs.append(
                    f"cyc={cyc}: ld0_slot_oh_o=0x{ld0_oh:06x} collides with surviving valid slots 0x{surviving_mask:06x}"
                )
        else:
            if ld0_oh != 0:
                errs.append(f"cyc={cyc}: ld0_slot_oh_o=0x{ld0_oh:06x} non-zero while ld0_accept_o=0")

        if ld1_acc == 1:
            if stim.ld1_req_vld_i == 0:
                errs.append(f"cyc={cyc}: ghost ld1_accept_o=1 while ld1_req_vld_i=0")
            if not is_onehot(ld1_oh, n):
                errs.append(f"cyc={cyc}: ld1_slot_oh_o=0x{ld1_oh:06x} is not one-hot when ld1_accept_o=1")
            if (ld1_oh & surviving_mask) != 0:
                errs.append(
                    f"cyc={cyc}: ld1_slot_oh_o=0x{ld1_oh:06x} collides with surviving valid slots 0x{surviving_mask:06x}"
                )
        else:
            if ld1_oh != 0:
                errs.append(f"cyc={cyc}: ld1_slot_oh_o=0x{ld1_oh:06x} non-zero while ld1_accept_o=0")

        if ld0_acc == 1 and ld1_acc == 1 and (ld0_oh & ld1_oh) != 0:
            errs.append(f"cyc={cyc}: ld0 and ld1 picked identical slot 0x{ld0_oh:06x}!")

        if stim.ld0_req_vld_i == 1 and ld0_acc == 0 and ld1_acc == 1:
            errs.append(f"cyc={cyc}: age priority violation! Younger ld1 accepted while older ld0 was rejected!")

        exp_fire_grant = 1 if (stim.ext_ld_stall_i == 0 and (ld0_acc == 1 or ld1_acc == 1)) else 0
        if obs["ld_fire_grant_o"] != exp_fire_grant:
            errs.append(
                f"cyc={cyc}: ld_fire_grant_o mismatch: got={obs['ld_fire_grant_o']}, expected={exp_fire_grant}"
            )

        # Single-port forward-progress guard (compatible with `mut_perf_no_sweep_reuse`,
        # `mut_perf_single_ld_alloc`, and `mut_perf_cross_ld_serialize`!):
        pre_free_mask = (~pre_valid_mask) & self.all_slots_mask
        if pre_free_mask != 0:
            if stim.ld0_req_vld_i == 1 and ld0_acc == 0:
                errs.append(
                    f"cyc={cyc}: liveness failure! Free slots 0x{pre_free_mask:06x} existed prior to clear_mask, "
                    f"yet ld0_accept_o==0 (ext_ld_stall_i={stim.ext_ld_stall_i})"
                )
            elif (
                stim.ld0_req_vld_i == 0
                and stim.ld1_req_vld_i == 1
                and (not is_cross_64b_line(stim.ld1_page_off_i, stim.ld1_size_i))
                and ld1_acc == 0
            ):
                errs.append(
                    f"cyc={cyc}: liveness failure! Free slots 0x{pre_free_mask:06x} existed for solo intra-line ld1, "
                    f"yet ld1_accept_o==0 (ext_ld_stall_i={stim.ext_ld_stall_i})"
                )

        # ---------------------------------------------------------------------
        # 5. Snapshot Pre-Edge Metadata & Advance Architectural State
        # ---------------------------------------------------------------------
        pre_slot_meta = [dict(m) if m is not None else None for m in self.slot_meta]
        pre_slot_pc = list(self.slot_pc)
        checked_lpt_vld = self.exp_lpt_vld
        checked_lpt_pc_set = set(self.exp_lpt_pc_set)

        if exp_st0_haz == 1:
            self.exp_lpt_vld = 1
            self.exp_lpt_pc_set = {self.slot_pc[s] for s in st0_hits}
            self.total_st0_hazards += 1
            self.total_lpt_trains += 1
        elif exp_st1_haz == 1:
            self.exp_lpt_vld = 1
            self.exp_lpt_pc_set = {self.slot_pc[s] for s in st1_hits}
            self.total_st1_hazards += 1
            self.total_lpt_trains += 1
        else:
            self.exp_lpt_vld = 0
            self.exp_lpt_pc_set = {0}
        if exp_st0_haz == 1 and exp_st1_haz == 1:
            self.total_st1_hazards += 1

        # Apply `clear_mask_i` first (always active even when `ext_ld_stall_i == 1`)
        for s in range(n):
            if (stim.clear_mask_i >> s) & 1:
                self.slot_bytes[s] = set()
                self.slot_pc[s] = 0
                self.slot_meta[s] = None
        next_valid_mask = surviving_mask

        committed_slots: dict[str, int] = {}
        if exp_fire_grant == 1:
            if ld0_acc == 1 and is_onehot(ld0_oh, n):
                s0 = onehot_to_idx(ld0_oh)
                base0 = (stim.ld0_pa_page_i << 12) + stim.ld0_page_off_i
                self.slot_bytes[s0] = set(range(base0, base0 + stim.ld0_size_i))
                self.slot_pc[s0] = stim.ld0_pc_idx_i
                self.slot_meta[s0] = {
                    "pa_page": stim.ld0_pa_page_i,
                    "page_off": stim.ld0_page_off_i,
                    "size": stim.ld0_size_i,
                    "pc_idx": stim.ld0_pc_idx_i,
                }
                next_valid_mask |= ld0_oh
                committed_slots["ld0"] = s0
                self.total_committed_loads += 1

            if ld1_acc == 1 and is_onehot(ld1_oh, n):
                s1 = onehot_to_idx(ld1_oh)
                base1 = (stim.ld1_pa_page_i << 12) + stim.ld1_page_off_i
                self.slot_bytes[s1] = set(range(base1, base1 + stim.ld1_size_i))
                self.slot_pc[s1] = stim.ld1_pc_idx_i
                self.slot_meta[s1] = {
                    "pa_page": stim.ld1_pa_page_i,
                    "page_off": stim.ld1_page_off_i,
                    "size": stim.ld1_size_i,
                    "pc_idx": stim.ld1_pc_idx_i,
                }
                next_valid_mask |= ld1_oh
                committed_slots["ld1"] = s1
                self.total_committed_loads += 1

        self.valid_mask = next_valid_mask & self.all_slots_mask
        self.cycle += 1

        ctx = {
            "cycle": cyc,
            "pre_valid_mask": pre_valid_mask,
            "surviving_mask": surviving_mask,
            "post_valid_mask": self.valid_mask,
            "pre_slot_meta": pre_slot_meta,
            "pre_slot_pc": pre_slot_pc,
            "st0_hits": st0_hits,
            "st1_hits": st1_hits,
            "exp_st0_haz": exp_st0_haz,
            "exp_st1_haz": exp_st1_haz,
            "checked_lpt_vld": checked_lpt_vld,
            "checked_lpt_pc_set": checked_lpt_pc_set,
            "committed_slots": committed_slots,
        }
        return errs, ctx


class RAWCAMDriver:
    """Dual-instance Picker PyDUT driver (`c12_*` for RAW_ENTRIES=12, `c24_*` for RAW_ENTRIES=24)."""

    def __init__(
        self,
        wave_path: Path,
        cov: RawCamCoverageCollector | None = None,
        coverage_path: Path | None = None,
    ) -> None:
        dut_kwargs: dict[str, str] = {"waveform_filename": str(wave_path)}
        if coverage_path is not None:
            dut_kwargs["coverage_filename"] = str(coverage_path)
        self.dut = DUTRAWCAMSuite(**dut_kwargs)
        self.cov = cov
        self.dut.InitClock("clk")

        # Support either global `reset_i` or per-instance `c12_reset_i` / `c24_reset_i`
        self._has_global_reset = hasattr(self.dut, "reset_i")
        if self._has_global_reset:
            self.dut.reset_i.AsImmWrite()
            self.dut.reset_i.value = 0
        for n in ENTRY_COUNTS:
            if hasattr(self.dut, f"c{n}_reset_i"):
                rpin = getattr(self.dut, f"c{n}_reset_i")
                rpin.AsImmWrite()
                rpin.value = 0

        self._in_pins: dict[tuple[int, str], object] = {}
        self._in_is_prefixed: dict[tuple[int, str], bool] = {}
        self._out_pins: dict[tuple[int, str], object] = {}

        seen_shared: set[str] = set()
        for n in ENTRY_COUNTS:
            for inp in INSTANCE_INPUTS:
                p_name = f"c{n}_{inp}"
                if hasattr(self.dut, p_name):
                    pin = getattr(self.dut, p_name)
                    pin.AsImmWrite()
                    pin.value = 0
                    self._in_pins[(n, inp)] = pin
                    self._in_is_prefixed[(n, inp)] = True
                else:
                    pin = getattr(self.dut, inp)
                    if inp not in seen_shared:
                        pin.AsImmWrite()
                        pin.value = 0
                        seen_shared.add(inp)
                    self._in_pins[(n, inp)] = pin
                    self._in_is_prefixed[(n, inp)] = False

            for outp in INSTANCE_OUTPUTS:
                p_name = f"c{n}_{outp}"
                self._out_pins[(n, outp)] = getattr(self.dut, p_name) if hasattr(self.dut, p_name) else getattr(self.dut, outp)

        self.dut.RefreshComb()

    def close(self) -> None:
        self.dut.Finish()

    def _set_reset(self, n: int, val: int) -> None:
        if self._has_global_reset:
            self.dut.reset_i.value = val
        for m in ENTRY_COUNTS:
            if hasattr(self.dut, f"c{m}_reset_i"):
                getattr(self.dut, f"c{m}_reset_i").value = val if m == n else 0

    def _zero_prefixed_inputs(self, n: int) -> None:
        for inp in INSTANCE_INPUTS:
            if self._in_is_prefixed[(n, inp)]:
                self._in_pins[(n, inp)].value = 0

    def reset_one(self, raw_entries: int, mon: RawCamMonitor) -> None:
        other = 24 if raw_entries == 12 else 12
        self._zero_prefixed_inputs(other)
        mon.reset()
        self.step(raw_entries, mon, RawCamStimulus(reset_i=1), "rst0")
        self.step(raw_entries, mon, RawCamStimulus(reset_i=1), "rst1")

    def step(
        self,
        raw_entries: int,
        mon: RawCamMonitor,
        stim: RawCamStimulus,
        tag: str = "",
    ) -> dict[str, int]:
        other = 24 if raw_entries == 12 else 12
        self._zero_prefixed_inputs(other)
        self._set_reset(raw_entries, stim.reset_i)

        for inp in INSTANCE_INPUTS:
            self._in_pins[(raw_entries, inp)].value = getattr(stim, inp)

        self.dut.RefreshComb()
        obs = {k: int(self._out_pins[(raw_entries, k)].value) for k in INSTANCE_OUTPUTS}
        errs, ctx = mon.check_and_step(stim, obs)
        assert not errs, f"[RAW_ENTRIES={raw_entries} {tag}] " + "; ".join(errs)

        if self.cov is not None and not stim.reset_i:
            self.cov.sample_cycle(raw_entries, stim, obs, ctx)

        self.dut.Step(1)
        return obs

    def commit_loads(
        self,
        raw_entries: int,
        mon: RawCamMonitor,
        loads: list[tuple[int, int, int, int]],
        clear_mask_first_cycle: int = 0,
        tag: str = "alloc",
    ) -> list[int]:
        """Dispatch `(pa_page, page_off, size, pc_idx)` pairs dual-wide (`ld0 + ld1`), re-issuing any
        unaccepted Load on subsequent cycles so Golden/Alt exercise full 2-wide allocation in 1 cycle
        while conservative throughput mutants still load the exact table state without false L3/L4 failure.
        Returns the allocated physical slot index for each Load in `loads`.
        """
        pending = list(enumerate(loads))
        slots: list[int | None] = [None] * len(loads)
        first = True
        guard = 0
        max_guard = len(loads) * 3 + 4

        while pending:
            guard += 1
            assert guard <= max_guard, f"[RAW_ENTRIES={raw_entries} {tag}] Load allocation failed to make progress!"
            cmask = clear_mask_first_cycle if first else 0
            first = False

            idx0, (pa0, off0, sz0, pc0) = pending[0]
            if len(pending) >= 2:
                idx1, (pa1, off1, sz1, pc1) = pending[1]
                stim = RawCamStimulus(
                    clear_mask_i=cmask,
                    ld0_req_vld_i=1,
                    ld0_pa_page_i=pa0,
                    ld0_page_off_i=off0,
                    ld0_size_i=sz0,
                    ld0_pc_idx_i=pc0,
                    ld1_req_vld_i=1,
                    ld1_pa_page_i=pa1,
                    ld1_page_off_i=off1,
                    ld1_size_i=sz1,
                    ld1_pc_idx_i=pc1,
                )
                obs = self.step(raw_entries, mon, stim, f"{tag}_g{guard}")
                if obs["ld_fire_grant_o"] == 1:
                    if obs["ld0_accept_o"] == 1 and obs["ld1_accept_o"] == 1:
                        slots[idx0] = onehot_to_idx(obs["ld0_slot_oh_o"])
                        slots[idx1] = onehot_to_idx(obs["ld1_slot_oh_o"])
                        pending = pending[2:]
                    elif obs["ld0_accept_o"] == 1:
                        slots[idx0] = onehot_to_idx(obs["ld0_slot_oh_o"])
                        pending = pending[1:]
            else:
                stim = RawCamStimulus(
                    clear_mask_i=cmask,
                    ld0_req_vld_i=1,
                    ld0_pa_page_i=pa0,
                    ld0_page_off_i=off0,
                    ld0_size_i=sz0,
                    ld0_pc_idx_i=pc0,
                )
                obs = self.step(raw_entries, mon, stim, f"{tag}_g{guard}")
                if obs["ld_fire_grant_o"] == 1 and obs["ld0_accept_o"] == 1:
                    slots[idx0] = onehot_to_idx(obs["ld0_slot_oh_o"])
                    pending = pending[1:]

        return [int(s) for s in slots if s is not None]
