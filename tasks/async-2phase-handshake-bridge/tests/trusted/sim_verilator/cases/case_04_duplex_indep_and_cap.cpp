// Case 04: Full-duplex independence, exact CHAN_CAP in-flight capacity & backpressure,
// and busy flag indication. Covers F04, F05, F09.
#include "case_api.hpp"
#include "dut_env.hpp"

#include <cstdint>

static void run_cap_and_indep(bridge_tb::BridgeEnv& env, async_tb::CaseCtx& ctx, bool four_phase) {
    const std::string tag = four_phase ? "4phase" : "2phase";
    const uint64_t cap = bridge_tb::kChanCap;

    // --- Part 1: Stall forward (dst_ack_en = false), fill exactly CHAN_CAP forward beats ---
    env.dst_ack_en = false;
    env.bwd_ready_en = true;
    env.bwd_ready_mask = 0xFFFFFFFFU;

    const uint64_t fwd_before = env.fwd_sent;
    for (uint64_t i = 0; i < cap + 4; ++i) {
        env.fwd_tx_q.push_back({0xF000000000000000ULL + i, i == (cap + 3)});
    }
    // Give plenty of cycles for forward channel to fill up to CHAN_CAP and stall
    env.eng.step_domain_cycles(bridge_tb::DOM_CFG, 80);

    const uint64_t fwd_inflight = env.fwd_sent - fwd_before;
    if (fwd_inflight != cap) {
        ctx.log.add("F05", tag + ": fwd stalled inflight=" + std::to_string(fwd_inflight) +
                               " expected CHAN_CAP=" + std::to_string(cap));
    }
    if (env.dut.fwd_in_ready != 0) {
        ctx.log.add("F05", tag + ": fwd_in_ready not 0 when forward channel full");
    }
    if (env.dut.stat_fwd_busy != 1 || env.dut.stat_busy != 1) {
        ctx.log.add("F09", tag + ": stat_fwd_busy/stat_busy not 1 while forward has in-flight beats");
    }

    // While forward is completely stalled, send 2*CHAN_CAP backward beats and verify full delivery (F04)
    const uint64_t bwd_before = env.bwd_done;
    const uint64_t bwd_burst = 2 * cap;
    for (uint64_t i = 0; i < bwd_burst; ++i) {
        env.bwd_tx_q.push_back({0xB000000000000000ULL + i});
    }
    for (uint64_t c = 0; c < 600 && (env.bwd_done - bwd_before) < bwd_burst; ++c) {
        env.eng.step_domain_cycles(bridge_tb::DOM_CFG, 1);
    }
    if ((env.bwd_done - bwd_before) != bwd_burst) {
        ctx.log.add("F04", tag + ": backward blocked while forward stalled; bwd_done=" +
                               std::to_string(env.bwd_done - bwd_before) + "/" + std::to_string(bwd_burst));
    }

    // Unstall forward and drain all cap + 4 beats
    env.dst_ack_en = true;
    if (!env.wait_until_drained(1500)) {
        ctx.log.add("F05", tag + ": forward failed to drain after unstall");
    }
    env.wait_idle_32_cfg();
    if (env.dut.stat_busy != 0 || env.dut.stat_fwd_busy != 0 || env.dut.stat_bwd_busy != 0) {
        ctx.log.add("F09", tag + ": busy flags not 0 after forward drain + 32 cfg cycles");
    }

    // --- Part 2: Stall backward (bwd_ready_en = false), fill exactly CHAN_CAP backward beats ---
    env.bwd_ready_en = false;
    const uint64_t bwd_acc_before = env.bwd_accepted;
    for (uint64_t i = 0; i < cap + 4; ++i) {
        env.bwd_tx_q.push_back({0xB100000000000000ULL + i});
    }
    env.eng.step_domain_cycles(bridge_tb::DOM_CFG, 80);

    const uint64_t bwd_inflight = env.bwd_accepted - bwd_acc_before;
    if (bwd_inflight != cap) {
        ctx.log.add("F05", tag + ": bwd stalled inflight=" + std::to_string(bwd_inflight) +
                               " expected CHAN_CAP=" + std::to_string(cap));
    }
    if (env.dut.stat_bwd_busy != 1 || env.dut.stat_busy != 1) {
        ctx.log.add("F09", tag + ": stat_bwd_busy/stat_busy not 1 while backward has in-flight beats");
    }

    // While backward is completely stalled, send 2*CHAN_CAP forward beats and verify full delivery (F04)
    const uint64_t fwd_done_before = env.fwd_done;
    const uint64_t fwd_burst = 2 * cap;
    for (uint64_t i = 0; i < fwd_burst; ++i) {
        env.fwd_tx_q.push_back({0xF100000000000000ULL + i, (i % 2) == 1});
    }
    for (uint64_t c = 0; c < 600 && (env.fwd_done - fwd_done_before) < fwd_burst; ++c) {
        env.eng.step_domain_cycles(bridge_tb::DOM_CFG, 1);
    }
    if ((env.fwd_done - fwd_done_before) != fwd_burst) {
        ctx.log.add("F04", tag + ": forward blocked while backward stalled; fwd_done=" +
                               std::to_string(env.fwd_done - fwd_done_before) + "/" + std::to_string(fwd_burst));
    }

    // Unstall backward and drain all cap + 4 beats
    env.bwd_ready_en = true;
    if (!env.wait_until_drained(1500)) {
        ctx.log.add("F05", tag + ": backward failed to drain after unstall");
    }
    env.wait_idle_32_cfg();
    if (env.dut.stat_busy != 0 || env.dut.stat_fwd_busy != 0 || env.dut.stat_bwd_busy != 0) {
        ctx.log.add("F09", tag + ": busy flags not 0 after backward drain + 32 cfg cycles");
    }
}

ASYNC_CASE(case_duplex_indep_and_cap, "F04", "F05", "F09") {
    bridge_tb::BridgeEnv env(&ctx.log);
    env.wit = &ctx.wit;
    env.apply_reset_and_staggered_release({bridge_tb::DOM_SRC, bridge_tb::DOM_DST, bridge_tb::DOM_CFG}, 4);

    // Ensure even total beats per direction in 2-phase (cap+4 + 2*cap = 3*cap+4, even since cap is 4/8/16)
    run_cap_and_indep(env, ctx, false);

    env.switch_mode(true);
    run_cap_and_indep(env, ctx, true);

    ctx.note("verified CHAN_CAP=" + std::to_string(bridge_tb::kChanCap) +
             " backpressure, bidirectional independence, and busy flags in 2-phase & 4-phase");
}
