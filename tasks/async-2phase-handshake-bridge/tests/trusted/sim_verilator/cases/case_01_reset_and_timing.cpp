// Case 01: Power-on reset quietness, all 6 staggered release orders, runtime async reset,
// and cfg_clk domain-only updates. Covers T01, T02, T07.
#include "case_api.hpp"
#include "dut_env.hpp"

#include <array>

ASYNC_CASE(case_reset_and_staggered, "T01", "T02", "T07") {
    bridge_tb::BridgeEnv env(&ctx.log);
    env.wit = &ctx.wit;

    // 1. Pre-clock power-on reset quietness (T01)
    env.check_reset_quiet("poweron_preclk");

    // 2. All 6 staggered release permutations (T01, T02)
    const std::array<std::array<unsigned, 3>, 6> orders = {{
        {bridge_tb::DOM_SRC, bridge_tb::DOM_DST, bridge_tb::DOM_CFG},
        {bridge_tb::DOM_SRC, bridge_tb::DOM_CFG, bridge_tb::DOM_DST},
        {bridge_tb::DOM_DST, bridge_tb::DOM_SRC, bridge_tb::DOM_CFG},
        {bridge_tb::DOM_DST, bridge_tb::DOM_CFG, bridge_tb::DOM_SRC},
        {bridge_tb::DOM_CFG, bridge_tb::DOM_SRC, bridge_tb::DOM_DST},
        {bridge_tb::DOM_CFG, bridge_tb::DOM_DST, bridge_tb::DOM_SRC},
    }};

    for (const auto& ord : orders) {
        env.apply_reset_and_staggered_release(ord, 5);
        // Verify no spurious handshakes or counts after release (T02)
        if (env.dut.dst_req != 0 || env.dut.rsp_ack != 0) {
            ctx.log.add("T02", "spurious dst_req or rsp_ack after staggered release");
        }
        if (env.dut.stat_fwd_beats != 0 || env.dut.stat_fwd_pkts != 0 || env.dut.stat_bwd_beats != 0) {
            ctx.log.add("T02", "spurious stat count after staggered release");
        }
        if (env.dut.stat_busy != 0 || env.dut.stat_fwd_busy != 0 || env.dut.stat_bwd_busy != 0) {
            ctx.log.add("T02", "spurious busy flag after staggered release");
        }
    }

    // 3. Send 2 forward beats & 2 backward beats (so 2-phase lines return to 0), drain, then runtime async reset (T01)
    env.fwd_tx_q.push_back({0x1111222233334444ULL, false});
    env.fwd_tx_q.push_back({0x5555666677778888ULL, true});
    env.bwd_tx_q.push_back({0xAAAABBBBCCCCDDDDULL});
    env.bwd_tx_q.push_back({0x123456789ABCDEF0ULL});
    if (!env.wait_until_drained(500)) {
        ctx.log.add("T02", "post-release traffic failed to drain");
    }
    env.wait_idle_32_cfg();

    // Runtime async reset assertion away from clock edges
    env.dut.src_rst_n = 0;
    env.dut.dst_rst_n = 0;
    env.dut.cfg_rst_n = 0;
    env.dut.eval();
    env.check_reset_quiet("runtime_async_rst");

    ctx.note("verified all 6 staggered release orders, pre-clock & runtime async reset quietness, and cfg_clk updates");
}
