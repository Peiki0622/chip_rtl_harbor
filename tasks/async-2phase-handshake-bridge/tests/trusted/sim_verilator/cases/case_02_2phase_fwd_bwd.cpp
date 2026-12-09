// Case 02: 2-phase NRZ full-duplex forward & backward traffic with backpressure,
// frequency skew/jitter, and mixed packet boundaries. Covers T03, T04, T06, F01, F02.
#include "case_api.hpp"
#include "dut_env.hpp"

#include <cstdint>

ASYNC_CASE(case_2phase_full_duplex, "T03", "T04", "T06", "F01", "F02") {
    // Use skewed asynchronous clocks with bounded jitter
    bridge_tb::BridgeEnv env(&ctx.log, {{
        {3700, 100, 200},
        {5900, 450, 300},
        {8300, 900, 250},
    }});
    env.wit = &ctx.wit;

    env.apply_reset_and_staggered_release({bridge_tb::DOM_DST, bridge_tb::DOM_CFG, bridge_tb::DOM_SRC}, 4);
    env.dst_ack_delay = 2;
    env.bwd_ready_mask = 0x55AA33CCu;  // periodic backpressure to stress T03 hold

    const uint64_t kBeats = 48;
    for (uint64_t i = 0; i < kBeats; ++i) {
        const uint64_t fdata = (0xA500000000000001ULL * (i + 1)) ^ (i << 12);
        const bool flast = ((i % 5) == 4) || (i == kBeats - 1);
        env.fwd_tx_q.push_back({fdata, flast});

        const uint64_t bdata = (0x5A00000000000003ULL * (i + 1)) ^ (i << 8);
        env.bwd_tx_q.push_back({bdata});
    }

    if (!env.wait_until_drained(4000)) {
        ctx.log.add("F01", "2-phase full-duplex traffic timed out before draining");
    }
    env.wait_idle_32_cfg();

    if (env.fwd_done != kBeats) {
        ctx.log.add("F01", "fwd_done=" + std::to_string(env.fwd_done) + " expected=" + std::to_string(kBeats));
    }
    if (env.bwd_done != kBeats) {
        ctx.log.add("F02", "bwd_done=" + std::to_string(env.bwd_done) + " expected=" + std::to_string(kBeats));
    }

    ctx.note("2-phase full-duplex: " + std::to_string(env.fwd_done) + " fwd beats, " +
             std::to_string(env.bwd_done) + " bwd beats verified with skew/jitter & backpressure");
}
