// Case 03: 4-phase RZ handshake and clean 2-phase <-> 4-phase mode switching.
// Covers T05, T06, F01, F02, F03.
#include "case_api.hpp"
#include "dut_env.hpp"

#include <cstdint>

ASYNC_CASE(case_4phase_and_mode_switch, "T05", "T06", "F01", "F02", "F03") {
    bridge_tb::BridgeEnv env(&ctx.log, {{
        {4000, 0, 100},
        {4900, 300, 150},
        {7700, 600, 100},
    }});
    env.wit = &ctx.wit;

    env.apply_reset_and_staggered_release({bridge_tb::DOM_SRC, bridge_tb::DOM_DST, bridge_tb::DOM_CFG}, 4);
    env.dst_ack_delay = 1;
    env.bwd_ready_mask = 0xCCCCAAAAu;

    // Phase A: 2-phase (even number of beats so dst_req/dst_ack/rsp_req/rsp_ack return to 0 for ENV-004)
    const uint64_t kPhaseA = 12;
    for (uint64_t i = 0; i < kPhaseA; ++i) {
        env.fwd_tx_q.push_back({0x1000000000000000ULL + i * 0x101ULL, (i % 4) == 3});
        env.bwd_tx_q.push_back({0x2000000000000000ULL + i * 0x203ULL});
    }
    if (!env.wait_until_drained(2000)) {
        ctx.log.add("F03", "Phase A (2-phase) failed to drain before mode switch");
    }

    // Switch to 4-phase (ENV-004)
    env.switch_mode(true);
    if (env.dut.dst_req != 0 || env.dut.rsp_ack != 0) {
        ctx.log.add("F03", "spurious dst_req/rsp_ack during 2-phase -> 4-phase switch");
    }

    // Phase B: 4-phase RZ
    const uint64_t kPhaseB = 24;
    for (uint64_t i = 0; i < kPhaseB; ++i) {
        env.fwd_tx_q.push_back({0x3000000000000000ULL + i * 0x307ULL, (i % 3) == 2});
        env.bwd_tx_q.push_back({0x4000000000000000ULL + i * 0x409ULL});
    }
    if (!env.wait_until_drained(4000)) {
        ctx.log.add("F03", "Phase B (4-phase) failed to drain");
    }

    // Switch back to 2-phase (ENV-004)
    env.switch_mode(false);
    if (env.dut.dst_req != 0 || env.dut.rsp_ack != 0) {
        ctx.log.add("F03", "spurious dst_req/rsp_ack during 4-phase -> 2-phase switch");
    }

    // Phase C: 2-phase again
    const uint64_t kPhaseC = 12;
    for (uint64_t i = 0; i < kPhaseC; ++i) {
        env.fwd_tx_q.push_back({0x5000000000000000ULL + i * 0x50BULL, i == kPhaseC - 1});
        env.bwd_tx_q.push_back({0x6000000000000000ULL + i * 0x60DULL});
    }
    if (!env.wait_until_drained(2000)) {
        ctx.log.add("F03", "Phase C (2-phase after switch back) failed to drain");
    }
    env.wait_idle_32_cfg();

    const uint64_t total = kPhaseA + kPhaseB + kPhaseC;
    if (env.fwd_done != total) {
        ctx.log.add("F01", "mode switch fwd_done=" + std::to_string(env.fwd_done) + " expected=" + std::to_string(total));
    }
    if (env.bwd_done != total) {
        ctx.log.add("F02", "mode switch bwd_done=" + std::to_string(env.bwd_done) + " expected=" + std::to_string(total));
    }

    ctx.note("verified 2-phase -> 4-phase -> 2-phase switching across " + std::to_string(total) + " beats per direction");
}
