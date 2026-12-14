"""Picker PyDUT Driver, Monotonic 64-bit `abs_id` Ground-Truth Oracle & Protocol Monitor (`stid_wrap_driver.py`).

Core Verification Principle (Zero Wrap-Shadow FSM):
  - Python NEVER duplicates hardware's 2-bit wrap or circular `in_closed_arc` arithmetic.
  - Every accepted Store receives a strictly monotonic 64-bit integer `st_abs_id = 1, 2, 3, ...`.
  - Three simple ground-truth structures track exact architectural state:
      1. `front_sb`: uncommitted front-end Store list `[FrontStore(abs_id, phys_idx), ...]`;
      2. `rmw_q`: 4-stage FIFO `[stage0, stage1, stage2, stage3]` modeling Parent's 4-cycle post-commit RMW pipeline,
         updating `max_drained_st_abs_id` as committed Stores exit `stage3` (`st_l1d_done_cnt_o`);
      3. `raw_slots[0..RAW_ENTRIES-1]`: active speculative Load entries `RawSlot(tag, snap_latest_st_abs_id)`
         (`ld_exec` at d4 is older than same-cycle `st0/st1_req` at d2, so it snapshots the youngest live Store
         `abs_id` prior to same-cycle Store dispatch).
  - Reverse-CAM AGU check (`agu0`, `agu1`) on surviving `RAW` slot `s` for uncommitted Store `st` in `front_sb`:
      `expected_mask[s] = 1` iff `slot.tag == agu_tag` and `st.abs_id <= slot.snap_latest_st_abs_id`.
  - Enforces strict stimulus realism: forbids `st_commit_cnt_i > len(front_sb)`, forbids same-cycle
    `br_flush_vld_i & st_commit_cnt_i != 0`, forbids `br_keep_uncommitted_cnt_i > len(front_sb)`, and
    forbids AGU queries to physical slots not belonging to active uncommitted `front_sb`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from STIDWrapSuite import DUTSTIDWrapSuite

if TYPE_CHECKING:
    from functional_coverage import STIDWrapCoverageCollector

SCALE_CONFIGS: dict[int, int] = {
    12: 8,   # s12: SB_SIZE = 12, RAW_ENTRIES = 8,  TAG_W = 16
    20: 16,  # s20: SB_SIZE = 20, RAW_ENTRIES = 16, TAG_W = 16
}
SB_SIZES = (12, 20)
TAG_MASK = 0xFFFF

INSTANCE_INPUTS = (
    "st0_req_vld_i",
    "st1_req_vld_i",
    "ext_st_stall_i",
    "st_commit_cnt_i",
    "ld_exec_vld_i",
    "ld_exec_tag_i",
    "agu0_vld_i",
    "agu0_phys_idx_i",
    "agu0_tag_i",
    "agu1_vld_i",
    "agu1_phys_idx_i",
    "agu1_tag_i",
    "br_flush_vld_i",
    "br_keep_uncommitted_cnt_i",
)

INSTANCE_OUTPUTS = (
    "st_fire_grant_o",
    "st_alloc_can_accept_o",
    "st0_phys_idx_o",
    "st1_phys_idx_o",
    "st_l1d_done_cnt_o",
    "ld_raw_accept_o",
    "ld_raw_slot_oh_o",
    "raw_valid_mon_o",
    "agu0_raw_hazard_o",
    "agu0_hazard_mask_o",
    "agu1_raw_hazard_o",
    "agu1_hazard_mask_o",
    "err_stid_oob_o",
    "err_slot_collision_o",
    "err_capacity_violation_o",
)


@dataclass(frozen=True)
class STIDWrapStimulus:
    reset_i: int = 0
    st0_req_vld_i: int = 0
    st1_req_vld_i: int = 0
    ext_st_stall_i: int = 0
    st_commit_cnt_i: int = 0
    ld_exec_vld_i: int = 0
    ld_exec_tag_i: int = 0
    agu0_vld_i: int = 0
    agu0_phys_idx_i: int = 0
    agu0_tag_i: int = 0
    agu1_vld_i: int = 0
    agu1_phys_idx_i: int = 0
    agu1_tag_i: int = 0
    br_flush_vld_i: int = 0
    br_keep_uncommitted_cnt_i: int = 0


@dataclass(frozen=True)
class FrontStore:
    abs_id: int
    phys_idx: int
    logical_pos: int


@dataclass(frozen=True)
class RawSlot:
    tag: int
    snap_latest_st_abs_id: int
    alloc_cycle: int
    had_zero_inflight_at_alloc: bool
    same_cycle_younger_st_abs_ids: tuple[int, ...] = ()


class STIDWrapMonitor:
    """Monotonic 64-bit `abs_id` ground-truth referee & stimulus realism checker."""

    def __init__(self, sb_size: int, enforce_realism: bool = True) -> None:
        assert sb_size in SCALE_CONFIGS, f"Unsupported SB_SIZE={sb_size}"
        self.sb_size = sb_size
        self.raw_entries = SCALE_CONFIGS[sb_size]
        self.enforce_realism = enforce_realism
        self.reset()

    def reset(self) -> None:
        self.cycle = 0
        self.next_st_abs_id = 1
        self.max_drained_st_abs_id = 0
        self.front_sb: list[FrontStore] = []
        # 4-stage post-commit RMW pipeline matching `rmw_pipe_q0..3` in Parent
        self.rmw_q: list[list[FrontStore]] = [[], [], [], []]
        self.raw_slots: list[RawSlot | None] = [None] * self.raw_entries

        # Physical ring slot indices [0 .. SB_SIZE-1] & monotonic logical counts (for quadrant coverage)
        self.alloc_phys_idx = 0
        self.commit_phys_idx = 0
        self.total_committed_stores = 0
        self.total_drained_stores = 0
        self.total_dispatched_stores = 0
        self.total_accepted_loads = 0

    @property
    def inflight_rmw_count(self) -> int:
        return sum(len(stg) for stg in self.rmw_q)

    @property
    def total_unwritten_stores(self) -> int:
        """Total uncommitted front-end stores + committed stores still traversing 4-stage RMW pipeline."""
        return len(self.front_sb) + self.inflight_rmw_count

    @property
    def raw_occupancy(self) -> int:
        return sum(1 for s in self.raw_slots if s is not None)

    @property
    def logical_alloc_pos(self) -> int:
        return self.total_committed_stores + len(self.front_sb)

    def _youngest_rmw_or_drained_abs_id(self, max_drained_now: int) -> int:
        # `rmw_q[0]` holds the most recently committed stores; `rmw_q[2]` holds older ones (`rmw_q[3]` drains now)
        for stg_idx in (0, 1, 2):
            if self.rmw_q[stg_idx]:
                return self.rmw_q[stg_idx][-1].abs_id
        return max_drained_now

    def youngest_live_st_abs_id(self, front_view: list[FrontStore], max_drained_now: int) -> int:
        """Youngest non-flushed Store `abs_id` currently alive in front_sb, RMW pipeline, or L1D-drained."""
        if front_view:
            return front_view[-1].abs_id
        return self._youngest_rmw_or_drained_abs_id(max_drained_now)

    def valid_agu_phys_map(self, commit_cnt: int = 0, br_flush: int = 0, keep_cnt: int = 0) -> dict[int, FrontStore]:
        """Return uncommitted `front_sb` stores eligible for AGU resolution in this cycle."""
        hi = keep_cnt if br_flush else len(self.front_sb)
        lo = commit_cnt if not br_flush else 0
        return {st.phys_idx: st for st in self.front_sb[lo:hi]}

    def check_and_step(self, stim: STIDWrapStimulus, obs: dict[str, int]) -> tuple[list[str], dict]:
        if stim.reset_i:
            self.reset()
            return [], {"reset": True}

        cyc = self.cycle
        errs: list[str] = []

        # ---------------------------------------------------------------------
        # 1. Stimulus Realism Self-Checks (Zero Nonsense Stimulus!)
        # ---------------------------------------------------------------------
        if self.enforce_realism:
            if stim.st0_req_vld_i not in (0, 1) or stim.st1_req_vld_i not in (0, 1):
                raise AssertionError(f"cyc={cyc}: st0/st1_req_vld_i must be 0 or 1")
            if stim.ext_st_stall_i not in (0, 1) or stim.ld_exec_vld_i not in (0, 1):
                raise AssertionError(f"cyc={cyc}: ext_st_stall_i / ld_exec_vld_i must be 0 or 1")
            if stim.br_flush_vld_i not in (0, 1):
                raise AssertionError(f"cyc={cyc}: br_flush_vld_i must be 0 or 1")
            if not (0 <= stim.st_commit_cnt_i <= 2):
                raise AssertionError(f"cyc={cyc}: st_commit_cnt_i={stim.st_commit_cnt_i} outside [0, 2]")
            if stim.st_commit_cnt_i > len(self.front_sb):
                raise AssertionError(
                    f"cyc={cyc}: illegal st_commit_cnt_i={stim.st_commit_cnt_i} > uncommitted={len(self.front_sb)}"
                )
            if stim.br_flush_vld_i == 1:
                if stim.st_commit_cnt_i != 0:
                    raise AssertionError(f"cyc={cyc}: illegal concurrent br_flush_vld_i=1 and st_commit_cnt_i!=0")
                if not (0 <= stim.br_keep_uncommitted_cnt_i <= len(self.front_sb)):
                    raise AssertionError(
                        f"cyc={cyc}: illegal br_keep_uncommitted_cnt_i={stim.br_keep_uncommitted_cnt_i} "
                        f"with uncommitted={len(self.front_sb)}"
                    )
            elif stim.br_keep_uncommitted_cnt_i != 0:
                raise AssertionError(f"cyc={cyc}: keep br_keep_uncommitted_cnt_i=0 when br_flush_vld_i=0")

            eligible_agu = self.valid_agu_phys_map(
                commit_cnt=stim.st_commit_cnt_i,
                br_flush=stim.br_flush_vld_i,
                keep_cnt=stim.br_keep_uncommitted_cnt_i,
            )
            full_front_map = {st.phys_idx: st for st in self.front_sb}
            for port, vld, pidx, tag in (
                ("agu0", stim.agu0_vld_i, stim.agu0_phys_idx_i, stim.agu0_tag_i),
                ("agu1", stim.agu1_vld_i, stim.agu1_phys_idx_i, stim.agu1_tag_i),
            ):
                if vld not in (0, 1):
                    raise AssertionError(f"cyc={cyc}: {port}_vld_i must be 0 or 1")
                if not (0 <= tag <= TAG_MASK):
                    raise AssertionError(f"cyc={cyc}: {port}_tag_i=0x{tag:x} out of 16-bit range")
                if vld == 1:
                    if pidx not in eligible_agu:
                        raise AssertionError(
                            f"cyc={cyc}: illegal {port}_phys_idx_i={pidx} not in active uncommitted front_sb "
                            f"{sorted(eligible_agu.keys())} (all front_sb={sorted(full_front_map.keys())})"
                        )

        # ---------------------------------------------------------------------
        # 2. Sticky Parent Alarms, Pre-Cycle `raw_valid_mon_o` & 4-Stage RMW Pipe
        # ---------------------------------------------------------------------
        for err_pin in ("err_stid_oob_o", "err_slot_collision_o", "err_capacity_violation_o"):
            if obs[err_pin] != 0:
                errs.append(f"cyc={cyc}: sticky hardware protocol alarm {err_pin}=1!")

        exp_raw_valid_pre = sum((1 << s) for s in range(self.raw_entries) if self.raw_slots[s] is not None)
        if obs["raw_valid_mon_o"] != exp_raw_valid_pre:
            errs.append(
                f"cyc={cyc}: raw_valid_mon_o=0x{obs['raw_valid_mon_o']:04x} != expected 0x{exp_raw_valid_pre:04x}"
            )

        draining_now = self.rmw_q[3]
        done_cnt = len(draining_now)
        if obs["st_l1d_done_cnt_o"] != done_cnt:
            errs.append(f"cyc={cyc}: st_l1d_done_cnt_o={obs['st_l1d_done_cnt_o']} != expected {done_cnt}")

        max_drained_now = draining_now[-1].abs_id if done_cnt > 0 else self.max_drained_st_abs_id
        drain_pos_pre = self.total_drained_stores
        drain_pos_post = drain_pos_pre + done_cnt
        alloc_pos_pre = self.logical_alloc_pos
        alloc_idx_pre = self.alloc_phys_idx
        uncomm_pre = len(self.front_sb)
        raw_occ_pre = self.raw_occupancy
        total_unwritten_pre = self.total_unwritten_stores
        rmw_phys_set = {st.phys_idx for stg in self.rmw_q for st in stg}

        # ---------------------------------------------------------------------
        # 3. Exact `abs_id` Drain Sweep & Branch Rollback on `raw_slots`
        # ---------------------------------------------------------------------
        surviving_slots: list[RawSlot | None] = list(self.raw_slots)
        swept_by_drain_slots: list[int] = []
        swept_zero_inflight_slot = False
        swept_tags_this_cycle: set[int] = set()

        if done_cnt > 0:
            for s, entry in enumerate(surviving_slots):
                if entry is not None and entry.snap_latest_st_abs_id <= max_drained_now:
                    swept_by_drain_slots.append(s)
                    swept_tags_this_cycle.add(entry.tag)
                    if entry.had_zero_inflight_at_alloc:
                        swept_zero_inflight_slot = True
                    surviving_slots[s] = None

        killed_by_flush_slots: list[int] = []
        survived_flush_slots: list[int] = []
        if stim.br_flush_vld_i == 1:
            surv_front = self.front_sb[: stim.br_keep_uncommitted_cnt_i]
            surv_max_abs_id = self.youngest_live_st_abs_id(surv_front, max_drained_now)
            for s, entry in enumerate(surviving_slots):
                if entry is not None:
                    if entry.snap_latest_st_abs_id > surv_max_abs_id:
                        killed_by_flush_slots.append(s)
                        surviving_slots[s] = None
                    else:
                        survived_flush_slots.append(s)

        # ---------------------------------------------------------------------
        # 4. Dual-Port Store AGU Reverse-CAM Hazard Verification (`agu0`, `agu1`)
        # ---------------------------------------------------------------------
        front_by_phys = {st.phys_idx: st for st in self.front_sb}
        agu_query_stores: list[FrontStore | None] = [None, None]
        agu_exp_masks = [0, 0]

        for k, vld, pidx, qtag in (
            (0, stim.agu0_vld_i, stim.agu0_phys_idx_i, stim.agu0_tag_i),
            (1, stim.agu1_vld_i, stim.agu1_phys_idx_i, stim.agu1_tag_i),
        ):
            if vld == 0:
                exp_mask = 0
                exp_haz = 0
            else:
                st_q = front_by_phys[pidx]
                agu_query_stores[k] = st_q
                exp_mask = 0
                for s, entry in enumerate(surviving_slots):
                    if entry is not None and entry.tag == qtag and st_q.abs_id <= entry.snap_latest_st_abs_id:
                        exp_mask |= (1 << s)
                exp_haz = 1 if exp_mask != 0 else 0

            agu_exp_masks[k] = exp_mask
            got_mask = obs[f"agu{k}_hazard_mask_o"]
            got_haz = obs[f"agu{k}_raw_hazard_o"]
            if got_mask != exp_mask:
                errs.append(
                    f"cyc={cyc}: agu{k}_hazard_mask_o=0x{got_mask:04x} != expected 0x{exp_mask:04x} "
                    f"(phys_idx={pidx}, tag=0x{qtag:04x})"
                )
            if got_haz != exp_haz:
                errs.append(f"cyc={cyc}: agu{k}_raw_hazard_o={got_haz} != expected {exp_haz}")

        # ---------------------------------------------------------------------
        # 5. Front-End Dual-Store Ring Allocation Verification
        # ---------------------------------------------------------------------
        req_cnt = stim.st0_req_vld_i + stim.st1_req_vld_i
        base_avail_front = self.sb_size - uncomm_pre
        max_avail_front = base_avail_front + (0 if stim.br_flush_vld_i else stim.st_commit_cnt_i)

        can_acc = obs["st_alloc_can_accept_o"]
        if stim.br_flush_vld_i == 1:
            if can_acc != 0:
                errs.append(f"cyc={cyc}: st_alloc_can_accept_o=1 during br_flush_vld_i=1")
        else:
            if req_cnt == 0:
                if max_avail_front == 0 and can_acc != 0:
                    errs.append(f"cyc={cyc}: st_alloc_can_accept_o=1 when front SB completely full (avail=0)")
                elif base_avail_front > 0 and can_acc != 1:
                    errs.append(f"cyc={cyc}: st_alloc_can_accept_o=0 when idle with base_avail={base_avail_front}>0")
            else:
                if req_cnt > max_avail_front and can_acc != 0:
                    errs.append(
                        f"cyc={cyc}: st_alloc_can_accept_o=1 exceeds capacity (req={req_cnt}, max_avail={max_avail_front})"
                    )
                # Non-blocking progress guard when neither commit-bypass nor tail-boundary dual-wrap is needed
                must_accept_base = (req_cnt == 1 and base_avail_front >= 1) or (
                    req_cnt == 2 and base_avail_front >= 2 and alloc_idx_pre < self.sb_size - 2
                )
                if must_accept_base and can_acc != 1:
                    errs.append(
                        f"cyc={cyc}: illegal front-end stall st_alloc_can_accept_o=0 with base_avail={base_avail_front}, "
                        f"req_cnt={req_cnt}, alloc_idx={alloc_idx_pre}"
                    )

        if can_acc == 1 and req_cnt > 0:
            idx_p1 = 0 if (alloc_idx_pre + 1 == self.sb_size) else (alloc_idx_pre + 1)
            exp_st0_idx = alloc_idx_pre if stim.st0_req_vld_i == 1 else 0
            exp_st1_idx = (idx_p1 if stim.st0_req_vld_i == 1 else alloc_idx_pre) if stim.st1_req_vld_i == 1 else 0
        else:
            exp_st0_idx = 0
            exp_st1_idx = 0

        if obs["st0_phys_idx_o"] != exp_st0_idx:
            errs.append(f"cyc={cyc}: st0_phys_idx_o={obs['st0_phys_idx_o']} != expected {exp_st0_idx}")
        if obs["st1_phys_idx_o"] != exp_st1_idx:
            errs.append(f"cyc={cyc}: st1_phys_idx_o={obs['st1_phys_idx_o']} != expected {exp_st1_idx}")

        exp_grant = 1 if (req_cnt > 0 and can_acc == 1 and stim.ext_st_stall_i == 0 and stim.br_flush_vld_i == 0) else 0
        if obs["st_fire_grant_o"] != exp_grant:
            errs.append(f"cyc={cyc}: st_fire_grant_o={obs['st_fire_grant_o']} != expected {exp_grant}")

        # ---------------------------------------------------------------------
        # 6. Speculative Load RAW Allocation Verification (`ld_exec` older than same-cycle `st0/1`)
        # ---------------------------------------------------------------------
        base_free_raw = self.raw_entries - raw_occ_pre
        swept_free_raw = sum(1 for entry in surviving_slots if entry is None)
        ld_acc = obs["ld_raw_accept_o"]
        ld_oh = obs["ld_raw_slot_oh_o"]

        if stim.ld_exec_vld_i == 0 or stim.br_flush_vld_i == 1 or swept_free_raw == 0:
            if ld_acc != 0:
                errs.append(
                    f"cyc={cyc}: illegal ld_raw_accept_o=1 (ld_vld={stim.ld_exec_vld_i}, "
                    f"flush={stim.br_flush_vld_i}, swept_free={swept_free_raw})"
                )
            if ld_oh != 0:
                errs.append(f"cyc={cyc}: ld_raw_slot_oh_o=0x{ld_oh:04x} must be 0 when ld_raw_accept_o=0")
        else:
            if base_free_raw >= 1 and ld_acc != 1:
                errs.append(f"cyc={cyc}: illegal ld_raw_accept_o=0 with base_free_raw={base_free_raw}>=1")
            if ld_acc == 0 and ld_oh != 0:
                errs.append(f"cyc={cyc}: ld_raw_slot_oh_o=0x{ld_oh:04x} non-zero while ld_raw_accept_o=0")

        chosen_raw_slot: int | None = None
        if ld_acc == 1:
            is_onehot = (ld_oh != 0) and ((ld_oh & (ld_oh - 1)) == 0) and (ld_oh < (1 << self.raw_entries))
            if not is_onehot:
                errs.append(f"cyc={cyc}: ld_raw_slot_oh_o=0x{ld_oh:04x} is not a valid {self.raw_entries}-bit one-hot")
            else:
                chosen_raw_slot = ld_oh.bit_length() - 1
                if surviving_slots[chosen_raw_slot] is not None:
                    errs.append(f"cyc={cyc}: ld_raw_slot_oh_o overwrote live surviving RAW slot {chosen_raw_slot}")

        # ---------------------------------------------------------------------
        # 7. Commit State Transitions (`front_sb`, `rmw_q`, `raw_slots`, `abs_id`)
        # ---------------------------------------------------------------------
        # Snapshot youngest live Store `abs_id` BEFORE same-cycle `st0/st1` dispatch (`d4` older than `d2`!)
        snap_before_new_stores = self.youngest_live_st_abs_id(self.front_sb, max_drained_now)
        zero_inflight_after_drain = (len(self.front_sb) + sum(len(self.rmw_q[i]) for i in (0, 1, 2))) == 0

        dispatched_stores_now: list[FrontStore] = []
        if stim.br_flush_vld_i == 1:
            keep_k = stim.br_keep_uncommitted_cnt_i
            self.front_sb = self.front_sb[:keep_k]
            self.alloc_phys_idx = (self.commit_phys_idx + keep_k) % self.sb_size
            committed_now: list[FrontStore] = []
        else:
            c_cnt = stim.st_commit_cnt_i
            committed_now = self.front_sb[:c_cnt]
            self.front_sb = self.front_sb[c_cnt:]
            self.commit_phys_idx = (self.commit_phys_idx + c_cnt) % self.sb_size
            self.total_committed_stores += c_cnt

            if exp_grant == 1:
                for offset in range(req_cnt):
                    pidx = (alloc_idx_pre + offset) % self.sb_size
                    lpos = alloc_pos_pre + offset
                    st_obj = FrontStore(abs_id=self.next_st_abs_id, phys_idx=pidx, logical_pos=lpos)
                    self.next_st_abs_id += 1
                    self.front_sb.append(st_obj)
                    dispatched_stores_now.append(st_obj)
                self.alloc_phys_idx = (alloc_idx_pre + req_cnt) % self.sb_size
                self.total_dispatched_stores += req_cnt

        next_raw_slots = list(surviving_slots)
        if chosen_raw_slot is not None and chosen_raw_slot < self.raw_entries:
            next_raw_slots[chosen_raw_slot] = RawSlot(
                tag=stim.ld_exec_tag_i & TAG_MASK,
                snap_latest_st_abs_id=snap_before_new_stores,
                alloc_cycle=cyc,
                had_zero_inflight_at_alloc=zero_inflight_after_drain,
                same_cycle_younger_st_abs_ids=tuple(st.abs_id for st in dispatched_stores_now),
            )
            self.total_accepted_loads += 1

        self.rmw_q = [committed_now, self.rmw_q[0], self.rmw_q[1], self.rmw_q[2]]
        self.max_drained_st_abs_id = max_drained_now
        self.total_drained_stores = drain_pos_post
        self.raw_slots = next_raw_slots

        ctx = {
            "cycle": cyc,
            "uncomm_pre": uncomm_pre,
            "uncomm_post": len(self.front_sb),
            "raw_occ_pre": raw_occ_pre,
            "raw_occ_post": self.raw_occupancy,
            "total_unwritten_pre": total_unwritten_pre,
            "total_unwritten_post": self.total_unwritten_stores,
            "alloc_idx_pre": alloc_idx_pre,
            "alloc_idx_post": self.alloc_phys_idx,
            "alloc_pos_pre": alloc_pos_pre,
            "alloc_pos_post": self.logical_alloc_pos,
            "drain_pos_pre": drain_pos_pre,
            "drain_pos_post": drain_pos_post,
            "done_cnt": done_cnt,
            "req_cnt": req_cnt,
            "st_fired": exp_grant == 1,
            "ld_accepted": ld_acc == 1,
            "dispatched_stores_now": dispatched_stores_now,
            "swept_by_drain_slots": swept_by_drain_slots,
            "swept_zero_inflight_slot": swept_zero_inflight_slot,
            "swept_tags_this_cycle": swept_tags_this_cycle,
            "killed_by_flush_slots": killed_by_flush_slots,
            "survived_flush_slots": survived_flush_slots,
            "rmw_phys_set_pre": rmw_phys_set,
            "agu_query_stores": agu_query_stores,
            "agu_exp_masks": agu_exp_masks,
            "surviving_slots_snapshot": surviving_slots,
        }
        self.cycle += 1
        return errs, ctx


class STIDWrapDriver:
    """Dual-instance Picker PyDUT driver (`s12_*` for SB_SIZE=12/RAW=8, `s20_*` for SB_SIZE=20/RAW=16)."""

    def __init__(
        self,
        wave_path: Path,
        cov: STIDWrapCoverageCollector | None = None,
        coverage_path: Path | None = None,
    ) -> None:
        dut_kwargs: dict[str, str] = {"waveform_filename": str(wave_path)}
        if coverage_path is not None:
            dut_kwargs["coverage_filename"] = str(coverage_path)
        self.dut = DUTSTIDWrapSuite(**dut_kwargs)
        self.cov = cov
        self.dut.InitClock("clk")
        self.dut.reset_i.AsImmWrite()
        self.dut.reset_i.value = 0
        for sb in SB_SIZES:
            for inp in INSTANCE_INPUTS:
                pin = getattr(self.dut, f"s{sb}_{inp}")
                pin.AsImmWrite()
                pin.value = 0
        self.dut.RefreshComb()

    def close(self) -> None:
        self.dut.Finish()

    def _zero_instance_inputs(self, sb_size: int) -> None:
        for inp in INSTANCE_INPUTS:
            getattr(self.dut, f"s{sb_size}_{inp}").value = 0

    def reset_both(self, mon12: STIDWrapMonitor | None = None, mon20: STIDWrapMonitor | None = None) -> None:
        self.dut.reset_i.value = 1
        for sb in SB_SIZES:
            self._zero_instance_inputs(sb)
        self.dut.RefreshComb()
        if mon12 is not None:
            mon12.reset()
        if mon20 is not None:
            mon20.reset()
        self.dut.Step(2)
        self.dut.reset_i.value = 0
        self.dut.RefreshComb()

    def reset_one(self, sb_size: int, mon: STIDWrapMonitor) -> None:
        other = 20 if sb_size == 12 else 12
        self._zero_instance_inputs(other)
        self.step(sb_size, mon, STIDWrapStimulus(reset_i=1), "rst0")
        self.step(sb_size, mon, STIDWrapStimulus(reset_i=1), "rst1")

    def peek_comb(self, sb_size: int, stim: STIDWrapStimulus) -> dict[str, int]:
        """Apply combinational inputs and read outputs without advancing the clock or mutating monitor state."""
        other = 20 if sb_size == 12 else 12
        self._zero_instance_inputs(other)
        self.dut.reset_i.value = stim.reset_i
        for inp in INSTANCE_INPUTS:
            getattr(self.dut, f"s{sb_size}_{inp}").value = getattr(stim, inp)
        self.dut.RefreshComb()
        return {k: int(getattr(self.dut, f"s{sb_size}_{k}").value) for k in INSTANCE_OUTPUTS}

    def step(
        self,
        sb_size: int,
        mon: STIDWrapMonitor,
        stim: STIDWrapStimulus,
        tag: str = "",
    ) -> dict[str, int]:
        obs = self.peek_comb(sb_size, stim)
        errs, ctx = mon.check_and_step(stim, obs)
        assert not errs, f"[SB_SIZE={sb_size} {tag}] " + "; ".join(errs)

        if self.cov is not None and not stim.reset_i:
            self.cov.sample_cycle(sb_size, stim, obs, ctx)

        self.dut.Step(1)
        return obs
