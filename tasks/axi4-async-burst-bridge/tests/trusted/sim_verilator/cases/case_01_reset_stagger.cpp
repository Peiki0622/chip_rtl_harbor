// Reset immediate quiet, runtime async re-assertion, and all 6 staggered release permutations (T01, T02).
#include "dut_env.hpp"

using namespace bridge_tb;

ASYNC_CASE(case_reset_quiet_and_reassert, "T01", "T02") {
    DutEnv env(ctx, DutEnv::default_clocks(), 0x1001ULL);

    // 1. Before any rising clock edge: all 3 domains in reset must have strictly 0 outputs
    env.check_domain_all_zero(DOM_S,   "poweron_pre_edge");
    env.check_domain_all_zero(DOM_M,   "poweron_pre_edge");
    env.check_domain_all_zero(DOM_CFG, "poweron_pre_edge");

    // Release all 3 resets BEFORE first rising edge: must remain 0 until first local rising edge (T01)
    env.set_reset(DOM_S, true);
    env.set_reset(DOM_M, true);
    env.set_reset(DOM_CFG, true);
    env.check_domain_all_zero(DOM_S,   "release_before_first_edge");
    env.check_domain_all_zero(DOM_M,   "release_before_first_edge");
    env.check_domain_all_zero(DOM_CFG, "release_before_first_edge");

    // Re-assert reset cleanly and run normal reset_and_release
    if (!env.reset_and_release()) {
        ctx.log.add("T02", "bridge did not converge ready after initial reset");
        return;
    }

    // 2. Drive live traffic (write with SLVERR + 4-beat read) so counters & internal state become non-zero
    env.enqueue_write_auto(1ULL, 0x0020ULL, 3U, 1U, BURST_INCR, WrOrder::AW_FIRST, WrSlaveRecipe{RESP_SLVERR, 1U}, 0xAA00ULL);
    env.enqueue_read(ArBeat{2ULL & ID_MASK, 0x0040ULL & ADDR_MASK, 3U, 1U, BURST_INCR}, RdSlaveRecipe{{}, 0xBB00ULL, 1U});
    if (!env.drain_all(400U)) return;

    if (async_tb::get_bits(env.dut->stat_wr_cnt, 0, 16) != 1ULL ||
        async_tb::get_bits(env.dut->stat_rd_cnt, 0, 16) != 1ULL ||
        async_tb::get_bits(env.dut->stat_err_cnt, 0, 16) != 1ULL) {
        ctx.log.add("T02", "pre-reassert traffic did not populate telemetry counters");
    }

    // Wait a few extra cfg cycles to guarantee clean idle boundary per ENV-004
    env.eng.step_domain_cycles(DOM_CFG, 6U);

    // 3. Runtime single-domain async reset assertions (cfg_rst_n, s_rst_n, m_rst_n) at idle boundary
    const std::array<unsigned, 3> single_doms = {DOM_CFG, DOM_S, DOM_M};
    for (unsigned d : single_doms) {
        env.allow_master_drive = false;
        env.allow_slave_drive  = false;
        env.set_reset(d, false); // checks immediate quiet in set_reset()
        env.eng.step_domain_cycles(d, 3U);
        env.check_domain_all_zero(d, "runtime_single_dom_hold");
        env.set_reset(d, true);  // checks pre-first-edge quiet in set_reset()
        // Wait for link resync and verify ready convergence + zero spurious activity (F17)
        const bool ok_ready = env.wait_until([&]() {
            return env.all_domains_released_and_active() &&
                   async_tb::get_bits(env.dut->s_awready, 0, 1) == 1ULL &&
                   async_tb::get_bits(env.dut->s_arready, 0, 1) == 1ULL;
        }, DOM_CFG, 64U);
        if (!ok_ready) {
            ctx.log.add("T02", "bridge failed to recover ready after single-domain reset dom=" + std::to_string(d));
            return;
        }
        env.allow_master_drive = true;
        env.allow_slave_drive  = true;

        // Confirm traffic flows cleanly after single-domain reset recovery
        env.enqueue_write_auto(d, (0x100ULL + d * 16ULL) & ADDR_MASK, 1U, 1U, BURST_INCR, WrOrder::SAME_CYCLE);
        env.enqueue_read(ArBeat{(d + 1U) & ID_MASK, (0x200ULL + d * 16ULL) & ADDR_MASK, 1U, 1U, BURST_FIXED});
        if (!env.drain_all(400U)) return;
        env.eng.step_domain_cycles(DOM_CFG, 4U);
    }

    // 4. Simultaneous 3-domain runtime async reset + clean recovery
    if (!env.reset_and_release({DOM_S, DOM_M, DOM_CFG}, {0U, 0U, 0U}, 4U)) {
        ctx.log.add("T02", "failed to recover after simultaneous 3-domain reset");
        return;
    }
    if (async_tb::get_bits(env.dut->stat_wr_cnt, 0, 16) != 0ULL ||
        async_tb::get_bits(env.dut->stat_rd_cnt, 0, 16) != 0ULL ||
        async_tb::get_bits(env.dut->stat_err_cnt, 0, 16) != 0ULL) {
        ctx.log.add("T01", "counters not zero after 3-domain reset");
    }
    env.enqueue_write_auto(0ULL, 0x0080ULL, 2U, 1U, BURST_INCR, WrOrder::W_FIRST);
    env.enqueue_read(ArBeat{1ULL & ID_MASK, 0x00C0ULL & ADDR_MASK, 2U, 1U, BURST_INCR});
    env.drain_all(400U);

    ctx.note("verified pre-edge quiet, single-domain & 3-domain async re-assertion and recovery");
}

