// Telemetry single-cycle pulses, busy convergence, error response semantics,
// synchronous clear priority, and 16-bit counter saturation (T07, F13, F14, F15, F16).
#include "dut_env.hpp"

using namespace bridge_tb;

ASYNC_CASE(case_telemetry_pulses_and_clear, "T07", "F13", "F14", "F16") {
    DutEnv env(ctx, DutEnv::default_clocks(), 0x8001ULL);
    if (!env.reset_and_release()) {
        ctx.log.add("T07", "bridge failed initial ready convergence");
        return;
    }

    // ------------------------------------------------------------------------
    // Part 1: Pure OKAY writes & reads -> exact wr/rd pulses, 0 error pulses (F13, F14, T07)
    // ------------------------------------------------------------------------
    for (unsigned i = 0; i < 4U; ++i) {
        env.enqueue_write_auto(i & ID_MASK, (0x100ULL + i * 16ULL) & ADDR_MASK, static_cast<uint8_t>(i * 2U),
                               1U, BURST_INCR, WrOrder::SAME_CYCLE, WrSlaveRecipe{RESP_OKAY, 1U});
        env.enqueue_read(ArBeat{i & ID_MASK, (0x200ULL + i * 16ULL) & ADDR_MASK, static_cast<uint8_t>(i * 2U), 1U, BURST_INCR},
                         RdSlaveRecipe{{}, 0x1000ULL + i * 64ULL, 1U});
    }
    if (!env.drain_all(800U)) return;

    if (env.obs_wr_pulses != 4ULL || env.obs_rd_pulses != 4ULL || env.obs_err_pulses != 0ULL) {
        ctx.log.add("F13", "OKAY-only phase pulse mismatch: wr=" + std::to_string(env.obs_wr_pulses) +
                           " rd=" + std::to_string(env.obs_rd_pulses) + " err=" + std::to_string(env.obs_err_pulses));
    }
    if (async_tb::get_bits(env.dut->stat_wr_cnt, 0, 16) != 4ULL ||
        async_tb::get_bits(env.dut->stat_rd_cnt, 0, 16) != 4ULL ||
        async_tb::get_bits(env.dut->stat_err_cnt, 0, 16) != 0ULL) {
        ctx.log.add("F13", "OKAY-only phase counter mismatch");
    }

    // ------------------------------------------------------------------------
    // Part 2: Non-OKAY write errors & multi-beat / interleaved read errors (F14)
    // ------------------------------------------------------------------------
    // 3 write errors: EXOKAY, SLVERR, DECERR
    env.enqueue_write_auto(0ULL, 0x300ULL, 0U, 1U, BURST_INCR, WrOrder::AW_FIRST, WrSlaveRecipe{RESP_EXOKAY, 0U});
    env.enqueue_write_auto(1ULL & ID_MASK, 0x310ULL, 2U, 1U, BURST_INCR, WrOrder::AW_FIRST, WrSlaveRecipe{RESP_SLVERR, 0U});
    env.enqueue_write_auto(2ULL & ID_MASK, 0x320ULL, 1U, 1U, BURST_FIXED, WrOrder::AW_FIRST, WrSlaveRecipe{RESP_DECERR, 0U});

    // 4 single-ID read error patterns (beat0 only, mid beat only, last beat only, ALL 4 beats erring -> each MUST produce 1 err pulse!)
    env.enqueue_read(ArBeat{0ULL, 0x400ULL & ADDR_MASK, 3U, 1U, BURST_INCR},
                     RdSlaveRecipe{{RESP_SLVERR, RESP_OKAY, RESP_OKAY, RESP_OKAY}, 0x2000ULL, 0U});
    env.enqueue_read(ArBeat{0ULL, 0x410ULL & ADDR_MASK, 3U, 1U, BURST_INCR},
                     RdSlaveRecipe{{RESP_OKAY, RESP_DECERR, RESP_OKAY, RESP_OKAY}, 0x2100ULL, 0U});
    env.enqueue_read(ArBeat{0ULL, 0x420ULL & ADDR_MASK, 3U, 1U, BURST_INCR},
                     RdSlaveRecipe{{RESP_OKAY, RESP_OKAY, RESP_OKAY, RESP_EXOKAY}, 0x2200ULL, 0U});
    env.enqueue_read(ArBeat{0ULL, 0x430ULL & ADDR_MASK, 3U, 1U, BURST_INCR},
                     RdSlaveRecipe{{RESP_EXOKAY, RESP_SLVERR, RESP_DECERR, RESP_SLVERR}, 0x2300ULL, 0U});
    if (!env.drain_all(1000U)) return;

    // Interleaved multi-ID read: ID 0 has error on beat 0 ONLY, ID 1 is 100% OKAY, interleaved beat-by-beat!
    env.slv_r_interleave = true;
    env.enqueue_read(ArBeat{0ULL, 0x500ULL & ADDR_MASK, 3U, 1U, BURST_INCR},
                     RdSlaveRecipe{{RESP_SLVERR, RESP_OKAY, RESP_OKAY, RESP_OKAY}, 0x3000ULL, 2U});
    env.enqueue_read(ArBeat{1ULL & ID_MASK, 0x510ULL & ADDR_MASK, 3U, 1U, BURST_INCR},
                     RdSlaveRecipe{{RESP_OKAY, RESP_OKAY, RESP_OKAY, RESP_OKAY}, 0x3100ULL, 2U});
    if (!env.drain_all(800U)) return;
    env.slv_r_interleave = false;

    // Total so far: wr = 4+3=7, rd = 4+4+2=10, err = 0+3+4+1=8
    if (env.obs_wr_pulses != 7ULL || env.obs_rd_pulses != 10ULL || env.obs_err_pulses != 8ULL) {
        std::ostringstream os;
        os << "Part 2 pulse mismatch: exp(7,10,8) got(" << env.obs_wr_pulses << ","
           << env.obs_rd_pulses << "," << env.obs_err_pulses << ")";
        ctx.log.add("F14", os.str());
    }

    // ------------------------------------------------------------------------
    // Part 3: Simultaneous write-error + read-error on the EXACT SAME s_clk posedge -> 2 err pulses! (T07, F14)
    // ------------------------------------------------------------------------
    env.pol_s_bready = ReadyPolicy{ReadyMode::ALWAYS_LOW, 1U, 0U, 0U, 0U, 0U, 0ULL};
    env.pol_s_rready = ReadyPolicy{ReadyMode::ALWAYS_LOW, 1U, 0U, 0U, 0U, 0U, 0ULL};
    env.enqueue_write_auto(0ULL, 0x600ULL, 0U, 1U, BURST_INCR, WrOrder::SAME_CYCLE, WrSlaveRecipe{RESP_SLVERR, 0U});
    env.enqueue_read(ArBeat{1ULL & ID_MASK, 0x610ULL & ADDR_MASK, 0U, 1U, BURST_INCR},
                     RdSlaveRecipe{{RESP_DECERR}, 0x4000ULL, 0U});

    const bool both_valid = env.wait_until([&]() {
        return async_tb::get_bits(env.dut->s_bvalid, 0, 1) == 1ULL &&
               async_tb::get_bits(env.dut->s_rvalid, 0, 1) == 1ULL &&
               async_tb::get_bits(env.dut->s_rlast, 0, 1) == 1ULL;
    }, DOM_S, 120U);
    if (!both_valid) {
        ctx.log.add("F14", "failed to align simultaneous s_bvalid and s_rvalid for dual-error test");
    }

    const uint64_t err_before_dual = env.obs_err_pulses;
    bool saw_same_edge_dual = false;
    env.user_pre_edge = [&](unsigned dom, bool rising) {
        if (rising && dom == DOM_S) {
            const bool bf = (async_tb::get_bits(env.dut->s_bvalid, 0, 1) != 0ULL) &&
                            (async_tb::get_bits(env.dut->s_bready, 0, 1) != 0ULL);
            const bool rf = (async_tb::get_bits(env.dut->s_rvalid, 0, 1) != 0ULL) &&
                            (async_tb::get_bits(env.dut->s_rready, 0, 1) != 0ULL) &&
                            (async_tb::get_bits(env.dut->s_rlast, 0, 1) != 0ULL);
            if (bf && rf) saw_same_edge_dual = true;
        }
    };
    // Release both ready signals simultaneously on the next s_clk post_edge
    env.pol_s_bready = ReadyPolicy{};
    env.pol_s_rready = ReadyPolicy{};
    if (!env.drain_all(400U)) return;
    env.user_pre_edge = nullptr;

    if (!saw_same_edge_dual) {
        ctx.log.add("F14", "dual-error test did not actually fire B and Rlast on the same s_clk edge");
    }
    if (env.obs_err_pulses != err_before_dual + 2ULL) {
        ctx.log.add("F14", "simultaneous WR+RD error produced " +
                           std::to_string(env.obs_err_pulses - err_before_dual) + " pulse(s) instead of 2");
    }

    // ------------------------------------------------------------------------
    // Part 4: Active-traffic cfg_stat_clr + Verified Simultaneous Clear/Increment Priority (F16)
    // ------------------------------------------------------------------------
    // Clear counters cleanly first
    env.request_stat_clr_pulse();
    env.eng.step_domain_cycles(DOM_CFG, 3U);
    if (async_tb::get_bits(env.dut->stat_wr_cnt, 0, 16) != 0ULL ||
        async_tb::get_bits(env.dut->stat_rd_cnt, 0, 16) != 0ULL ||
        async_tb::get_bits(env.dut->stat_err_cnt, 0, 16) != 0ULL) {
        ctx.log.add("F16", "idle cfg_stat_clr failed to zero all three counters");
    }

    // Stream 14 1-beat erring writes & 14 1-beat erring reads (= 28 total err events, strictly within ENV-007 <= 32)
    // while pulsing cfg_stat_clr every 2 cfg_clk cycles so we deterministically hit simultaneous clear + increment!
    for (unsigned i = 0; i < 14U; ++i) {
        env.enqueue_write_auto(i & ID_MASK, (0x700ULL + i * 8ULL) & ADDR_MASK, 0U, 1U, BURST_INCR,
                               WrOrder::SAME_CYCLE, WrSlaveRecipe{RESP_SLVERR, 0U}, 0x50000ULL + i, 2U, 0U, 0U);
        env.enqueue_read(ArBeat{i & ID_MASK, (0x800ULL + i * 8ULL) & ADDR_MASK, 0U, 1U, BURST_INCR},
                         RdSlaveRecipe{{RESP_DECERR}, 0x60000ULL + i, 0U}, 2U);
    }

    unsigned clr_tick = 0U;
    while (!env.all_traffic_drained() && clr_tick < 300U) {
        if ((clr_tick % 2U) == 0U &&
            (env.obs_clr_collision_wr == 0ULL || env.obs_clr_collision_rd == 0ULL || env.obs_clr_collision_err == 0ULL)) {
            env.request_stat_clr_pulse();
        }
        env.eng.step_domain_cycles(DOM_CFG, 1U);
        ++clr_tick;
    }
    if (!env.drain_all(600U)) return;

    if (env.obs_clr_collision_wr == 0ULL || env.obs_clr_collision_rd == 0ULL || env.obs_clr_collision_err == 0ULL) {
        std::ostringstream os;
        os << "did not hit simultaneous cfg_stat_clr + event pulse collision on all counters (wr="
           << env.obs_clr_collision_wr << ",rd=" << env.obs_clr_collision_rd
           << ",err=" << env.obs_clr_collision_err << ")";
        ctx.log.add("F16", os.str());
    }

    // Final clean clear + 2 clean transactions to verify resumption from 0
    env.request_stat_clr_pulse();
    env.eng.step_domain_cycles(DOM_CFG, 3U);
    env.enqueue_write_auto(0ULL, 0x900ULL, 1U, 1U, BURST_INCR, WrOrder::SAME_CYCLE, WrSlaveRecipe{RESP_SLVERR, 0U});
    env.enqueue_read(ArBeat{0ULL, 0x910ULL & ADDR_MASK, 1U, 1U, BURST_INCR}, RdSlaveRecipe{{RESP_OKAY, RESP_OKAY}, 0x7000ULL, 0U});
    if (!env.drain_all(400U)) return;
    if (async_tb::get_bits(env.dut->stat_wr_cnt, 0, 16) != 1ULL ||
        async_tb::get_bits(env.dut->stat_rd_cnt, 0, 16) != 1ULL ||
        async_tb::get_bits(env.dut->stat_err_cnt, 0, 16) != 1ULL) {
        ctx.log.add("F16", "post-clear counter increment mismatch");
    }

    if (env.obs_busy_high == 0ULL) {
        ctx.log.add("T07", "stat_busy was never observed high during active transactions");
    }

    std::ostringstream note;
    note << "verified pulses(wr=" << env.obs_wr_pulses << ",rd=" << env.obs_rd_pulses
         << ",err=" << env.obs_err_pulses << "), busy_hi=" << env.obs_busy_high
         << ", dual-err-same-edge, clr-collisions="
         << env.obs_clr_collision_wr << "/" << env.obs_clr_collision_rd << "/" << env.obs_clr_collision_err;
    ctx.note(note.str());
}

