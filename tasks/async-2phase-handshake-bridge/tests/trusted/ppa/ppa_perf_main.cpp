// Deterministic two-phase PPA performance benchmark workload for `async_2phase_handshake_bridge`.
// Phase 1: Full-bandwidth 2-phase NRZ full-duplex burst.
// Phase 2: 4-phase RZ mode switch + cross-domain backpressure & recovery.
// Compiles cleanly under C++17 with `-Wall -Wextra -Werror`.

#include "case_api.hpp"
#include "dut_env.hpp"

#include <verilated.h>

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <string>

static bool write_perf_json(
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

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    std::string out_path = "perf_result.json";
    for (int k = 1; k < argc; ++k) {
        if (!std::strcmp(argv[k], "--out") && k + 1 < argc) {
            out_path = argv[++k];
        }
    }

    async_tb::ErrorLog log;
    bridge_tb::BridgeEnv env(&log, {{
        {4000, 0, 0},
        {5300, 700, 0},
        {8100, 1300, 0},
    }});

    env.apply_reset_and_staggered_release({bridge_tb::DOM_SRC, bridge_tb::DOM_DST, bridge_tb::DOM_CFG}, 4);

    // Phase 1: Full-bandwidth 2-phase NRZ full-duplex burst (128 fwd + 128 bwd beats)
    const uint64_t kPhase1Beats = 128;
    env.dst_ack_delay = 0;
    env.bwd_ready_en = true;
    env.bwd_ready_mask = 0xFFFFFFFFU;
    for (uint64_t i = 0; i < kPhase1Beats; ++i) {
        env.fwd_tx_q.push_back({0x11000000ULL + i * 0x101ULL, (i % 8) == 7});
        env.bwd_tx_q.push_back({0x22000000ULL + i * 0x203ULL});
    }
    const uint64_t p1_start = env.eng.rises[bridge_tb::DOM_SRC];
    const bool p1_ok = env.wait_until_drained(6000);
    const uint64_t p1_cycles = env.eng.rises[bridge_tb::DOM_SRC] - p1_start;

    if (!p1_ok) {
        write_perf_json(out_path, false, p1_cycles, 0, "Phase 1 full-bandwidth burst timed out");
        return 1;
    }

    // Switch to 4-phase RZ cleanly (ENV-004)
    env.switch_mode(true);

    // Phase 2: 4-phase RZ with cross-domain backpressure & recovery (64 fwd + 64 bwd beats)
    const uint64_t kPhase2Beats = 64;
    env.dst_ack_delay = 1;
    env.bwd_ready_mask = 0xAA55AA55U;
    for (uint64_t i = 0; i < kPhase2Beats; ++i) {
        env.fwd_tx_q.push_back({0x33000000ULL + i * 0x307ULL, (i % 4) == 3});
        env.bwd_tx_q.push_back({0x44000000ULL + i * 0x409ULL});
    }
    const uint64_t p2_start = env.eng.rises[bridge_tb::DOM_SRC];
    const bool p2_ok = env.wait_until_drained(8000);
    const uint64_t p2_cycles = env.eng.rises[bridge_tb::DOM_SRC] - p2_start;

    if (!p2_ok) {
        write_perf_json(out_path, false, p1_cycles, p2_cycles, "Phase 2 4-phase backpressure workload timed out");
        return 1;
    }

    const uint64_t exp_total = kPhase1Beats + kPhase2Beats;
    if (log.any() || env.fwd_done != exp_total || env.bwd_done != exp_total) {
        std::string why = "data/protocol mismatch: fwd_done=" + std::to_string(env.fwd_done) +
                          " bwd_done=" + std::to_string(env.bwd_done);
        for (const auto& kv : log.counts()) {
            why += "; " + kv.first + ": " + log.summary(kv.first);
        }
        write_perf_json(out_path, false, p1_cycles, p2_cycles, why);
        return 1;
    }

    if (!write_perf_json(out_path, true, p1_cycles, p2_cycles, "")) {
        std::fprintf(stderr, "failed to write %s\n", out_path.c_str());
        return 2;
    }
    std::printf("ppa_perf: PASS phase1=%llu phase2=%llu total=%llu\n",
                static_cast<unsigned long long>(p1_cycles),
                static_cast<unsigned long long>(p2_cycles),
                static_cast<unsigned long long>(p1_cycles + p2_cycles));
    return 0;
}
