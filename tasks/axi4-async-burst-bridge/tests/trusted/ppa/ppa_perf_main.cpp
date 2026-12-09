// Deterministic dual-phase PPA performance benchmark driver for `axi4_async_burst_bridge`.
// Phase 1: Full-bandwidth concurrent multi-beat read/write streaming across async clock domains.
// Phase 2: Cross-domain periodic backpressure, non-OKAY error responses, quiesce drain, counter clear, and resume.
// Verifies 100% functional, ordering, persistence, and telemetry correctness before emitting perf JSON.
#include "dut_env.hpp"

#include <verilated.h>

#include <cstdio>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

using namespace bridge_tb;

namespace {

bool write_perf_json(
    const std::string& path,
    bool ok,
    uint64_t phase1_cycles,
    uint64_t phase2_cycles,
    const std::string& error
) {
    const uint64_t total = phase1_cycles + phase2_cycles;
    std::ofstream o(path);
    if (!o) return false;
    o << "{\n"
      << "  \"ok\": " << (ok ? "true" : "false") << ",\n"
      << "  \"phase1_cycles\": " << phase1_cycles << ",\n"
      << "  \"phase2_cycles\": " << phase2_cycles << ",\n"
      << "  \"perf_cycles\": " << total << ",\n"
      << "  \"error\": \"" << async_tb::json_escape(error) << "\"\n"
      << "}\n";
    return static_cast<bool>(o);
}

std::string collect_errors(const async_tb::CaseCtx& ctx) {
    std::ostringstream os;
    bool first = true;
    for (const auto& kv : ctx.log.counts()) {
        if (!first) os << " ; ";
        os << kv.first << ": " << ctx.log.summary(kv.first);
        first = false;
    }
    return os.str();
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    std::string out_path = "perf_result.json";
    for (int i = 1; i < argc; ++i) {
        if (!std::strcmp(argv[i], "--out") && i + 1 < argc) {
            out_path = argv[++i];
        }
    }

    async_tb::CaseCtx ctx;
    DutEnv env(ctx, DutEnv::default_clocks(), 0x900DF00DULL);
    if (!env.reset_and_release()) {
        write_perf_json(out_path, false, 0ULL, 0ULL, "bridge failed to converge ready after reset");
        return 1;
    }

    // ========================================================================
    // Phase 1: Full-bandwidth concurrent multi-beat burst streaming (48 WR + 48 RD)
    // ========================================================================
    env.set_all_ready_high();
    env.slv_b_ooo_diff_id = false;
    env.slv_r_interleave  = false;

    const uint64_t p1_start = env.eng.rises[DOM_S];
    constexpr unsigned P1_TXNS = 48U;
    for (unsigned i = 0; i < P1_TXNS; ++i) {
        const uint8_t len   = static_cast<uint8_t>((i * 5U + 3U) % 16U); // 1..16 beats
        const uint64_t id   = i & ID_MASK;
        const uint8_t burst = (i & 1U) ? BURST_INCR : BURST_FIXED;
        const WrOrder ord   = (i % 3U == 0U) ? WrOrder::SAME_CYCLE
                            : ((i % 3U == 1U) ? WrOrder::AW_FIRST : WrOrder::W_FIRST);
        env.enqueue_write_auto(id, (0x001000ULL + i * 0x40ULL) & ADDR_MASK, len, 2U, burst, ord,
                               WrSlaveRecipe{RESP_OKAY, 0U}, 0x100000ULL + i * 0x101ULL);
        env.enqueue_read(ArBeat{(id + 1U) & ID_MASK, (0x010000ULL + i * 0x40ULL) & ADDR_MASK, len, 2U, burst},
                         RdSlaveRecipe{{}, 0x200000ULL + i * 0x202ULL, 0U});
    }
    if (!env.drain_all(6000U)) {
        write_perf_json(out_path, false, 0ULL, 0ULL, "phase 1 drain timeout: " + collect_errors(ctx));
        return 1;
    }
    const uint64_t phase1_cycles = env.eng.rises[DOM_S] - p1_start;

    if (async_tb::get_bits(env.dut->stat_wr_cnt, 0, 16) != P1_TXNS ||
        async_tb::get_bits(env.dut->stat_rd_cnt, 0, 16) != P1_TXNS ||
        async_tb::get_bits(env.dut->stat_err_cnt, 0, 16) != 0ULL) {
        write_perf_json(out_path, false, phase1_cycles, 0ULL, "phase 1 telemetry count mismatch");
        return 1;
    }

    // ========================================================================
    // Phase 2: Backpressure + Error Responses + Quiesce Drain + Clear + Resume
    // ========================================================================
    env.slv_b_ooo_diff_id = true;
    env.slv_r_interleave  = true;
    env.pol_m_awready = ReadyPolicy{ReadyMode::PERIODIC, 5U, 3U, 60U, 6U, 0U, 0ULL};
    env.pol_m_wready  = ReadyPolicy{ReadyMode::PERIODIC, 4U, 3U, 75U, 6U, 0U, 0ULL};
    env.pol_m_arready = ReadyPolicy{ReadyMode::PERIODIC, 5U, 3U, 60U, 6U, 0U, 0ULL};
    env.pol_s_bready  = ReadyPolicy{ReadyMode::PERIODIC, 6U, 4U, 66U, 6U, 0U, 0ULL};
    env.pol_s_rready  = ReadyPolicy{ReadyMode::PERIODIC, 4U, 3U, 75U, 6U, 0U, 0ULL};

    const uint64_t p2_start = env.eng.rises[DOM_S];

    // Sub-phase 2A: 16 mixed erring/OKAY bursts with backpressure, interrupted mid-flight by quiesce drain
    constexpr unsigned P2A_TXNS = 16U;
    for (unsigned i = 0; i < P2A_TXNS; ++i) {
        const uint8_t len   = static_cast<uint8_t>((i * 3U + 1U) % 12U);
        const uint64_t id   = i & ID_MASK;
        const uint8_t bresp = (i % 4U == 0U) ? RESP_SLVERR : ((i % 4U == 2U) ? RESP_DECERR : RESP_OKAY);
        env.enqueue_write_auto(id, (0x020000ULL + i * 0x20ULL) & ADDR_MASK, len, 2U, BURST_INCR,
                               WrOrder::SAME_CYCLE, WrSlaveRecipe{bresp, i % 3U}, 0x300000ULL + i * 0x303ULL);
        std::vector<uint8_t> rresps(static_cast<size_t>(len) + 1U, RESP_OKAY);
        if (i % 3U == 1U) rresps[len / 2U] = RESP_SLVERR;
        env.enqueue_read(ArBeat{id, (0x030000ULL + i * 0x20ULL) & ADDR_MASK, len, 2U, BURST_INCR},
                         RdSlaveRecipe{std::move(rresps), 0x400000ULL + i * 0x404ULL, i % 3U});
    }

    // Let half enter flight, then assert quiesce -> drain -> clear counters -> resume
    env.wait_until([&]() {
        return env.total_s_aw_fires >= P1_TXNS + 6ULL && env.total_s_ar_fires >= P1_TXNS + 6ULL;
    }, DOM_S, 400U);

    env.set_quiesce_req(true);
    const bool q_ok = env.wait_until([&]() {
        return async_tb::get_bits(env.dut->stat_quiesced, 0, 1) == 1ULL;
    }, DOM_CFG, 1200U);
    if (!q_ok) {
        write_perf_json(out_path, false, phase1_cycles, 0ULL, "phase 2 quiesce did not complete: " + collect_errors(ctx));
        return 1;
    }

    // Clear counters cleanly at quiesced boundary and release quiesce so queued transactions resume
    env.request_stat_clr_pulse();
    env.eng.step_domain_cycles(DOM_CFG, 2U);
    env.set_quiesce_req(false);

    // Sub-phase 2B: Add 16 more writes + 16 more reads post-quiesce resume
    constexpr unsigned P2B_TXNS = 16U;
    for (unsigned i = 0; i < P2B_TXNS; ++i) {
        const uint8_t len   = static_cast<uint8_t>((i * 7U + 2U) % 16U);
        const uint64_t id   = (i + 2U) & ID_MASK;
        const uint8_t bresp = (i % 5U == 0U) ? RESP_EXOKAY : RESP_OKAY;
        env.enqueue_write_auto(id, (0x040000ULL + i * 0x30ULL) & ADDR_MASK, len, 2U, (i & 1U) ? BURST_FIXED : BURST_INCR,
                               (i & 1U) ? WrOrder::W_FIRST : WrOrder::AW_FIRST,
                               WrSlaveRecipe{bresp, i % 2U}, 0x500000ULL + i * 0x505ULL);
        env.enqueue_read(ArBeat{id, (0x050000ULL + i * 0x30ULL) & ADDR_MASK, len, 2U, BURST_INCR},
                         RdSlaveRecipe{{}, 0x600000ULL + i * 0x606ULL, i % 2U});
    }

    if (!env.drain_all(6000U)) {
        write_perf_json(out_path, false, phase1_cycles, 0ULL, "phase 2 drain timeout: " + collect_errors(ctx));
        return 1;
    }
    const uint64_t phase2_cycles = env.eng.rises[DOM_S] - p2_start;

    constexpr uint64_t EXP_TOTAL = P1_TXNS + P2A_TXNS + P2B_TXNS;
    if (env.total_s_b_fires != EXP_TOTAL || env.total_s_rlast_fires != EXP_TOTAL) {
        ctx.log.add("F06", "perf workload total txn count mismatch");
    }

    if (ctx.log.any()) {
        const std::string err = collect_errors(ctx);
        write_perf_json(out_path, false, phase1_cycles, phase2_cycles, err);
        std::fprintf(stderr, "ppa_perf_main failed: %s\n", err.c_str());
        return 1;
    }

    if (!write_perf_json(out_path, true, phase1_cycles, phase2_cycles, "")) {
        std::fprintf(stderr, "ppa_perf_main: failed to write %s\n", out_path.c_str());
        return 2;
    }
    std::printf("ppa_perf_main OK: phase1=%llu phase2=%llu total=%llu\n",
                static_cast<unsigned long long>(phase1_cycles),
                static_cast<unsigned long long>(phase2_cycles),
                static_cast<unsigned long long>(phase1_cycles + phase2_cycles));
    return 0;
}
