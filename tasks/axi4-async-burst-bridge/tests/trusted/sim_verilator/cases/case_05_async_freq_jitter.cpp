// Three-domain asynchronous frequency, phase offset, near-frequency drift, and jitter sweep (T05, T03, T04, F01..F04, F08).
#include "dut_env.hpp"

using namespace bridge_tb;

ASYNC_CASE(case_async_freq_sweeps, "T05", "T03", "T04", "F01", "F02", "F03", "F04", "F08") {
    struct Regime {
        const char* name;
        std::array<async_tb::ClockSpec, 3> clks;
        unsigned txns;
    };

    const std::array<Regime, 6> regimes = {{
        {"fast_s_slow_m",     {{ {2000ULL, 100ULL,  0ULL},  {11300ULL, 700ULL,  0ULL},  {7100ULL, 1300ULL, 0ULL} }}, 16U},
        {"slow_s_fast_m",     {{ {11700ULL, 500ULL, 0ULL},  {2100ULL,  200ULL,  0ULL},  {5300ULL, 900ULL,  0ULL} }}, 16U},
        {"near_freq_beat",    {{ {4000ULL, 17ULL,   0ULL},  {4037ULL,  131ULL,  0ULL},  {4073ULL, 277ULL,  0ULL} }}, 20U},
        {"fast_cfg_slow_axi", {{ {9100ULL, 400ULL,  0ULL},  {10300ULL, 1100ULL, 0ULL},  {2300ULL, 150ULL,  0ULL} }}, 16U},
        {"slow_cfg_fast_axi", {{ {2300ULL, 110ULL,  0ULL},  {2700ULL,  370ULL,  0ULL},  {13700ULL, 900ULL, 0ULL} }}, 14U},
        {"heavy_jitter",      {{ {4100ULL, 313ULL, 350ULL}, {5700ULL,  977ULL, 450ULL}, {8300ULL, 1609ULL, 600ULL} }}, 20U},
    }};

    uint64_t grand_wr = 0;
    uint64_t grand_rd = 0;

    for (size_t r = 0; r < regimes.size(); ++r) {
        DutEnv env(ctx, regimes[r].clks, 0x6000ULL + r);
        if (!env.reset_and_release()) {
            ctx.log.add("T05", std::string("failed initial ready in regime ") + regimes[r].name);
            continue;
        }

        env.slv_b_ooo_diff_id = true;
        env.slv_r_interleave  = true;
        env.pol_m_awready = ReadyPolicy{ReadyMode::RANDOM, 4U, 2U, 70U, 8U, 0U, 0ULL};
        env.pol_m_wready  = ReadyPolicy{ReadyMode::RANDOM, 4U, 2U, 70U, 8U, 0U, 0ULL};
        env.pol_m_arready = ReadyPolicy{ReadyMode::RANDOM, 4U, 2U, 70U, 8U, 0U, 0ULL};
        env.pol_s_bready  = ReadyPolicy{ReadyMode::RANDOM, 4U, 2U, 70U, 8U, 0U, 0ULL};
        env.pol_s_rready  = ReadyPolicy{ReadyMode::RANDOM, 4U, 2U, 70U, 8U, 0U, 0ULL};

        const unsigned n = regimes[r].txns;
        // Keep spacing compliant with ENV-007 in slow_cfg_fast_axi (<= 32 events in 32 cfg_clk cycles)
        const unsigned pre_gap = (r == 4U) ? 2U : 0U;

        for (unsigned i = 0; i < n; ++i) {
            const uint8_t len   = static_cast<uint8_t>((i * 3U + r) % 16U);
            const uint64_t id   = (i + r) & ID_MASK;
            const uint8_t burst = ((i + r) & 1U) ? BURST_INCR : BURST_FIXED;
            const WrOrder ord   = (i % 3U == 0U) ? WrOrder::AW_FIRST
                                : ((i % 3U == 1U) ? WrOrder::W_FIRST : WrOrder::SAME_CYCLE);
            const uint8_t bresp = (i % 4U == 3U) ? RESP_DECERR : RESP_OKAY;
            env.enqueue_write_auto(id, (0x1000ULL + r * 0x400ULL + i * 16ULL) & ADDR_MASK,
                                   len, static_cast<uint8_t>(i % 3U), burst, ord,
                                   WrSlaveRecipe{bresp, i % 3U},
                                   0x50000ULL + r * 0x10000ULL + i * 0x123ULL, pre_gap, 0U, 0U);

            std::vector<uint8_t> rresps(static_cast<size_t>(len) + 1U, RESP_OKAY);
            if (i % 5U == 2U) rresps[len / 2U] = RESP_SLVERR;
            env.enqueue_read(ArBeat{(id + 1U) & ID_MASK, (0x2000ULL + r * 0x400ULL + i * 16ULL) & ADDR_MASK,
                                    len, static_cast<uint8_t>(i % 3U), burst},
                             RdSlaveRecipe{std::move(rresps), 0x70000ULL + r * 0x10000ULL + i * 0x321ULL, i % 3U},
                             pre_gap);
        }

        if (!env.drain_all(6000U)) continue;

        if (env.total_s_b_fires != n || env.total_s_rlast_fires != n) {
            ctx.log.add("T05", std::string("incomplete drain in regime ") + regimes[r].name);
        }
        if (async_tb::get_bits(env.dut->stat_wr_cnt, 0, 16) != n ||
            async_tb::get_bits(env.dut->stat_rd_cnt, 0, 16) != n) {
            ctx.log.add("T05", std::string("telemetry count mismatch in regime ") + regimes[r].name);
        }
        grand_wr += env.total_s_b_fires;
        grand_rd += env.total_s_rlast_fires;
    }

    ctx.note("verified 6 async clock/jitter regimes; total wr=" + std::to_string(grand_wr) +
             " rd=" + std::to_string(grand_rd));
}
