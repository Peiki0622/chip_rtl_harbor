// Quiesce address blocking (F09 + W-first exception), inflight drain (F10), quiesced status (F11),
// cancel & seamless resume (F12), and busy/quiesced exclusivity (T07).
#include "dut_env.hpp"

using namespace bridge_tb;

ASYNC_CASE(case_quiesce_drain_and_resume, "F09", "F10", "F11", "F12", "T07") {
    DutEnv env(ctx, DutEnv::default_clocks(), 0x7001ULL);
    if (!env.reset_and_release()) {
        ctx.log.add("F09", "bridge failed initial ready convergence");
        return;
    }

    // ========================================================================
    // Scenario 1: Idle quiesce, attempt blocked requests, then resume (F09, F11, F12)
    // ========================================================================
    {
        env.set_quiesce_req(true);
        // Step 1 cfg_clk so cfg_quiesce_req=1 is driven and sampled on cfg_clk rising edge
        env.eng.step_domain_cycles(DOM_CFG, 2U);
        const uint64_t qreq_s_start = env.eng.rises[DOM_S];

        // F09: s_awready & s_arready MUST drop within 16 s_clk rising edges
        const bool closed = env.wait_until([&]() {
            return async_tb::get_bits(env.dut->s_awready, 0, 1) == 0ULL &&
                   async_tb::get_bits(env.dut->s_arready, 0, 1) == 0ULL;
        }, DOM_S, 16U);
        if (!closed) {
            ctx.log.add("F09", "idle quiesce: s_awready/s_arready did not drop within 16 s_clk cycles");
        }
        const uint64_t closed_cfg_start = env.eng.rises[DOM_CFG];

        // F11: stat_quiesced MUST rise within 32 cfg_clk rising edges
        const bool quiesced = env.wait_until([&]() {
            return async_tb::get_bits(env.dut->stat_quiesced, 0, 1) == 1ULL;
        }, DOM_CFG, 32U);
        if (!quiesced) {
            ctx.log.add("F11", "idle quiesce: stat_quiesced did not assert within 32 cfg_clk cycles (s_delta=" +
                               std::to_string(env.eng.rises[DOM_S] - qreq_s_start) +
                               ", cfg_delta=" + std::to_string(env.eng.rises[DOM_CFG] - closed_cfg_start) + ")");
        }

        // While cfg_quiesce_req stays 1, attempt to present new AW and AR requests: MUST NOT be accepted,
        // and stat_quiesced MUST stay 1!
        const uint64_t aw_before = env.total_s_aw_fires;
        const uint64_t ar_before = env.total_s_ar_fires;
        env.enqueue_write_auto(0ULL, 0x0100ULL, 1U, 1U, BURST_INCR, WrOrder::AW_FIRST);
        env.enqueue_read(ArBeat{1ULL & ID_MASK, 0x0200ULL & ADDR_MASK, 1U, 1U, BURST_INCR});

        for (unsigned k = 0; k < 12U; ++k) {
            env.eng.step_domain_cycles(DOM_CFG, 1U);
            if (async_tb::get_bits(env.dut->stat_quiesced, 0, 1) != 1ULL) {
                ctx.log.add("F11", "stat_quiesced dropped while cfg_quiesce_req remained high");
            }
            if (env.total_s_aw_fires != aw_before || env.total_s_ar_fires != ar_before) {
                ctx.log.add("F09", "bridge accepted new AW/AR while quiesced!");
            }
        }

        // F12: Drop cfg_quiesce_req -> stat_quiesced MUST fall within 16 cfg_clk cycles,
        // and pending AW/AR requests MUST be accepted and complete cleanly!
        env.set_quiesce_req(false);
        env.eng.step_domain_cycles(DOM_CFG, 2U);
        const bool q_fell = env.wait_until([&]() {
            return async_tb::get_bits(env.dut->stat_quiesced, 0, 1) == 0ULL;
        }, DOM_CFG, 16U);
        if (!q_fell) {
            ctx.log.add("F12", "stat_quiesced did not fall within 16 cfg_clk cycles after cfg_quiesce_req deassert");
        }
        if (!env.drain_all(600U)) return;
        if (env.total_s_aw_fires != aw_before + 1ULL || env.total_s_ar_fires != ar_before + 1ULL) {
            ctx.log.add("F12", "pending AW/AR not accepted after quiesce deassert");
        }
    }

    // ========================================================================
    // Scenario 2: Active multi-beat writes (mid-burst W!) & reads during quiesce (F09, F10, F11, F12)
    // ========================================================================
    {
        // Hold downstream B/R acceptance slowly so transactions stay in flight while quiesce asserts
        env.pol_m_wready  = ReadyPolicy{ReadyMode::PERIODIC, 6U, 2U, 33U, 8U, 0U, 0ULL};
        env.pol_s_bready  = ReadyPolicy{ReadyMode::ALWAYS_LOW, 1U, 0U, 0U, 0U, 0U, 0ULL};
        env.pol_s_rready  = ReadyPolicy{ReadyMode::ALWAYS_LOW, 1U, 0U, 0U, 0U, 0U, 0ULL};

        // Enqueue 4 multi-beat writes (8 beats each, beat_gap=1 so W is mid-burst when quiesce arrives!)
        // and 4 multi-beat reads (4 beats each)
        for (unsigned i = 0; i < 4U; ++i) {
            env.enqueue_write_auto(i & ID_MASK, (0x0400ULL + i * 32ULL) & ADDR_MASK, 7U, 1U, BURST_INCR,
                                   WrOrder::AW_FIRST, WrSlaveRecipe{RESP_OKAY, 2U}, 0x20000ULL + i * 256ULL, 0U, 0U, 1U);
            env.enqueue_read(ArBeat{i & ID_MASK, (0x0800ULL + i * 32ULL) & ADDR_MASK, 3U, 1U, BURST_INCR},
                             RdSlaveRecipe{{}, 0x30000ULL + i * 256ULL, 2U}, 0U);
        }

        // Wait until at least 2 AW and 2 AR have fired (while W beats are still mid-stream and B/R held back!)
        env.wait_until([&]() {
            return env.wr_inflight_sb() >= 2ULL && env.rd_inflight_sb() >= 2ULL;
        }, DOM_S, 60U);

        // Assert quiesce while active transactions + remaining queued AW/AR exist!
        env.set_quiesce_req(true);
        env.eng.step_domain_cycles(DOM_CFG, 2U);

        // F09: address channels must close within 16 s_clk cycles
        const bool closed = env.wait_until([&]() {
            return async_tb::get_bits(env.dut->s_awready, 0, 1) == 0ULL &&
                   async_tb::get_bits(env.dut->s_arready, 0, 1) == 0ULL;
        }, DOM_S, 16U);
        if (!closed) {
            ctx.log.add("F09", "active quiesce: s_awready/s_arready did not close within 16 s_clk cycles");
        }
        const uint64_t accepted_aw_at_close = env.total_s_aw_fires;
        const uint64_t accepted_ar_at_close = env.total_s_ar_fires;
        const uint64_t w_fires_at_close     = env.total_s_w_fires;

        // While inflight > 0 (s_bready=0, s_rready=0), stat_quiesced MUST remain 0, AND remaining W beats
        // for already-accepted AWs MUST keep progressing (F10)!
        env.pol_m_wready = ReadyPolicy{};
        for (unsigned k = 0; k < 15U; ++k) {
            env.eng.step_domain_cycles(DOM_CFG, 1U);
            if (env.total_s_aw_fires != accepted_aw_at_close || env.total_s_ar_fires != accepted_ar_at_close) {
                ctx.log.add("F09", "new AW/AR accepted after address channels closed during active quiesce");
            }
            if (async_tb::get_bits(env.dut->stat_quiesced, 0, 1) != 0ULL) {
                ctx.log.add("F11", "stat_quiesced asserted prematurely while inflight transactions still pending");
            }
        }
        if (env.total_s_w_fires <= w_fires_at_close) {
            ctx.log.add("F10", "remaining W beats of accepted writes did not continue draining during quiesce");
        }

        // Now allow B responses ONLY (keep R frozen): stat_quiesced MUST STILL stay 0 because reads are inflight!
        env.pol_s_bready = ReadyPolicy{};
        env.wait_until([&]() { return env.wr_inflight_sb() == 0ULL; }, DOM_S, 400U);
        env.eng.step_domain_cycles(DOM_CFG, 10U);
        if (async_tb::get_bits(env.dut->stat_quiesced, 0, 1) != 0ULL) {
            ctx.log.add("F11", "stat_quiesced asserted while read transactions were still inflight");
        }

        // Now allow R responses to drain -> inflight becomes 0 -> stat_quiesced MUST assert within 32 cfg_clk cycles!
        env.pol_s_rready = ReadyPolicy{};
        const bool drained_inflight = env.wait_until([&]() {
            return env.wr_inflight_sb() == 0ULL && env.rd_inflight_sb() == 0ULL;
        }, DOM_S, 400U);
        if (!drained_inflight) {
            ctx.log.add("F10", "inflight transactions did not drain during quiesce");
        }
        const bool q_asserted = env.wait_until([&]() {
            return async_tb::get_bits(env.dut->stat_quiesced, 0, 1) == 1ULL;
        }, DOM_CFG, 32U);
        if (!q_asserted) {
            ctx.log.add("F11", "stat_quiesced did not assert within 32 cfg_clk cycles after all inflight drained");
        }
        if (async_tb::get_bits(env.dut->stat_busy, 0, 1) != 0ULL) {
            ctx.log.add("T07", "stat_busy still high when stat_quiesced asserted");
        }

        // Release quiesce -> remaining queued AW/AR must resume and complete cleanly (F12)
        env.set_quiesce_req(false);
        env.eng.step_domain_cycles(DOM_CFG, 2U);
        if (!env.wait_until([&]() { return async_tb::get_bits(env.dut->stat_quiesced, 0, 1) == 0ULL; }, DOM_CFG, 16U)) {
            ctx.log.add("F12", "stat_quiesced did not clear within 16 cfg_clk cycles after active quiesce release");
        }
        if (!env.drain_all(1000U)) return;
    }

    // ========================================================================
    // Scenario 3: F09 Exception - W-first write already started when quiesce arrives
    // ========================================================================
    {
        env.set_all_ready_high();
        // Enqueue a 4-beat W_FIRST write where AW waits 12 s_clk cycles after W beat 0 (<= 16 per ENV-006)
        env.enqueue_write_auto(2ULL & ID_MASK, 0x0C00ULL & ADDR_MASK, 3U, 1U, BURST_INCR,
                               WrOrder::W_FIRST, WrSlaveRecipe{RESP_OKAY, 1U}, 0x44000ULL, 0U, 12U, 1U);
        // Wait until W beat 0 has fired (so W is ahead of AW!)
        const uint64_t w_start = env.total_s_w_fires;
        const uint64_t aw_before_wfirst = env.total_s_aw_fires;
        env.wait_until([&]() { return env.total_s_w_fires > w_start; }, DOM_S, 40U);

        // Immediately assert cfg_quiesce_req=1 BEFORE AW arrives, and observe s_arready closing before AW fires!
        bool saw_ar_closed_before_aw = false;
        env.user_pre_edge = [&](unsigned dom, bool rising) {
            if (rising && dom == DOM_S && env.total_s_aw_fires == aw_before_wfirst &&
                async_tb::get_bits(env.dut->s_arready, 0, 1) == 0ULL) {
                saw_ar_closed_before_aw = true;
            }
        };
        env.set_quiesce_req(true);
        // The matching AW MUST STILL be accepted (F09 exception), the burst MUST drain (F10),
        // and then stat_quiesced MUST assert (F11)!
        const bool q_done = env.wait_until([&]() {
            return env.wr_inflight_sb() == 0ULL && async_tb::get_bits(env.dut->stat_quiesced, 0, 1) == 1ULL;
        }, DOM_CFG, 200U);
        env.user_pre_edge = nullptr;
        if (!q_done) {
            ctx.log.add("F09", "W-first write exception during quiesce deadlocked or failed to reach stat_quiesced");
        }
        if (!saw_ar_closed_before_aw) {
            ctx.log.add("F09", "W-first quiesce exception test vacuous: s_arready did not close before matching AW fired");
        }
        env.set_quiesce_req(false);
        if (!env.wait_until([&]() { return async_tb::get_bits(env.dut->stat_quiesced, 0, 1) == 0ULL; }, DOM_CFG, 20U)) {
            ctx.log.add("F12", "stat_quiesced failed to clear after W-first quiesce");
        }
        if (!env.drain_all(400U)) return;
    }

    // ========================================================================
    // Scenario 4: Short 1-cycle cfg_quiesce_req cancel before drain + repeated quiesce epochs
    // ========================================================================
    {
        env.pol_s_bready = ReadyPolicy{ReadyMode::PERIODIC, 5U, 2U, 40U, 8U, 0U, 0ULL};
        for (unsigned i = 0; i < 4U; ++i) {
            env.enqueue_write_auto(i & ID_MASK, (0x0E00ULL + i * 16ULL) & ADDR_MASK, 3U);
            env.enqueue_read(ArBeat{i & ID_MASK, (0x0F00ULL + i * 16ULL) & ADDR_MASK, 3U, 1U, BURST_INCR});
        }
        env.eng.step_domain_cycles(DOM_S, 4U);
        // Pulse cfg_quiesce_req for exactly 1 cfg_clk cycle (ENV-005); cancelled before drain => stat_quiesced MUST stay 0 (F12)
        bool saw_spurious_quiesced = false;
        env.user_pre_edge = [&](unsigned dom, bool rising) {
            if (rising && dom == DOM_CFG && async_tb::get_bits(env.dut->stat_quiesced, 0, 1) != 0ULL) {
                saw_spurious_quiesced = true;
            }
        };
        env.set_quiesce_req(true);
        env.eng.step_domain_cycles(DOM_CFG, 1U);
        env.set_quiesce_req(false);
        env.pol_s_bready = ReadyPolicy{};
        if (!env.drain_all(800U)) {
            env.user_pre_edge = nullptr;
            return;
        }
        env.user_pre_edge = nullptr;
        if (saw_spurious_quiesced) {
            ctx.log.add("F12", "stat_quiesced asserted despite 1-cycle cfg_quiesce_req cancelled before drain");
        }

        // 3 consecutive rapid quiesce/resume cycles to exercise Gray-code epoch wrap
        for (unsigned cyc = 0; cyc < 3U; ++cyc) {
            env.set_quiesce_req(true);
            if (!env.wait_until([&]() { return async_tb::get_bits(env.dut->stat_quiesced, 0, 1) == 1ULL; }, DOM_CFG, 40U)) {
                ctx.log.add("F11", "repeated quiesce cycle " + std::to_string(cyc) + " failed to assert stat_quiesced");
            }
            env.set_quiesce_req(false);
            if (!env.wait_until([&]() {
                return async_tb::get_bits(env.dut->stat_quiesced, 0, 1) == 0ULL &&
                       async_tb::get_bits(env.dut->s_awready, 0, 1) == 1ULL &&
                       async_tb::get_bits(env.dut->s_arready, 0, 1) == 1ULL;
            }, DOM_CFG, 40U)) {
                ctx.log.add("F12", "repeated quiesce cycle " + std::to_string(cyc) + " failed to resume");
            }
            env.enqueue_write_auto(cyc & ID_MASK, (0x0120ULL + cyc * 8ULL) & ADDR_MASK, 1U);
            env.enqueue_read(ArBeat{cyc & ID_MASK, (0x0220ULL + cyc * 8ULL) & ADDR_MASK, 1U, 1U, BURST_INCR});
            if (!env.drain_all(400U)) return;
        }
    }

    ctx.note("verified idle/active/W-first/1-cycle-cancel/repeated quiesce-drain-resume cycles");
}