ASYNC_CASE(case_counter_saturation_16bit, "F15", "F13", "F14", "T07") {
    // Use faster cfg_clk (3110ps) than s_clk (4000ps) & m_clk (4130ps) so <= 1 event/cfg_clk (ENV-007 compliant)
    // and stream 65,550 1-beat erring writes + 65,550 1-beat OKAY reads to saturate ALL 3 counters at 16'hFFFF!
    const std::array<async_tb::ClockSpec, 3> fast_clks = {{
        {4000ULL, 300ULL, 0ULL},
        {4130ULL, 700ULL, 0ULL},
        {3110ULL, 1100ULL, 0ULL},
    }};
    DutEnv env(ctx, fast_clks, 0x8002ULL);
    // Keep all invariants active; disable per-edge combinational extra eval to keep 65k txns fast (~1-2s)
    env.check_t08_no_comb_out = false;
    if (!env.reset_and_release()) {
        ctx.log.add("F15", "bridge failed initial ready convergence");
        return;
    }

    constexpr uint64_t TARGET_TXNS = 65550ULL; // 15 events past 0xFFFF (65535)
    uint64_t issued = 0ULL;
    auto top_up = [&]() {
        while (issued < TARGET_TXNS && env.mst_aw_q.size() < 32U) {
            const uint64_t id = issued & ID_MASK;
            const uint64_t addr = (issued << 2) & ADDR_MASK;
            env.enqueue_write(AwBeat{id, addr, 0U, 1U, BURST_INCR},
                              {WBeat{(issued * 0x10001ULL) & DATA_MASK, STRB_MASK, true}},
                              WrOrder::SAME_CYCLE, WrSlaveRecipe{RESP_SLVERR, 0U});
            env.enqueue_read(ArBeat{id, (addr ^ 0x55ULL) & ADDR_MASK, 0U, 1U, BURST_INCR},
                             RdSlaveRecipe{{RESP_OKAY}, issued ^ 0xA5A5ULL, 0U});
            ++issued;
        }
    };

    top_up();
    uint64_t guard = 0ULL;
    constexpr uint64_t MAX_S_CYCLES = 600000ULL;
    while ((issued < TARGET_TXNS || !env.all_traffic_drained()) && guard < MAX_S_CYCLES) {
        env.eng.step_domain_cycles(DOM_S, 64U);
        guard += 64ULL;
        top_up();
        if (ctx.log.any()) break; // fail fast on any violation
    }
    if (!env.drain_all(500U)) return;

    const uint16_t wr_c  = static_cast<uint16_t>(async_tb::get_bits(env.dut->stat_wr_cnt, 0, 16));
    const uint16_t rd_c  = static_cast<uint16_t>(async_tb::get_bits(env.dut->stat_rd_cnt, 0, 16));
    const uint16_t err_c = static_cast<uint16_t>(async_tb::get_bits(env.dut->stat_err_cnt, 0, 16));

    if (wr_c != 0xFFFFU || rd_c != 0xFFFFU || err_c != 0xFFFFU) {
        std::ostringstream os;
        os << "16-bit saturation failed after " << TARGET_TXNS << " txns: wr=" << wr_c
           << " rd=" << rd_c << " err=" << err_c << " (expected 65535/65535/65535)";
        ctx.log.add("F15", os.str());
    }
    if (env.obs_wr_pulses != TARGET_TXNS || env.obs_rd_pulses != TARGET_TXNS || env.obs_err_pulses != TARGET_TXNS) {
        std::ostringstream os;
        os << "pulse count mismatch across saturation run: wr=" << env.obs_wr_pulses
           << " rd=" << env.obs_rd_pulses << " err=" << env.obs_err_pulses << " exp=" << TARGET_TXNS;
        ctx.log.add("F13", os.str());
    }

    // Verify clear from saturated 0xFFFF and subsequent increment
    env.request_stat_clr_pulse();
    env.eng.step_domain_cycles(DOM_CFG, 3U);
    if (async_tb::get_bits(env.dut->stat_wr_cnt, 0, 16) != 0ULL ||
        async_tb::get_bits(env.dut->stat_rd_cnt, 0, 16) != 0ULL ||
        async_tb::get_bits(env.dut->stat_err_cnt, 0, 16) != 0ULL) {
        ctx.log.add("F15", "counters failed to clear from 0xFFFF");
    }
    env.enqueue_write_auto(0ULL, 0x10ULL, 0U, 1U, BURST_INCR, WrOrder::SAME_CYCLE, WrSlaveRecipe{RESP_SLVERR, 0U});
    env.enqueue_read(ArBeat{0ULL, 0x20ULL, 0U, 1U, BURST_INCR});
    if (!env.drain_all(400U)) return;
    if (async_tb::get_bits(env.dut->stat_wr_cnt, 0, 16) != 1ULL ||
        async_tb::get_bits(env.dut->stat_rd_cnt, 0, 16) != 1ULL ||
        async_tb::get_bits(env.dut->stat_err_cnt, 0, 16) != 1ULL) {
        ctx.log.add("F15", "counters failed to resume counting after saturation + clear");
    }

    ctx.note("verified 65,550 WR+RD+ERR txns saturated all 3 16-bit counters at 0xFFFF without wraparound");
}
