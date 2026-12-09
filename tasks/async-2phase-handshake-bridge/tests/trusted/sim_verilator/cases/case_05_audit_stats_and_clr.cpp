// Case 05: Forward/backward audit counters, synchronous priority clear (cfg_stat_clr),
// and busy flags. Covers T07, F06, F07, F08, F09.
#include "case_api.hpp"
#include "dut_env.hpp"

#include <cstdint>

ASYNC_CASE(case_audit_stats_and_clr, "T07", "F06", "F07", "F08", "F09") {
    bridge_tb::BridgeEnv env(&ctx.log);
    env.wit = &ctx.wit;
    env.apply_reset_and_staggered_release({bridge_tb::DOM_CFG, bridge_tb::DOM_SRC, bridge_tb::DOM_DST}, 4);

    // Interval 1: 20 forward beats (5 packets), 14 backward beats
    const uint64_t kFwd1 = 20;
    const uint64_t kPkts1 = 5;
    const uint64_t kBwd1 = 14;
    for (uint64_t i = 0; i < kFwd1; ++i) {
        env.fwd_tx_q.push_back({0x0101010101010101ULL * (i + 1), (i % 4) == 3});
    }
    for (uint64_t i = 0; i < kBwd1; ++i) {
        env.bwd_tx_q.push_back({0x0202020202020202ULL * (i + 1)});
    }
    if (!env.wait_until_drained(2000)) {
        ctx.log.add("F06", "Interval 1 failed to drain");
    }
    env.wait_idle_32_cfg();

    if (env.dut.stat_fwd_beats != kFwd1) {
        ctx.log.add("F06", "Interval 1 stat_fwd_beats=" + std::to_string(env.dut.stat_fwd_beats) +
                               " expected=" + std::to_string(kFwd1));
    }
    if (env.dut.stat_fwd_pkts != kPkts1) {
        ctx.log.add("F06", "Interval 1 stat_fwd_pkts=" + std::to_string(env.dut.stat_fwd_pkts) +
                               " expected=" + std::to_string(kPkts1));
    }
    if (env.dut.stat_bwd_beats != kBwd1) {
        ctx.log.add("F07", "Interval 1 stat_bwd_beats=" + std::to_string(env.dut.stat_bwd_beats) +
                               " expected=" + std::to_string(kBwd1));
    }
    if (env.dut.stat_busy != 0 || env.dut.stat_fwd_busy != 0 || env.dut.stat_bwd_busy != 0) {
        ctx.log.add("F09", "Interval 1 busy flags not 0 after 32 quiet cfg cycles");
    }

    // Interval 2: Synchronous priority clear during active traffic (F08)
    const uint64_t kFwd2 = 16;
    const uint64_t kPkts2 = 4;
    const uint64_t kBwd2 = 12;
    for (uint64_t i = 0; i < kFwd2; ++i) {
        env.fwd_tx_q.push_back({0x0303030303030303ULL * (i + 1), (i % 4) == 3});
    }
    for (uint64_t i = 0; i < kBwd2; ++i) {
        env.bwd_tx_q.push_back({0x0404040404040404ULL * (i + 1)});
    }
    // Let a few beats get in flight, then pulse cfg_stat_clr
    env.eng.step_domain_cycles(bridge_tb::DOM_CFG, 6);
    env.pulse_stat_clr();

    // Immediately after cfg_stat_clr posedge, all 3 counters MUST read 0 (F08)
    if (env.dut.stat_fwd_beats != 0 || env.dut.stat_fwd_pkts != 0 || env.dut.stat_bwd_beats != 0) {
        ctx.log.add("F08", "counters not 0 immediately after cfg_stat_clr posedge: fwd_beats=" +
                               std::to_string(env.dut.stat_fwd_beats) + " fwd_pkts=" +
                               std::to_string(env.dut.stat_fwd_pkts) + " bwd_beats=" +
                               std::to_string(env.dut.stat_bwd_beats));
    }

    // Drain remaining Interval 2 traffic: no beats may be lost (F08)
    if (!env.wait_until_drained(2000)) {
        ctx.log.add("F08", "Interval 2 traffic failed to drain after mid-flight cfg_stat_clr");
    }
    env.wait_idle_32_cfg();

    if (env.fwd_done != kFwd1 + kFwd2) {
        ctx.log.add("F08", "mid-flight cfg_stat_clr lost forward beats: done=" +
                               std::to_string(env.fwd_done) + " exp=" + std::to_string(kFwd1 + kFwd2));
    }
    if (env.bwd_done != kBwd1 + kBwd2) {
        ctx.log.add("F08", "mid-flight cfg_stat_clr lost backward beats: done=" +
                               std::to_string(env.bwd_done) + " exp=" + std::to_string(kBwd1 + kBwd2));
    }
    if (env.dut.stat_fwd_beats > kFwd2 || env.dut.stat_fwd_pkts > kPkts2 || env.dut.stat_bwd_beats > kBwd2) {
        ctx.log.add("F08", "post-clear counters exceeded Interval 2 totals");
    }

    // Interval 3: Clean clear when idle, then verify exact count of fresh interval
    env.pulse_stat_clr();
    if (env.dut.stat_fwd_beats != 0 || env.dut.stat_fwd_pkts != 0 || env.dut.stat_bwd_beats != 0) {
        ctx.log.add("F08", "idle cfg_stat_clr did not zero all counters");
    }

    const uint64_t kFwd3 = 10;
    const uint64_t kPkts3 = 2;
    const uint64_t kBwd3 = 8;
    for (uint64_t i = 0; i < kFwd3; ++i) {
        env.fwd_tx_q.push_back({0x0505050505050505ULL * (i + 1), (i == 4 || i == 9)});
    }
    for (uint64_t i = 0; i < kBwd3; ++i) {
        env.bwd_tx_q.push_back({0x0606060606060606ULL * (i + 1)});
    }
    if (!env.wait_until_drained(2000)) {
        ctx.log.add("F06", "Interval 3 failed to drain");
    }
    env.wait_idle_32_cfg();

    if (env.dut.stat_fwd_beats != kFwd3 || env.dut.stat_fwd_pkts != kPkts3) {
        ctx.log.add("F06", "Interval 3 fwd stats mismatch: beats=" + std::to_string(env.dut.stat_fwd_beats) +
                               " pkts=" + std::to_string(env.dut.stat_fwd_pkts));
    }
    if (env.dut.stat_bwd_beats != kBwd3) {
        ctx.log.add("F07", "Interval 3 bwd stats mismatch: beats=" + std::to_string(env.dut.stat_bwd_beats));
    }

    ctx.note("verified exact audit counts, mid-flight & idle cfg_stat_clr priority, and busy flags");
}
