// Upstream 5-channel handshake sampling, output channel persistence under backpressure, and bounded latency (T03, T04, T06).
#include "dut_env.hpp"

using namespace bridge_tb;

ASYNC_CASE(case_handshake_and_persistence, "T03", "T04", "T06") {
    DutEnv env(ctx, DutEnv::default_clocks(), 0x3001ULL);
    if (!env.reset_and_release()) {
        ctx.log.add("T06", "bridge failed initial ready convergence");
        return;
    }

    // Apply strong independent backpressure on ALL 5 external ready ports (capped <= 10 consecutive lows per ENV-006)
    env.pol_m_awready = ReadyPolicy{ReadyMode::RANDOM,   4U, 1U, 30U, 10U, 0U, 0ULL};
    env.pol_m_wready  = ReadyPolicy{ReadyMode::RANDOM,   5U, 2U, 35U, 10U, 0U, 0ULL};
    env.pol_m_arready = ReadyPolicy{ReadyMode::RANDOM,   3U, 1U, 30U, 10U, 0U, 0ULL};
    env.pol_s_bready  = ReadyPolicy{ReadyMode::PERIODIC, 7U, 2U, 50U, 10U, 0U, 0ULL};
    env.pol_s_rready  = ReadyPolicy{ReadyMode::RANDOM,   6U, 2U, 35U, 10U, 0U, 0ULL};

    const unsigned num_wr = 24U;
    const unsigned num_rd = 24U;
    uint64_t exp_w_beats = 0;
    uint64_t exp_r_beats = 0;

    for (unsigned i = 0; i < num_wr; ++i) {
        const uint8_t len = static_cast<uint8_t>((i * 5U + 1U) % 16U);
        const uint64_t id = i & ID_MASK;
        const uint64_t addr = ((0x0100ULL + i * 0x43ULL) & ADDR_MASK);
        const WrOrder ord = (i % 3U == 0U) ? WrOrder::AW_FIRST : ((i % 3U == 1U) ? WrOrder::SAME_CYCLE : WrOrder::W_FIRST);
        env.enqueue_write_auto(id, addr, len, static_cast<uint8_t>(i % 3U), (i & 1U) ? BURST_INCR : BURST_FIXED,
                               ord, WrSlaveRecipe{static_cast<uint8_t>((i % 5U == 0U) ? RESP_SLVERR : RESP_OKAY), i % 3U},
                               0x10000ULL + i * 0x333ULL, 0U, 0U, 0U);
        exp_w_beats += (static_cast<uint64_t>(len) + 1ULL);
    }

    for (unsigned i = 0; i < num_rd; ++i) {
        const uint8_t len = static_cast<uint8_t>((i * 7U + 2U) % 16U);
        const uint64_t id = (i + 1U) & ID_MASK;
        const uint64_t addr = ((0x0800ULL + i * 0x37ULL) & ADDR_MASK);
        env.enqueue_read(ArBeat{id, addr, len, static_cast<uint8_t>(i % 3U), (i & 1U) ? BURST_FIXED : BURST_INCR},
                         RdSlaveRecipe{{}, 0x90000ULL + i * 0x777ULL, i % 3U}, 0U);
        exp_r_beats += (static_cast<uint64_t>(len) + 1ULL);
    }

    if (!env.drain_all(4000U)) return;

    // Strict non-vacuity checks: verify exact beat counts (T03) and that all 5 output channels actually experienced stalls (T04)
    if (env.total_s_aw_fires != num_wr || env.total_m_aw_fires != num_wr) {
        ctx.log.add("T03", "AW fire count mismatch s=" + std::to_string(env.total_s_aw_fires) +
                           " m=" + std::to_string(env.total_m_aw_fires));
    }
    if (env.total_s_w_fires != exp_w_beats || env.total_m_w_fires != exp_w_beats) {
        ctx.log.add("T03", "W beat count mismatch s=" + std::to_string(env.total_s_w_fires) +
                           " m=" + std::to_string(env.total_m_w_fires) + " exp=" + std::to_string(exp_w_beats));
    }
    if (env.total_s_b_fires != num_wr || env.total_m_b_fires != num_wr) {
        ctx.log.add("T03", "B count mismatch s=" + std::to_string(env.total_s_b_fires) +
                           " m=" + std::to_string(env.total_m_b_fires));
    }
    if (env.total_s_ar_fires != num_rd || env.total_m_ar_fires != num_rd) {
        ctx.log.add("T03", "AR count mismatch s=" + std::to_string(env.total_s_ar_fires) +
                           " m=" + std::to_string(env.total_m_ar_fires));
    }
    if (env.total_s_r_fires != exp_r_beats || env.total_m_r_fires != exp_r_beats) {
        ctx.log.add("T03", "R beat count mismatch s=" + std::to_string(env.total_s_r_fires) +
                           " m=" + std::to_string(env.total_m_r_fires) + " exp=" + std::to_string(exp_r_beats));
    }
    if (env.stall_cycles_m_aw == 0 || env.stall_cycles_m_w == 0 || env.stall_cycles_m_ar == 0 ||
        env.stall_cycles_s_b == 0 || env.stall_cycles_s_r == 0) {
        std::ostringstream os;
        os << "persistence test vacuous: zero stalls on some channel (maw=" << env.stall_cycles_m_aw
           << ",mw=" << env.stall_cycles_m_w << ",mar=" << env.stall_cycles_m_ar
           << ",sb=" << env.stall_cycles_s_b << ",sr=" << env.stall_cycles_s_r << ")";
        ctx.log.add("T04", os.str());
    }

    // Also test isolated 16-beat write and 16-beat read E2E bounded latency with ready=1 (T06 item 3)
    env.set_all_ready_high();
    const uint64_t wr_b_before = env.total_s_b_fires;
    const uint64_t wr_start_s  = env.eng.rises[DOM_S];
    env.enqueue_write_auto(0ULL, 0x0550ULL, 15U, 2U, BURST_INCR, WrOrder::SAME_CYCLE);
    const bool wr_e2e_ok = env.wait_until([&]() { return env.total_s_b_fires > wr_b_before; }, DOM_S, 1400U);
    const uint64_t wr_cyc = env.eng.rises[DOM_S] - wr_start_s;
    // T06 item 3: <= (48 + 32*16) s_clk + (64 + 32*16) m_clk (at 4.0ns/5.7ns => 1381 s_clk)
    if (!wr_e2e_ok || wr_cyc > 1381ULL) {
        ctx.log.add("T06", "isolated 16-beat write exceeded E2E bound: " + std::to_string(wr_cyc) + " s_clk cycles");
    }
    if (!env.drain_all(600U)) return;

    const uint64_t rd_r_before = env.total_s_rlast_fires;
    const uint64_t rd_start_s  = env.eng.rises[DOM_S];
    env.enqueue_read(ArBeat{1ULL & ID_MASK, 0x0AA0ULL & ADDR_MASK, 15U, 2U, BURST_INCR});
    const bool rd_e2e_ok = env.wait_until([&]() { return env.total_s_rlast_fires > rd_r_before; }, DOM_S, 1320U);
    const uint64_t rd_cyc = env.eng.rises[DOM_S] - rd_start_s;
    // T06 item 3: <= (16 + 32*16) s_clk + (32 + 32*16) m_clk (at 4.0ns/5.7ns => 1304 s_clk)
    if (!rd_e2e_ok || rd_cyc > 1304ULL) {
        ctx.log.add("T06", "isolated 16-beat read exceeded E2E bound: " + std::to_string(rd_cyc) + " s_clk cycles");
    }
    if (!env.drain_all(600U)) return;

    std::ostringstream note;
    note << "verified 5-ch handshake & T04 persistence (stalls=" << env.stall_cycles_m_aw << "/"
         << env.stall_cycles_m_w << "/" << env.stall_cycles_m_ar << "/" << env.stall_cycles_s_b
         << "/" << env.stall_cycles_s_r << "), max_lat=" << env.max_lat_aw << "/" << env.max_lat_w
         << "/" << env.max_lat_ar << "/" << env.max_lat_b << "/" << env.max_lat_r;
    ctx.note(note.str());
}