ASYNC_CASE(case_staggered_release_all_orders, "T01", "T02") {
    const std::array<std::array<unsigned, 3>, 6> perms = {{
        {DOM_S, DOM_M, DOM_CFG},
        {DOM_S, DOM_CFG, DOM_M},
        {DOM_M, DOM_S, DOM_CFG},
        {DOM_M, DOM_CFG, DOM_S},
        {DOM_CFG, DOM_S, DOM_M},
        {DOM_CFG, DOM_M, DOM_S},
    }};
    const std::array<std::array<async_tb::ClockSpec, 3>, 3> clk_sets = {{
        {async_tb::ClockSpec{4000ULL, 300ULL, 0ULL}, async_tb::ClockSpec{5700ULL, 900ULL, 0ULL}, async_tb::ClockSpec{8300ULL, 1500ULL, 0ULL}},
        {async_tb::ClockSpec{2500ULL, 100ULL, 0ULL}, async_tb::ClockSpec{9700ULL, 700ULL, 0ULL}, async_tb::ClockSpec{5300ULL, 1100ULL, 0ULL}},
        {async_tb::ClockSpec{9300ULL, 400ULL, 0ULL}, async_tb::ClockSpec{2700ULL, 200ULL, 0ULL}, async_tb::ClockSpec{3100ULL, 600ULL, 0ULL}},
    }};

    for (size_t p = 0; p < perms.size(); ++p) {
        DutEnv env(ctx, clk_sets[p % clk_sets.size()], 0x2000ULL + p);
        const std::array<unsigned, 3> gaps = {0U, static_cast<unsigned>(4U + p), static_cast<unsigned>(5U + p)};
        if (!env.reset_and_release(perms[p], gaps, 3U)) {
            ctx.log.add("T02", "staggered release perm " + std::to_string(p) + " did not converge ready");
            continue;
        }
        // Verify zero counts & idle after staggered release
        env.eng.step_domain_cycles(DOM_CFG, 8U);
        if (async_tb::get_bits(env.dut->stat_wr_cnt, 0, 16) != 0ULL ||
            async_tb::get_bits(env.dut->stat_rd_cnt, 0, 16) != 0ULL ||
            async_tb::get_bits(env.dut->stat_err_cnt, 0, 16) != 0ULL ||
            async_tb::get_bits(env.dut->stat_busy, 0, 1) != 0ULL ||
            async_tb::get_bits(env.dut->stat_quiesced, 0, 1) != 0ULL) {
            ctx.log.add("T02", "non-idle or non-zero telemetry immediately after staggered release perm " + std::to_string(p));
        }

        // Run a 3-beat write + 3-beat read after each permutation
        env.enqueue_write_auto(p & ID_MASK, (0x100ULL + p * 32ULL) & ADDR_MASK, 2U, 1U, BURST_INCR, WrOrder::AW_FIRST);
        env.enqueue_read(ArBeat{(p + 1U) & ID_MASK, (0x200ULL + p * 32ULL) & ADDR_MASK, 2U, 1U, BURST_INCR});
        env.drain_all(500U);
    }

    // Test F17 / ENV-004: cfg_quiesce_req asserted while s_rst_n & m_rst_n are still in reset (after cfg_rst_n releases)
    {
        DutEnv env(ctx, DutEnv::default_clocks(), 0x20FFULL);
        env.allow_master_drive = false;
        env.allow_slave_drive  = false;
        env.set_reset(DOM_S, false);
        env.set_reset(DOM_M, false);
        env.set_reset(DOM_CFG, false);
        env.eng.step_domain_cycles(DOM_CFG, 3U);

        // Release cfg_rst_n first, assert cfg_quiesce_req=1 synchronously
        env.set_reset(DOM_CFG, true);
        env.eng.step_domain_cycles(DOM_CFG, 2U);
        env.set_quiesce_req(true);
        env.eng.step_domain_cycles(DOM_CFG, 4U);

        // Release s_rst_n then m_rst_n while cfg_quiesce_req stays 1
        env.set_reset(DOM_S, true);
        env.eng.step_domain_cycles(DOM_S, 6U);
        env.set_reset(DOM_M, true);

        const bool q_ok = env.wait_until([&]() {
            return env.all_domains_released_and_active() &&
                   async_tb::get_bits(env.dut->stat_quiesced, 0, 1) == 1ULL;
        }, DOM_CFG, 64U);
        if (!q_ok) {
            ctx.log.add("T02", "stat_quiesced failed to assert when cfg_quiesce_req held across staggered release");
        }
        // Deassert cfg_quiesce_req and verify seamless recovery
        env.set_quiesce_req(false);
        const bool rec_ok = env.wait_until([&]() {
            return async_tb::get_bits(env.dut->stat_quiesced, 0, 1) == 0ULL &&
                   async_tb::get_bits(env.dut->s_awready, 0, 1) == 1ULL &&
                   async_tb::get_bits(env.dut->s_arready, 0, 1) == 1ULL;
        }, DOM_CFG, 48U);
        if (!rec_ok) {
            ctx.log.add("T02", "bridge failed to recover ready after staggered release + quiesce deassert");
        }
        env.allow_master_drive = true;
        env.allow_slave_drive  = true;
        env.enqueue_write_auto(0ULL, 0x0044ULL, 1U);
        env.enqueue_read(ArBeat{0ULL, 0x0088ULL, 1U, 1U, BURST_INCR});
        env.drain_all(400U);
    }

    ctx.note("verified all 6 staggered release permutations + quiesce-across-staggered-release");
}
