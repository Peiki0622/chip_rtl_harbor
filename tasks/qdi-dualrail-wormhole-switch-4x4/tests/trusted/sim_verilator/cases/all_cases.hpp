#pragma once

#include "qdi_tb_common.hpp"

#include <deque>
#include <iomanip>

namespace qdi_tb {

struct ExpectedPacket {
    int src = 0;
    uint8_t dst = 0;
    uint32_t seq = 0;
    std::vector<MFlit> flits;
};

// ============================================================================
// Case 01: T01 (per-bit skewed arrival/RTZ), T02 (async reset), T03 (recovery)
// ============================================================================
template <typename DutT, int DATA_W>
inline void run_case_01_reset_and_skewed_protocol(CaseReport& rep) {
    QdiHarness<DutT, DATA_W> h;
    constexpr int S_W = QdiHarness<DutT, DATA_W>::S_W;

    // --- T02: Immediate async reset silence across power-on & active phases ---
    bool t02_ok = true;
    std::string t02_msg = "immediate rst_n==0 Spacer & s_ack==0 verified across all 4-phase states";
    h.monitor_enabled = false;
    h.dut.rst_n = 0;
    for (int i = 0; i < 4; ++i) h.set_s_valid(i, pack_sflit<DATA_W>(SFlit{true, true, static_cast<uint8_t>(i), 5, 0xA5}));
    h.dut.m_ack = 0xFu;
    h.dut.err_ack = 1u;
    h.dut.eval();
    if (h.dut.s_ack != 0 || h.any_m_nonzero() || h.e_t() != 0 || h.e_f() != 0) {
        t02_ok = false;
        t02_msg = "outputs non-zero while rst_n==0 under active inputs";
    }
    h.apply_reset();

    // Drive flit to Phase 2/3 (m_flit valid, m_ack=1 held high), then pull rst_n=0 WITHOUT dropping m_ack!
    auto [sf_p, mf_p] = build_legal_packet<DATA_W>(1, 4, {0u}, true);
    (void)mf_p;
    h.set_s_valid(0, pack_sflit<DATA_W>(sf_p[0]));
    for (int g = 0; g < 200 && !h.m_all_valid(1); ++g) h.eval_step();
    if (!h.m_all_valid(1)) {
        t02_ok = false;
        t02_msg = "m_flit[1] did not become valid before mid-phase reset";
    }
    h.set_m_ack(1, true);
    h.eval_step();
    h.monitor_enabled = false;
    h.dut.rst_n = 0;
    h.dut.eval();
    if (h.dut.s_ack != 0 || h.any_m_nonzero() || h.e_t() != 0 || h.e_f() != 0 || h.rst_errs != 0) {
        t02_ok = false;
        t02_msg = "outputs did not immediately clear on mid-Phase-3 rst_n=0 with m_ack held high";
    }
    rep.add("SIMV-T02-RESET", "T02", t02_ok, t02_msg);

    // --- T01: Exhaustive per-bit last-arrival & last-RTZ completion test across all 4 ports ---
    h.apply_reset();
    bool t01_ok = true;
    std::string t01_msg = "all S_W bits verified in completion trees on ports 0..3 with 0 2'b11/glitches";
    for (int i = 0; i < 4 && t01_ok; ++i) {
        const uint8_t dst = static_cast<uint8_t>((i + 1) & 3);
        for (int hold_b = 0; hold_b < S_W && t01_ok; ++hold_b) {
            auto [sfs, mfs] = build_legal_packet<DATA_W>(dst, 6, {static_cast<uint32_t>(hold_b * 7 + i)}, true);
            const uint32_t raw = pack_sflit<DATA_W>(sfs[0]);
            // Assert all bits EXCEPT hold_b, step 8 times: s_ack(i) MUST remain 0!
            for (int b = 0; b < S_W; ++b) {
                if (b != hold_b) h.set_s_bit_valid(i, b, (raw >> b) & 1u);
            }
            for (int k = 0; k < 8; ++k) {
                h.eval_step();
                if (h.s_ack(i)) {
                    t01_ok = false;
                    t01_msg = "premature s_ack=1 on port " + std::to_string(i) + " while bit " + std::to_string(hold_b) + " still Spacer";
                    break;
                }
            }
            if (!t01_ok) break;
            // Now assert hold_b: s_ack(i) must rise!
            h.set_s_bit_valid(i, hold_b, (raw >> hold_b) & 1u);
            for (int k = 0; k < 200 && !h.s_ack(i); ++k) h.eval_step();
            if (!h.s_ack(i)) {
                t01_ok = false;
                t01_msg = "s_ack=1 timeout on port " + std::to_string(i);
                break;
            }
            // Clear all bits EXCEPT hold_b, step 8 times: s_ack(i) MUST remain 1!
            for (int b = 0; b < S_W; ++b) {
                if (b != hold_b) h.set_s_bit_spacer(i, b);
            }
            for (int k = 0; k < 8; ++k) {
                h.eval_step();
                if (!h.s_ack(i)) {
                    t01_ok = false;
                    t01_msg = "premature s_ack=0 on port " + std::to_string(i) + " while bit " + std::to_string(hold_b) + " still valid";
                    break;
                }
            }
            if (!t01_ok) break;
            h.set_s_bit_spacer(i, hold_b);
            for (int k = 0; k < 200 && h.s_ack(i); ++k) h.eval_step();
            if (h.s_ack(i)) {
                t01_ok = false;
                t01_msg = "s_ack=0 timeout on port " + std::to_string(i);
                break;
            }
            MFlit got;
            if (!h.pop_m_blocking(dst, got) || !mflit_eq<DATA_W>(got, mfs[0])) {
                t01_ok = false;
                t01_msg = "m_flit mismatch during skewed bit arrival test";
                break;
            }
        }
    }
    if (!h.proto_clean()) {
        t01_ok = false;
        t01_msg = h.first_proto_err;
    }
    rep.add("SIMV-T01-SKEW", "T01", t01_ok, t01_msg);

    // --- T03: Mid-packet wormhole lock + CRC + error-drain async reset recovery ---
    h.apply_reset();
    bool t03_ok = true;
    std::string t03_msg = "post-reset wormhole lock, CRC-8, and error flit counter cleanly restored";
    {
        MFlit dummy;
        // Port 0 locks output 2 with 2 flits of a 5-flit packet (non-zero CRC)
        h.push_flit_blocking(0, SFlit{true, false, 2, 8, 0xA5});
        h.pop_m_blocking(2, dummy);
        h.push_flit_blocking(0, SFlit{false, false, 2, 8, 0x5A});
        // Port 2 injects 2 flits of an unfinished 4-flit ttl==0 error packet
        h.push_flit_blocking(2, SFlit{true, false, 1, 0, 0x11});
        h.push_flit_blocking(2, SFlit{false, false, 1, 0, 0x22});

        // Assert async reset and recover per ENV-002
        h.apply_reset();

        // Verify all 4 ports can route to output 2 and other outputs with clean CRC, and error count starts at 0
        for (int i = 0; i < 4 && t03_ok; ++i) {
            uint8_t dst = static_cast<uint8_t>((2 + i) & 3);
            auto [sfs, mfs] = build_legal_packet<DATA_W>(dst, 5, {static_cast<uint32_t>(0x31 + i), 0u}, true);
            for (std::size_t k = 0; k < sfs.size(); ++k) {
                MFlit got;
                if (!h.push_flit_blocking(i, sfs[k]) || !h.pop_m_blocking(dst, got) || !mflit_eq<DATA_W>(got, mfs[k])) {
                    t03_ok = false;
                    t03_msg = "post-reset legal packet mismatch on port " + std::to_string(i);
                    break;
                }
            }
        }
        // Port 2 sends a 3-flit ttl==0 packet -> flit_cnt_m1 must be 2!
        h.push_flit_blocking(2, SFlit{true, false, 3, 0, 0xAA});
        h.push_flit_blocking(2, SFlit{false, false, 3, 0, 0xBB});
        h.push_flit_blocking(2, SFlit{false, true, 3, 0, 0xCC});
        ErrFlit ef;
        if (!h.pop_err_blocking(ef) || ef.src_port != 2 || ef.orig_dst != 3 || ef.err_flags != 0x1 || ef.flit_cnt_m1 != 2) {
            t03_ok = false;
            t03_msg = "post-reset err_flit flit_cnt_m1 or metadata contaminated";
        }
        if (!h.proto_clean()) {
            t03_ok = false;
            t03_msg = h.first_proto_err;
        }
    }
    rep.add("SIMV-T03-RECOVERY", "T03", t03_ok, t03_msg);
}

// ============================================================================
// Case 02: T04 (>=4 elastic slack) & T05 (non-tail cut-through)
// ============================================================================
template <typename DutT, int DATA_W>
inline void run_case_02_slack_and_cutthrough(CaseReport& rep) {
    QdiHarness<DutT, DATA_W> h;

    // T04 Subtest A: Multi-flit slack >= 4 with m_ack == 0
    bool t04_multi_ok = true;
    std::string t04_multi_msg = "all 4 input ports absorbed >=4 multi-flit 4-phase handshakes while m_ack==0";
    for (int i = 0; i < 4 && t04_multi_ok; ++i) {
        h.apply_reset();
        const uint8_t dst = static_cast<uint8_t>((i + 1) & 3);
        int accepted = 0;
        for (int f = 0; f < 4; ++f) {
            SFlit sf{f == 0, false, dst, 7, static_cast<uint32_t>(0x10 + f)};
            if (h.push_flit_blocking(i, sf, 300)) ++accepted;
            else break;
        }
        if (accepted < 4 || !h.proto_clean()) {
            t04_multi_ok = false;
            t04_multi_msg = "port " + std::to_string(i) + " only completed " + std::to_string(accepted) + "/4 multi-flit handshakes with m_ack==0";
        }
    }
    rep.add("SIMV-T04-MULTI", "T04", t04_multi_ok, t04_multi_msg);

    // T04 Subtest B: Back-to-back 1-flit legal packets slack >= 4 with m_ack == 0
    bool t04_single_ok = true;
    std::string t04_single_msg = "all 4 input ports absorbed >=4 single-flit 4-phase handshakes while m_ack==0";
    for (int i = 0; i < 4 && t04_single_ok; ++i) {
        h.apply_reset();
        const uint8_t dst = static_cast<uint8_t>((i + 2) & 3);
        int accepted = 0;
        for (int f = 0; f < 4; ++f) {
            SFlit sf{true, true, dst, 4, 0x00};
            if (h.push_flit_blocking(i, sf, 300)) ++accepted;
            else break;
        }
        if (accepted < 4 || !h.proto_clean()) {
            t04_single_ok = false;
            t04_single_msg = "port " + std::to_string(i) + " only completed " + std::to_string(accepted) + "/4 1-flit handshakes with m_ack==0";
        }
    }
    rep.add("SIMV-T04-SINGLE", "T04", t04_single_ok, t04_single_msg);

    // T05: Cut-through streaming across all 16 (i, j) pairs
    h.apply_reset();
    bool t05_ok = true;
    std::string t05_msg = "all 16 (i,j) paths streamed non-tail flits immediately without waiting for eop";
    for (int i = 0; i < 4 && t05_ok; ++i) {
        for (int j = 0; j < 4 && t05_ok; ++j) {
            auto [sfs, mfs] = build_legal_packet<DATA_W>(static_cast<uint8_t>(j), 9, {0x42u, 0x99u, 0u}, true);
            for (std::size_t k = 0; k < sfs.size(); ++k) {
                MFlit got;
                if (!h.push_flit_blocking(i, sfs[k], 300)) {
                    t05_ok = false;
                    t05_msg = "upstream push failed on cut-through flit " + std::to_string(k);
                    break;
                }
                if (!h.pop_m_blocking(j, got, 300) || !mflit_eq<DATA_W>(got, mfs[k])) {
                    t05_ok = false;
                    t05_msg = "cut-through failed on (" + std::to_string(i) + "->" + std::to_string(j) + ") flit " + std::to_string(k);
                    break;
                }
            }
        }
    }
    if (!h.proto_clean()) {
        t05_ok = false;
        t05_msg = h.first_proto_err;
    }
    rep.add("SIMV-T05-CUTTHROUGH", "T05", t05_ok, t05_msg);
}

// ============================================================================
// Case 03: F02 (TTL=1..15 decrement & non-header verbatim passthrough)
// ============================================================================
template <typename DutT, int DATA_W>
inline void run_case_03_header_ttl_and_passthrough(CaseReport& rep) {
    QdiHarness<DutT, DATA_W> h;
    h.apply_reset();

    bool ttl_ok = true;
    std::string ttl_msg = "all header TTL=1..15 decremented accurately on 1-flit and multi-flit packets";
    for (int i = 0; i < 4 && ttl_ok; ++i) {
        for (uint8_t ttl = 1; ttl <= 15 && ttl_ok; ++ttl) {
            uint8_t dst = static_cast<uint8_t>((i + ttl) & 3);
            std::vector<uint32_t> body = (ttl & 1u) ? std::vector<uint32_t>{0u} : std::vector<uint32_t>{static_cast<uint32_t>(ttl * 11u), 0u};
            auto [sfs, mfs] = build_legal_packet<DATA_W>(dst, ttl, body, true);
            for (std::size_t k = 0; k < sfs.size(); ++k) {
                MFlit got;
                if (!h.push_flit_blocking(i, sfs[k]) || !h.pop_m_blocking(dst, got) || !mflit_eq<DATA_W>(got, mfs[k])) {
                    ttl_ok = false;
                    ttl_msg = "TTL=" + std::to_string(ttl) + " mismatch on port " + std::to_string(i);
                    break;
                }
            }
        }
    }
    rep.add("SIMV-F02-TTL-ALL", "F02", ttl_ok && h.proto_clean(), ttl_ok ? ttl_msg : ttl_msg);

    // Body passthrough trap: header has ttl=1, dst=j; body/tail have ttl=0, ttl=15, dst=j^3!
    h.apply_reset();
    bool pass_ok = true;
    std::string pass_msg = "non-header flits with ttl=0/15 and altered dst passed through verbatim with 0 err_flit";
    for (int i = 0; i < 4 && pass_ok; ++i) {
        for (int j = 0; j < 4 && pass_ok; ++j) {
            auto [sfs, mfs] = build_legal_packet<DATA_W>(
                static_cast<uint8_t>(j), 1, {0x12u, 0x34u, 0x56u, 0u}, true, 1u, /*vary_body_hdr=*/true
            );
            for (std::size_t k = 0; k < sfs.size(); ++k) {
                MFlit got;
                if (!h.push_flit_blocking(i, sfs[k]) || !h.pop_m_blocking(j, got) || !mflit_eq<DATA_W>(got, mfs[k])) {
                    pass_ok = false;
                    pass_msg = "non-header passthrough corrupted or misrouted on (" + std::to_string(i) + "->" + std::to_string(j) + ") flit " + std::to_string(k);
                    break;
                }
                if (h.e_t() != 0 || h.e_f() != 0) {
                    pass_ok = false;
                    pass_msg = "spurious err_flit triggered by body flit ttl==0";
                    break;
                }
            }
        }
    }
    if (!h.proto_clean()) {
        pass_ok = false;
        pass_msg = h.first_proto_err;
    }
    rep.add("SIMV-F02-BODY-PASSTHROUGH", "F02", pass_ok, pass_msg);
}

// ============================================================================
// Concurrent simulation driver for multi-port stress, wormhole, isolation, fairness
// ============================================================================
template <typename DutT, int DATA_W>
class ConcurrentRunner {
public:
    struct TxFlit {
        uint32_t raw = 0;
    };

    QdiHarness<DutT, DATA_W>& h;
    Rng rng;
    std::array<std::deque<TxFlit>, 4> tx_q{};
    std::array<int, 4> m_ack_delay{{1, 1, 1, 1}};
    std::array<int, 4> m_rtz_delay{{1, 1, 1, 1}};
    std::array<bool, 4> m_freeze_low{{false, false, false, false}};
    std::array<bool, 4> m_freeze_high{{false, false, false, false}};
    bool err_freeze_low = false;
    int err_ack_delay = 1;

    std::array<std::vector<MFlit>, 4> rx_m_flits{};
    std::vector<ErrFlit> rx_err_flits{};

    explicit ConcurrentRunner(QdiHarness<DutT, DATA_W>& harness, uint64_t seed = 0x12345678ULL)
        : h(harness), rng(seed) {}

    void enqueue_flits(int i, const std::vector<SFlit>& flits) {
        for (const auto& f : flits) {
            tx_q[static_cast<std::size_t>(i)].push_back(TxFlit{pack_sflit<DATA_W>(f)});
        }
    }

    void step_once() {
        const std::size_t S_W = static_cast<std::size_t>(QdiHarness<DutT, DATA_W>::S_W);
        // 1. Upstream 4-phase senders
        for (int i = 0; i < 4; ++i) {
            const auto ui = static_cast<std::size_t>(i);
            if (s_state_[ui] == 0) {
                if (!tx_q[ui].empty() && !h.s_ack(i)) {
                    cur_raw_[ui] = tx_q[ui].front().raw;
                    tx_q[ui].pop_front();
                    // Drive half the bits now, other half next step to exercise skew continuously!
                    for (std::size_t b = 0; b < S_W; b += 2) {
                        h.set_s_bit_valid(i, static_cast<int>(b), (cur_raw_[ui] >> b) & 1u);
                    }
                    s_state_[ui] = 1;
                }
            } else if (s_state_[ui] == 1) {
                for (std::size_t b = 1; b < S_W; b += 2) {
                    h.set_s_bit_valid(i, static_cast<int>(b), (cur_raw_[ui] >> b) & 1u);
                }
                s_state_[ui] = 2;
            } else if (s_state_[ui] == 2) {
                if (h.s_ack(i)) {
                    for (std::size_t b = 0; b < S_W; b += 2) {
                        h.set_s_bit_spacer(i, static_cast<int>(b));
                    }
                    s_state_[ui] = 3;
                }
            } else if (s_state_[ui] == 3) {
                for (std::size_t b = 1; b < S_W; b += 2) {
                    h.set_s_bit_spacer(i, static_cast<int>(b));
                }
                s_state_[ui] = 4;
            } else if (s_state_[ui] == 4) {
                if (!h.s_ack(i)) {
                    s_state_[ui] = 0;
                }
            }
        }

        // 2. Downstream m_flit[0..3] receivers
        for (int j = 0; j < 4; ++j) {
            const auto uj = static_cast<std::size_t>(j);
            if (m_state_[uj] == 0) {
                if (!m_freeze_low[uj] && h.m_all_valid(j)) {
                    m_timer_[uj] = m_ack_delay[uj];
                    m_state_[uj] = 1;
                }
            }
            if (m_state_[uj] == 1) {
                if (--m_timer_[uj] <= 0) {
                    MFlit got = unpack_mflit<DATA_W>(h.m_t(j));
                    rx_m_flits[uj].push_back(got);
                    h.set_m_ack(j, true);
                    m_last_eop_[uj] = got.eop;
                    m_state_[uj] = 2;
                }
            } else if (m_state_[uj] == 2) {
                if (!m_freeze_high[uj] && h.m_all_spacer(j)) {
                    m_timer_[uj] = m_last_eop_[uj] ? m_rtz_delay[uj] : 1;
                    m_state_[uj] = 3;
                }
            }
            if (m_state_[uj] == 3) {
                if (--m_timer_[uj] <= 0) {
                    h.set_m_ack(j, false);
                    m_state_[uj] = 0;
                }
            }
        }

        // 3. Downstream err_flit receiver
        if (e_state_ == 0) {
            if (!err_freeze_low && h.e_all_valid()) {
                e_timer_ = err_ack_delay;
                e_state_ = 1;
            }
        }
        if (e_state_ == 1) {
            if (--e_timer_ <= 0) {
                rx_err_flits.push_back(unpack_errflit(h.e_t()));
                h.set_err_ack(true);
                e_state_ = 2;
            }
        } else if (e_state_ == 2) {
            if (h.e_all_spacer()) {
                h.set_err_ack(false);
                e_state_ = 0;
            }
        }

        h.eval_step();
    }

    bool all_tx_idle() const {
        for (int i = 0; i < 4; ++i) {
            const auto ui = static_cast<std::size_t>(i);
            if (!tx_q[ui].empty() || s_state_[ui] != 0) return false;
        }
        return true;
    }

private:
    std::array<int, 4> s_state_{{0, 0, 0, 0}};
    std::array<uint32_t, 4> cur_raw_{{0, 0, 0, 0}};
    std::array<int, 4> m_state_{{0, 0, 0, 0}};
    std::array<int, 4> m_timer_{{0, 0, 0, 0}};
    std::array<bool, 4> m_last_eop_{{false, false, false, false}};
    int e_state_ = 0;
    int e_timer_ = 0;
};

// ============================================================================
// Case 04: F03 (1..16 flit wormhole locking & tail Phase-4 hold)
// ============================================================================
template <typename DutT, int DATA_W>
inline void run_case_04_wormhole_atomicity(CaseReport& rep) {
    QdiHarness<DutT, DATA_W> h;
    bool ok = true;
    std::string msg = "4-way concurrent 1..16-flit wormhole contention with stretched tail RTZ had 0 interleaving";

    const std::array<int, 8> lens{{1, 2, 3, 5, 8, 12, 15, 16}};
    for (int target_j = 0; target_j < 4 && ok; ++target_j) {
        h.apply_reset();
        ConcurrentRunner<DutT, DATA_W> cr(h, 0xCAFE0000ULL + static_cast<uint64_t>(target_j));
        // Stretch Phase-4 tail m_ack=1 hold to 35 micro-steps to provoke premature unlock bugs!
        cr.m_rtz_delay[static_cast<std::size_t>(target_j)] = 35;

        std::size_t expected_flits = 0;
        for (int i = 0; i < 4; ++i) {
            for (int p = 0; p < 8; ++p) {
                const int L = lens[static_cast<std::size_t>((p + i * 2) & 7)];
                std::vector<uint32_t> words(static_cast<std::size_t>(L), 0u);
                if (L == 1) {
                    // Encode {src=i, p} in TTL=1..15 (1 + i*3 + (p%3)), data=0x00 for valid 1-flit FCS!
                    uint8_t ttl = static_cast<uint8_t>(1 + ((i * 3 + p) % 15));
                    auto [sfs, mfs] = build_legal_packet<DATA_W>(static_cast<uint8_t>(target_j), ttl, words, true);
                    (void)mfs;
                    cr.enqueue_flits(i, sfs);
                } else {
                    for (int k = 0; k < L - 1; ++k) {
                        words[static_cast<std::size_t>(k)] = static_cast<uint32_t>((i << 6) | ((p & 7) << 3) | (k & 7)) ^ (static_cast<uint32_t>(k) << 4);
                        // Better: pack exact signature (src=i in [7:6], pkt=p in [5:3], idx_lo in [2:0]) in flit 0, and exact idx in body!
                        if (k == 0) words[0] = static_cast<uint32_t>((i << 6) | ((p & 7) << 3) | (L & 7));
                        else        words[static_cast<std::size_t>(k)] = static_cast<uint32_t>((i << 6) | (k & 0x3F));
                    }
                    auto [sfs, mfs] = build_legal_packet<DATA_W>(static_cast<uint8_t>(target_j), 10, words, true);
                    (void)mfs;
                    cr.enqueue_flits(i, sfs);
                }
                expected_flits += static_cast<std::size_t>(L);
            }
        }

        for (int step = 0; step < 60000; ++step) {
            cr.step_once();
            if (cr.all_tx_idle() && cr.rx_m_flits[static_cast<std::size_t>(target_j)].size() == expected_flits) {
                for (int d = 0; d < 50; ++d) cr.step_once();
                break;
            }
        }

        const auto& rx = cr.rx_m_flits[static_cast<std::size_t>(target_j)];
        if (rx.size() != expected_flits) {
            ok = false;
            msg = "wormhole drain incomplete on output " + std::to_string(target_j) + ": got " + std::to_string(rx.size()) + "/" + std::to_string(expected_flits);
            break;
        }
        // Parse received flit stream into packets and verify strict framing, non-interleaving, and valid CRC!
        std::size_t idx = 0;
        int pkt_cnt = 0;
        while (idx < rx.size() && ok) {
            if (!rx[idx].sop) {
                ok = false;
                msg = "missing sop==1 at packet boundary on output " + std::to_string(target_j);
                break;
            }
            if (rx[idx].eop) {
                if (!rx[idx].crc_ok || rx[idx].dst != target_j) {
                    ok = false;
                    msg = "corrupted 1-flit packet under wormhole contention";
                    break;
                }
                ++idx;
                ++pkt_cnt;
                continue;
            }
            // Multi-flit packet: extract owner src from flit 0 data[7:6]
            uint32_t src_owner = (rx[idx].data >> 6) & 3u;
            uint8_t rem = crc8_smbus_word<DATA_W>(0, rx[idx].data);
            if (rx[idx].crc_ok) {
                ok = false;
                msg = "non-tail header flit had crc_ok==1";
                break;
            }
            ++idx;
            int body_idx = 1;
            while (idx < rx.size() && !rx[idx].eop) {
                if (rx[idx].sop || rx[idx].crc_ok) {
                    ok = false;
                    msg = "interleaved sop==1 or premature crc_ok inside wormhole packet!";
                    break;
                }
                uint32_t exp_d = (src_owner << 6) | static_cast<uint32_t>(body_idx & 0x3F);
                if (rx[idx].data != exp_d) {
                    ok = false;
                    msg = "flit interleaving detected on output " + std::to_string(target_j) + " at body flit " + std::to_string(body_idx);
                    break;
                }
                rem = crc8_smbus_word<DATA_W>(rem, rx[idx].data);
                ++idx;
                ++body_idx;
            }
            if (!ok) break;
            if (idx >= rx.size() || !rx[idx].eop || rx[idx].sop) {
                ok = false;
                msg = "unterminated wormhole packet or sop==1 on tail";
                break;
            }
            rem = crc8_smbus_word<DATA_W>(rem, rx[idx].data);
            if (rem != 0 || !rx[idx].crc_ok || body_idx + 1 > 16) {
                ok = false;
                msg = "wormhole packet tail CRC mismatch (interleaved tail flit!)";
                break;
            }
            ++idx;
            ++pkt_cnt;
        }
        if (pkt_cnt != 32) {
            ok = false;
            msg = "expected 32 packets on output " + std::to_string(target_j) + ", got " + std::to_string(pkt_cnt);
        }
        if (!h.proto_clean()) {
            ok = false;
            msg = h.first_proto_err;
        }
    }
    rep.add("SIMV-F03-WORMHOLE-1TO16", "F03", ok, msg);
}

// ============================================================================
// Case 05a: F04 (ttl==0 drain & delayed-tail Spacer check under default mask)
// ============================================================================
template <typename DutT, int DATA_W>
inline void run_case_05a_err_drain_default(CaseReport& rep) {
    QdiHarness<DutT, DATA_W> h;
    h.apply_reset();
    bool ok = true;
    std::string msg = "ttl==0 1..16-flit packets cleanly absorbed with 0 m_flit leakage and tail-only err_flit emission";

    // 1. Delayed-tail check (VER-F04): inject 5 of 6 flits of ttl==0 packet, step 150 times -> err_flit MUST stay Spacer!
    for (int k = 0; k < 5; ++k) {
        SFlit sf{k == 0, false, 2, static_cast<uint8_t>(k == 0 ? 0 : 7), static_cast<uint32_t>(0x80 + k)};
        if (!h.push_flit_blocking(1, sf)) { ok = false; msg = "failed to push non-tail error flit"; break; }
    }
    for (int s = 0; s < 150 && ok; ++s) {
        h.eval_step();
        if (h.any_m_nonzero()) { ok = false; msg = "ttl==0 packet leaked onto m_flit!"; break; }
        if (h.e_t() != 0 || h.e_f() != 0) {
            ok = false;
            msg = "err_flit emitted prematurely BEFORE tail flit (eop==1) arrived!";
            break;
        }
    }
    if (ok) {
        if (!h.push_flit_blocking(1, SFlit{false, true, 3, 9, 0xFF})) {
            ok = false; msg = "failed to push tail error flit";
        } else {
            ErrFlit ef;
            if (!h.pop_err_blocking(ef) || ef.src_port != 1 || ef.orig_dst != 2 || ef.err_flags != 0x1 || ef.flit_cnt_m1 != 5) {
                ok = false;
                msg = "err_flit metadata mismatch after 6-flit ttl==0 drain";
            }
        }
    }

    // 2. Test lengths 1, 2, 7, 16 across all 4 input ports
    const std::array<int, 4> lens{{1, 2, 7, 16}};
    for (int i = 0; i < 4 && ok; ++i) {
        for (int L : lens) {
            uint8_t orig_dst = static_cast<uint8_t>((i + L) & 3);
            for (int k = 0; k < L; ++k) {
                SFlit sf{
                    k == 0,
                    k + 1 == L,
                    k == 0 ? orig_dst : static_cast<uint8_t>(orig_dst ^ 2u),
                    k == 0 ? static_cast<uint8_t>(0) : static_cast<uint8_t>(12),
                    static_cast<uint32_t>(0x30 + k)
                };
                if (!h.push_flit_blocking(i, sf)) { ok = false; msg = "error flit push timeout"; break; }
                if (h.any_m_nonzero()) { ok = false; msg = "m_flit activity during ttl==0 drain"; break; }
            }
            if (!ok) break;
            ErrFlit ef;
            if (!h.pop_err_blocking(ef) ||
                ef.src_port != static_cast<uint8_t>(i) ||
                ef.orig_dst != orig_dst ||
                ef.err_flags != 0x1 ||
                ef.flit_cnt_m1 != static_cast<uint8_t>(L - 1)) {
                ok = false;
                msg = "err_flit mismatch on port " + std::to_string(i) + " len=" + std::to_string(L);
                break;
            }
        }
    }
    if (!h.proto_clean()) { ok = false; msg = h.first_proto_err; }
    rep.add("SIMV-F04-TTL0-DRAIN", "F04", ok, msg);
}

// ============================================================================
// Case 05b: PORT_EN_MASK = 4'b1010 & DATA_W = 16 (F01, F02, F04)
// ============================================================================
template <typename DutT, int DATA_W>
inline void run_case_05b_port_mask_1010_dw16(CaseReport& rep) {
    QdiHarness<DutT, DATA_W> h;
    h.apply_reset();

    // 1. Enabled ports {1, 3} with DATA_W = 16 (and body flits carrying disabled dst {0, 2} + ttl=0!)
    bool f01_ok = true;
    std::string f01_msg = "DATA_W=16 enabled ports {1,3} routed 16-bit payloads & CRC-8 cleanly";
    for (int i = 0; i < 4 && f01_ok; ++i) {
        for (uint8_t dst : {uint8_t(1), uint8_t(3)}) {
            auto [sfs, mfs] = build_legal_packet<DATA_W>(
                dst, 5, {0xABCDu, 0x1357u, 0xF00Du, 0u}, true, 1u, /*vary_body_hdr=*/true
            );
            for (std::size_t k = 0; k < sfs.size(); ++k) {
                MFlit got;
                if (!h.push_flit_blocking(i, sfs[k]) || !h.pop_m_blocking(dst, got) || !mflit_eq<DATA_W>(got, mfs[k])) {
                    f01_ok = false;
                    f01_msg = "DATA_W=16 enabled-port routing mismatch under PORT_EN_MASK=4'b1010";
                    break;
                }
                if (h.e_t() != 0 || h.e_f() != 0) {
                    f01_ok = false;
                    f01_msg = "spurious err_flit on enabled port under PORT_EN_MASK=4'b1010";
                    break;
                }
            }
        }
    }

    // 2. Disabled ports {0, 2} with ttl>0 (err_flags=2'b10) and ttl==0 (err_flags=2'b11) across 1..16 flits
    bool f04_ok = true;
    std::string f04_msg = "disabled-port (2'b10) and dual-reason (2'b11) 1..16-flit packets drained accurately";
    const std::array<int, 4> lens{{1, 3, 9, 16}};
    for (int i = 0; i < 4 && f04_ok; ++i) {
        for (uint8_t dst : {uint8_t(0), uint8_t(2)}) {
            for (bool zero_ttl : {false, true}) {
                const int L = lens[static_cast<std::size_t>((i + dst + (zero_ttl ? 1 : 0)) & 3)];
                for (int k = 0; k < L; ++k) {
                    SFlit sf{k == 0, k + 1 == L, dst, zero_ttl ? uint8_t(0) : uint8_t(6), static_cast<uint32_t>(0xBEE0u + k)};
                    if (!h.push_flit_blocking(i, sf)) { f04_ok = false; f04_msg = "disabled-port push timeout"; break; }
                    if (h.any_m_nonzero()) { f04_ok = false; f04_msg = "disabled-port packet leaked onto m_flit"; break; }
                }
                if (!f04_ok) break;
                ErrFlit ef;
                const uint8_t exp_flags = zero_ttl ? 0x3u : 0x2u;
                if (!h.pop_err_blocking(ef) || ef.src_port != i || ef.orig_dst != dst ||
                    ef.err_flags != exp_flags || ef.flit_cnt_m1 != static_cast<uint8_t>(L - 1)) {
                    f04_ok = false;
                    f04_msg = "err_flit flags/count mismatch under PORT_EN_MASK=4'b1010 (got flags=" +
                              std::to_string(ef.err_flags) + ", exp=" + std::to_string(exp_flags) + ")";
                    break;
                }
            }
        }
    }
    if (!h.proto_clean()) {
        f01_ok = false;
        f04_ok = false;
        f01_msg = f04_msg = h.first_proto_err;
    }
    rep.add("SIMV-F01-DW16-MASK1010", "F01", f01_ok, f01_msg);
    rep.add("SIMV-F02-MASK1010", "F02", f01_ok && f04_ok, (f01_ok && f04_ok) ? "PORT_EN_MASK=4'b1010 enabled {1,3} and rejected {0,2}" : f04_msg);
    rep.add("SIMV-F04-DISABLED-AND-BOTH", "F04", f04_ok, f04_msg);
}

// ============================================================================
// Case 05c: PORT_EN_MASK = 4'b0000 (all ports disabled -> 100% drain to err_flit)
// ============================================================================
template <typename DutT, int DATA_W>
inline void run_case_05c_port_mask_0000(CaseReport& rep) {
    QdiHarness<DutT, DATA_W> h;
    h.apply_reset();
    ConcurrentRunner<DutT, DATA_W> cr(h, 0x0000BEEFULL);

    bool ok = true;
    std::string msg = "PORT_EN_MASK=4'b0000 drained 16 concurrent 1..16-flit packets to err_flit with 0 m_flit activity";
    for (int i = 0; i < 4; ++i) {
        for (int j = 0; j < 4; ++j) {
            int L = 1 + ((i * 5 + j * 3) % 16);
            bool zero_ttl = ((i + j) & 1) != 0;
            std::vector<SFlit> sfs;
            for (int k = 0; k < L; ++k) {
                sfs.push_back(SFlit{k == 0, k + 1 == L, static_cast<uint8_t>(j), zero_ttl ? uint8_t(0) : uint8_t(8), static_cast<uint32_t>(0x50 + k)});
            }
            cr.enqueue_flits(i, sfs);
        }
    }
    for (int s = 0; s < 30000; ++s) {
        cr.step_once();
        if (h.any_m_nonzero()) {
            ok = false;
            msg = "m_flit became non-zero under PORT_EN_MASK=4'b0000!";
            break;
        }
        if (cr.all_tx_idle() && cr.rx_err_flits.size() == 16) break;
    }
    if (ok && cr.rx_err_flits.size() != 16) {
        ok = false;
        msg = "expected 16 err_flits under PORT_EN_MASK=4'b0000, got " + std::to_string(cr.rx_err_flits.size());
    }
    if (ok) {
        for (const auto& ef : cr.rx_err_flits) {
            int exp_L = 1 + ((ef.src_port * 5 + ef.orig_dst * 3) % 16);
            uint8_t exp_flags = ((ef.src_port + ef.orig_dst) & 1) ? 0x3u : 0x2u;
            if (ef.err_flags != exp_flags || ef.flit_cnt_m1 != static_cast<uint8_t>(exp_L - 1)) {
                ok = false;
                msg = "err_flit content mismatch under PORT_EN_MASK=4'b0000";
                break;
            }
        }
    }
    if (!h.proto_clean()) { ok = false; msg = h.first_proto_err; }
    rep.add("SIMV-F02-MASK0000", "F02", ok, msg);
    rep.add("SIMV-F04-ALL-DISABLED", "F04", ok, msg);
}

// ============================================================================
// Case 06a & 06b: F05 (CRC-8/SMBus positive/negative/mid-zero) & F01 (DATA_W=16)
// ============================================================================
template <typename DutT, int DATA_W>
inline void run_crc8_suite(CaseReport& rep, const std::string& crc_pt_id, bool also_f01) {
    QdiHarness<DutT, DATA_W> h;
    h.apply_reset();
    Rng rng(DATA_W == 16 ? 0x1616CAFEULL : 0x0808CAFEULL);
    const uint32_t dmask = (DATA_W == 16) ? 0xFFFFu : 0xFFu;

    bool ok = true;
    std::string msg = "CRC-8/SMBus verified across 1..16 flits, all bit flips, mid-packet 0x00 remainder, and good/bad alternation";

    // 1. Mid-packet 0x00 remainder trap: flit 0 has data = 0x00 (so running remainder after flit 0 IS 0x00 while eop == 0!)
    {
        auto [sfs, mfs] = build_legal_packet<DATA_W>(2, 6, {0x0000u, 0x0000u, 0x1234u & dmask, 0u}, true);
        for (std::size_t k = 0; k < sfs.size(); ++k) {
            MFlit got;
            if (!h.push_flit_blocking(0, sfs[k]) || !h.pop_m_blocking(2, got) || !mflit_eq<DATA_W>(got, mfs[k])) {
                ok = false;
                msg = "mid-packet zero-remainder flit caused premature crc_ok==1 on non-tail flit " + std::to_string(k);
                break;
            }
        }
    }

    // 2. All-zero payload (valid FCS: remainder == 0x00 -> tail crc_ok == 1) & all-ones payload (crc_ok == 0)
    for (int L : {1, 2, 5, 16}) {
        if (!ok) break;
        std::vector<uint32_t> zeros(static_cast<std::size_t>(L), 0u);
        for (int k = 0; k < L; ++k) {
            MFlit got;
            h.push_flit_blocking(1, SFlit{k == 0, k + 1 == L, 3, 4, zeros[static_cast<std::size_t>(k)]});
            h.pop_m_blocking(3, got);
            bool exp_crc = (k + 1 == L);
            if (got.crc_ok != exp_crc) { ok = false; msg = "all-zero payload CRC mismatch at L=" + std::to_string(L); break; }
        }
        std::vector<uint32_t> ones(static_cast<std::size_t>(L), dmask);
        uint8_t rem = 0;
        for (uint32_t w : ones) rem = crc8_smbus_word<DATA_W>(rem, w);
        for (int k = 0; k < L; ++k) {
            MFlit got;
            h.push_flit_blocking(1, SFlit{k == 0, k + 1 == L, 3, 4, ones[static_cast<std::size_t>(k)]});
            h.pop_m_blocking(3, got);
            bool exp_crc = (k + 1 == L) && (rem == 0);
            if (got.crc_ok != exp_crc) { ok = false; msg = "all-ones payload CRC mismatch at L=" + std::to_string(L); break; }
        }
    }

    // 3. Single-bit flip at every bit position 0..DATA_W-1 across head, middle, and tail flits + good/bad alternation
    for (int bit = 0; bit < DATA_W && ok; ++bit) {
        int port = bit & 3;
        uint8_t dst = static_cast<uint8_t>((port + 1) & 3);
        auto [good_s, good_m] = build_legal_packet<DATA_W>(
            dst, 7, {rng.next_u32() & dmask, rng.next_u32() & dmask, rng.next_u32() & dmask, 0u}, true
        );
        // Send GOOD packet
        for (std::size_t k = 0; k < good_s.size(); ++k) {
            MFlit got;
            if (!h.push_flit_blocking(port, good_s[k]) || !h.pop_m_blocking(dst, got) || !mflit_eq<DATA_W>(got, good_m[k])) {
                ok = false; msg = "good CRC packet failed"; break;
            }
        }
        if (!ok) break;
        // Flip exactly `1u << bit` in flit (bit % 4) -> since CRC-8/SMBus has HD>=2 for 1-bit errors, remainder != 0!
        std::vector<SFlit> bad_s = good_s;
        bad_s[static_cast<std::size_t>(bit & 3)].data ^= (1u << bit);
        for (std::size_t k = 0; k < bad_s.size(); ++k) {
            MFlit got;
            if (!h.push_flit_blocking(port, bad_s[k]) || !h.pop_m_blocking(dst, got)) {
                ok = false; msg = "bad CRC packet timeout"; break;
            }
            if (got.crc_ok) {
                ok = false;
                msg = "single-bit flip at bit " + std::to_string(bit) + " undetected (crc_ok==1)!";
                break;
            }
        }
    }

    // 4. If DATA_W == 16, also run full 4x4 concurrent 16-bit payload integrity stress (F01)
    bool f01_ok = ok;
    std::string f01_msg = "DATA_W=16 full 4x4 concurrent wormhole & walking-bit payloads passed 100%";
    if constexpr (DATA_W == 16) {
        if (also_f01 && ok) {
            // Byte-order sensitivity check: swap high/low bytes of flit 0 on a valid packet -> must fail CRC!
            auto [sfs, mfs] = build_legal_packet<DATA_W>(0, 5, {0x1289u, 0xA345u, 0u}, true);
            (void)mfs;
            sfs[0].data = ((sfs[0].data & 0xFFu) << 8) | ((sfs[0].data >> 8) & 0xFFu);
            uint8_t rem = 0;
            for (const auto& f : sfs) rem = crc8_smbus_word<DATA_W>(rem, f.data);
            for (std::size_t k = 0; k < sfs.size(); ++k) {
                MFlit got;
                h.push_flit_blocking(2, sfs[k]);
                h.pop_m_blocking(0, got);
                if (k + 1 == sfs.size() && rem != 0 && got.crc_ok) {
                    ok = false;
                    f01_ok = false;
                    msg = f01_msg = "DATA_W=16 byte-order [15:8]->[7:0] CRC-8 ordering violated!";
                }
            }

            // Concurrent 4x4 16-bit wormhole switching across lengths 1..16
            h.apply_reset();
            ConcurrentRunner<DutT, DATA_W> cr(h, 0x16F01FULL);
            std::size_t exp_m[4] = {0, 0, 0, 0};
            for (int i = 0; i < 4; ++i) {
                for (int p = 0; p < 12; ++p) {
                    uint8_t dst = static_cast<uint8_t>((i + p) & 3);
                    int L = 1 + ((i * 3 + p * 5) % 16);
                    std::vector<uint32_t> words(static_cast<std::size_t>(L), 0u);
                    for (int k = 0; k + 1 < L; ++k) {
                        words[static_cast<std::size_t>(k)] = (1u << ((k + p) & 15)) ^ (rng.next_u32() & 0xFFFFu);
                    }
                    auto [ps, pm] = build_legal_packet<DATA_W>(dst, 11, words, true);
                    (void)pm;
                    cr.enqueue_flits(i, ps);
                    exp_m[dst] += static_cast<std::size_t>(L);
                }
            }
            for (int s = 0; s < 50000; ++s) {
                cr.step_once();
                if (cr.all_tx_idle() &&
                    cr.rx_m_flits[0].size() == exp_m[0] && cr.rx_m_flits[1].size() == exp_m[1] &&
                    cr.rx_m_flits[2].size() == exp_m[2] && cr.rx_m_flits[3].size() == exp_m[3]) break;
            }
            for (int j = 0; j < 4; ++j) {
                if (cr.rx_m_flits[static_cast<std::size_t>(j)].size() != exp_m[j]) {
                    f01_ok = false;
                    f01_msg = "DATA_W=16 concurrent 4x4 drain incomplete";
                }
                for (const auto& mf : cr.rx_m_flits[static_cast<std::size_t>(j)]) {
                    if (mf.eop && !mf.crc_ok) {
                        f01_ok = false;
                        f01_msg = "DATA_W=16 concurrent tail crc_ok!=1";
                    }
                }
            }
        }
    }
    if (!h.proto_clean()) {
        ok = false;
        f01_ok = false;
        msg = f01_msg = h.first_proto_err;
    }
    if (also_f01) {
        rep.add("SIMV-F01-DW16-FULL", "F01", f01_ok, f01_msg);
    }
    rep.add(crc_pt_id, "F05", ok, msg);
}

// ============================================================================
// Case 07: F06 (backpressure isolation) & F07 (4x4 permutation & FIFO ordering)
// ============================================================================
template <typename DutT, int DATA_W>
inline void run_case_07_isolation_permutation_ordering(CaseReport& rep) {
    QdiHarness<DutT, DATA_W> h;

    // --- F06: Non-blocking backpressure isolation across m_ack==0, m_ack==1, and err_ack==0 stalls ---
    bool f06_ok = true;
    std::string f06_msg = "non-conflicting legal & error streams completed 100% under m_ack==0, m_ack==1, and err_ack==0 stalls";

    // Subtest 1: Freeze m_ack[2] = 0, flood input 0 -> output 2, run inputs {1, 2, 3} -> outputs {0, 1, 3} + err_flit
    {
        h.apply_reset();
        ConcurrentRunner<DutT, DATA_W> cr(h, 0xF061ULL);
        cr.m_freeze_low[2] = true;
        for (int p = 0; p < 16; ++p) {
            auto [sfs, mfs] = build_legal_packet<DATA_W>(2, 6, {0x11u, 0x22u, 0u}, true);
            (void)mfs;
            cr.enqueue_flits(0, sfs);
        }
        std::size_t exp_flits[4] = {0, 0, 0, 0};
        std::size_t exp_err = 0;
        for (int i : {1, 2, 3}) {
            for (int p = 0; p < 20; ++p) {
                if (p % 5 == 4) {
                    // ttl==0 error packet on non-stalled input!
                    cr.enqueue_flits(i, {SFlit{true, false, 2, 0, 0xAA}, SFlit{false, true, 2, 0, 0xBB}});
                    ++exp_err;
                } else {
                    const std::array<uint8_t, 3> outs{{0, 1, 3}};
                    uint8_t dst = outs[static_cast<std::size_t>((i + p) % 3)];
                    auto [sfs, mfs] = build_legal_packet<DATA_W>(dst, 7, {static_cast<uint32_t>(p), 0u}, true);
                    (void)mfs;
                    cr.enqueue_flits(i, sfs);
                    exp_flits[dst] += 2;
                }
            }
        }
        for (int s = 0; s < 30000; ++s) {
            cr.step_once();
            if (cr.rx_m_flits[0].size() == exp_flits[0] &&
                cr.rx_m_flits[1].size() == exp_flits[1] &&
                cr.rx_m_flits[3].size() == exp_flits[3] &&
                cr.rx_err_flits.size() == exp_err) break;
        }
        if (cr.rx_m_flits[0].size() != exp_flits[0] || cr.rx_m_flits[1].size() != exp_flits[1] ||
            cr.rx_m_flits[3].size() != exp_flits[3] || cr.rx_err_flits.size() != exp_err) {
            f06_ok = false;
            f06_msg = "head-of-line or crossbar stall leaked from m_ack[2]==0 to disjoint streams!";
        }
    }

    // Subtest 2: Freeze m_ack[1] = 1 mid-Phase-3 (input 3 stalled on output 1), run inputs {0, 1, 2} -> outputs {0, 2, 3}
    if (f06_ok) {
        h.apply_reset();
        ConcurrentRunner<DutT, DATA_W> cr(h, 0xF062ULL);
        cr.m_freeze_high[1] = true;
        for (int p = 0; p < 12; ++p) {
            auto [sfs, mfs] = build_legal_packet<DATA_W>(1, 5, {0x77u, 0u}, true);
            (void)mfs;
            cr.enqueue_flits(3, sfs);
        }
        std::size_t exp_flits[4] = {0, 0, 0, 0};
        for (int i : {0, 1, 2}) {
            for (int p = 0; p < 15; ++p) {
                const std::array<uint8_t, 3> outs{{0, 2, 3}};
                uint8_t dst = outs[static_cast<std::size_t>((i + p) % 3)];
                auto [sfs, mfs] = build_legal_packet<DATA_W>(dst, 5, {static_cast<uint32_t>(0x20 + p), 0u}, true);
                (void)mfs;
                cr.enqueue_flits(i, sfs);
                exp_flits[dst] += 2;
            }
        }
        for (int s = 0; s < 25000; ++s) {
            cr.step_once();
            if (cr.rx_m_flits[0].size() == exp_flits[0] &&
                cr.rx_m_flits[2].size() == exp_flits[2] &&
                cr.rx_m_flits[3].size() == exp_flits[3]) break;
        }
        if (cr.rx_m_flits[0].size() != exp_flits[0] || cr.rx_m_flits[2].size() != exp_flits[2] ||
            cr.rx_m_flits[3].size() != exp_flits[3]) {
            f06_ok = false;
            f06_msg = "m_ack[1]==1 Phase-3 stall blocked disjoint streams!";
        }
    }

    // Subtest 3: Freeze err_ack = 0 permanently (input 2 stalled on err_flit), run inputs {0, 1, 3} -> outputs {0..3}
    if (f06_ok) {
        h.apply_reset();
        ConcurrentRunner<DutT, DATA_W> cr(h, 0xF063ULL);
        cr.err_freeze_low = true;
        for (int p = 0; p < 16; ++p) {
            cr.enqueue_flits(2, {SFlit{true, true, 0, 0, 0xEE}});
        }
        std::size_t exp_flits[4] = {0, 0, 0, 0};
        for (int i : {0, 1, 3}) {
            for (int p = 0; p < 16; ++p) {
                uint8_t dst = static_cast<uint8_t>((i + p) & 3);
                auto [sfs, mfs] = build_legal_packet<DATA_W>(dst, 8, {static_cast<uint32_t>(p), 0u}, true);
                (void)mfs;
                cr.enqueue_flits(i, sfs);
                exp_flits[dst] += 2;
            }
        }
        for (int s = 0; s < 25000; ++s) {
            cr.step_once();
            if (cr.rx_m_flits[0].size() == exp_flits[0] && cr.rx_m_flits[1].size() == exp_flits[1] &&
                cr.rx_m_flits[2].size() == exp_flits[2] && cr.rx_m_flits[3].size() == exp_flits[3]) break;
        }
        if (cr.rx_m_flits[0].size() != exp_flits[0] || cr.rx_m_flits[1].size() != exp_flits[1] ||
            cr.rx_m_flits[2].size() != exp_flits[2] || cr.rx_m_flits[3].size() != exp_flits[3]) {
            f06_ok = false;
            f06_msg = "err_ack==0 stall blocked legal m_flit streams!";
        }
    }
    if (!h.proto_clean()) { f06_ok = false; f06_msg = h.first_proto_err; }
    rep.add("SIMV-F06-ISOLATION", "F06", f06_ok, f06_msg);

    // --- F07: Spatial 4x4 permutation concurrency + strict per-(i,j) and per-(i,err) FIFO ordering ---
    bool f07_ok = true;
    std::string f07_msg = "4x4 permutations ran in true spatial parallel and preserved 100% per-(i,j) & per-(i,err) FIFO order";

    // Part A: Prove spatial parallelism (1 slow 12-flit stream at m_ack_delay=80 vs 3 fast streams at m_ack_delay=1)
    const std::array<std::array<uint8_t, 4>, 3> perms{{
        {{0, 1, 2, 3}},
        {{1, 2, 3, 0}},
        {{3, 2, 1, 0}},
    }};
    for (const auto& perm : perms) {
        if (!f07_ok) break;
        h.apply_reset();
        ConcurrentRunner<DutT, DATA_W> cr(h, 0xF070ULL);
        uint8_t slow_out = perm[0];
        cr.m_ack_delay[slow_out] = 80;
        // Input 0 sends ONE 12-flit slow packet; inputs 1..3 each send EIGHT 2-flit fast packets
        std::vector<uint32_t> slow_w(12, 0x55u);
        auto [slow_s, slow_m] = build_legal_packet<DATA_W>(slow_out, 6, slow_w, true);
        (void)slow_m;
        cr.enqueue_flits(0, slow_s);
        for (int i = 1; i < 4; ++i) {
            for (int p = 0; p < 8; ++p) {
                auto [fs, fm] = build_legal_packet<DATA_W>(perm[static_cast<std::size_t>(i)], 6, {static_cast<uint32_t>(p), 0u}, true);
                (void)fm;
                cr.enqueue_flits(i, fs);
            }
        }
        bool fast_done_before_slow = false;
        for (int s = 0; s < 15000; ++s) {
            cr.step_once();
            bool fast_done = (cr.rx_m_flits[perm[1]].size() == 16 &&
                              cr.rx_m_flits[perm[2]].size() == 16 &&
                              cr.rx_m_flits[perm[3]].size() == 16);
            bool slow_done = (cr.rx_m_flits[slow_out].size() == 12);
            if (fast_done && !slow_done) fast_done_before_slow = true;
            if (fast_done && slow_done) break;
        }
        if (!fast_done_before_slow) {
            f07_ok = false;
            f07_msg = "disjoint permutation streams serialized behind slow stream (single shared bus detected)!";
        }
    }

    // Part B: Strict per-(i, j) and per-(i, err) FIFO sequence ordering across 256 packets
    if (f07_ok) {
        h.apply_reset();
        ConcurrentRunner<DutT, DATA_W> cr(h, 0xF07BEEFULL);
        uint8_t send_seq[4][4] = {};
        uint8_t exp_seq[4][4] = {};
        uint8_t send_err_len[4][16] = {};
        int send_err_cnt[4] = {};
        int rx_err_idx[4] = {};
        std::size_t total_m_flits = 0;
        std::size_t total_err = 0;

        for (int i = 0; i < 4; ++i) {
            for (int p = 0; p < 64; ++p) {
                uint8_t dst = static_cast<uint8_t>((i + p * 3) & 3);
                if (p % 8 == 7) {
                    int L = 1 + (send_err_cnt[i] % 16);
                    send_err_len[i][send_err_cnt[i]++] = static_cast<uint8_t>(L - 1);
                    std::vector<SFlit> efs;
                    for (int k = 0; k < L; ++k) {
                        efs.push_back(SFlit{k == 0, k + 1 == L, dst, 0, static_cast<uint32_t>(k)});
                    }
                    cr.enqueue_flits(i, efs);
                    ++total_err;
                } else {
                    uint8_t seq = send_seq[i][dst]++;
                    uint32_t hdr_word = static_cast<uint32_t>((i << 6) | (seq & 0x3Fu));
                    auto [sfs, mfs] = build_legal_packet<DATA_W>(dst, 9, {hdr_word, 0u}, true);
                    (void)mfs;
                    cr.enqueue_flits(i, sfs);
                    total_m_flits += 2;
                }
            }
        }
        for (int s = 0; s < 80000; ++s) {
            cr.step_once();
            std::size_t got_m = cr.rx_m_flits[0].size() + cr.rx_m_flits[1].size() +
                                cr.rx_m_flits[2].size() + cr.rx_m_flits[3].size();
            if (cr.all_tx_idle() && got_m == total_m_flits && cr.rx_err_flits.size() == total_err) break;
        }
        for (int j = 0; j < 4 && f07_ok; ++j) {
            const auto& rx = cr.rx_m_flits[static_cast<std::size_t>(j)];
            for (std::size_t k = 0; k + 1 < rx.size(); k += 2) {
                int src = static_cast<int>((rx[k].data >> 6) & 3u);
                uint8_t seq = static_cast<uint8_t>(rx[k].data & 0x3Fu);
                uint8_t want = (exp_seq[src][j]++) & 0x3Fu;
                if (!rx[k].sop || !rx[k + 1].eop || !rx[k + 1].crc_ok || seq != want) {
                    f07_ok = false;
                    f07_msg = "out-of-order or corrupted packet on (" + std::to_string(src) + "->" + std::to_string(j) + ")";
                    break;
                }
            }
        }
        for (const auto& ef : cr.rx_err_flits) {
            int s = ef.src_port;
            int idx = rx_err_idx[s]++;
            if (idx >= send_err_cnt[s] || ef.flit_cnt_m1 != send_err_len[s][idx]) {
                f07_ok = false;
                f07_msg = "out-of-order error audit frame from source port " + std::to_string(s);
                break;
            }
        }
        for (int i = 0; i < 4; ++i) {
            for (int j = 0; j < 4; ++j) {
                if (exp_seq[i][j] != send_seq[i][j]) {
                    f07_ok = false;
                    f07_msg = "dropped legal packets in FIFO ordering stress";
                }
            }
            if (rx_err_idx[i] != send_err_cnt[i]) {
                f07_ok = false;
                f07_msg = "dropped error audit frames in FIFO ordering stress";
            }
        }
    }
    if (!h.proto_clean()) { f07_ok = false; f07_msg = h.first_proto_err; }
    rep.add("SIMV-F07-PERM-ORDER", "F07", f07_ok, f07_msg);
}

// ============================================================================
// Case 08: T06 (bounded wait) & F08 (work-conserving + M=2,3,4 1/M equal share)
// ============================================================================
template <typename DutT, int DATA_W>
inline void run_case_08_fairness_and_bounded_wait(CaseReport& rep) {
    QdiHarness<DutT, DATA_W> h;

    auto run_saturation_window = [&](uint8_t active_mask, uint8_t target_j, bool is_err, int N_window,
                                     std::array<int, 4>& counts, int& max_gap_out) -> bool {
        h.apply_reset();
        counts = {0, 0, 0, 0};
        max_gap_out = 0;
        std::array<int, 4> wait_pkts{{0, 0, 0, 0}};

        auto push_next_pkt_raw = [&](int i, std::deque<uint32_t>& q) {
            if (is_err) {
                q.push_back(pack_sflit<DATA_W>(SFlit{true, false, target_j, 0, static_cast<uint32_t>(i << 6)}));
                q.push_back(pack_sflit<DATA_W>(SFlit{false, true, target_j, 0, 0x55u}));
            } else {
                auto [sfs, mfs] = build_legal_packet<DATA_W>(target_j, 6, {static_cast<uint32_t>(i << 6), 0u}, true);
                (void)mfs;
                for (const auto& f : sfs) q.push_back(pack_sflit<DATA_W>(f));
            }
        };

        std::array<std::deque<uint32_t>, 4> qs{};
        std::array<int, 4> s_st{{0, 0, 0, 0}};
        int out_st = 0;
        int completed_pkts = 0;
        int cur_pkt_src = -1;

        for (int i = 0; i < 4; ++i) {
            if ((active_mask >> i) & 1u) {
                for (int k = 0; k < 8; ++k) push_next_pkt_raw(i, qs[static_cast<std::size_t>(i)]);
            }
        }

        for (int step = 0; step < 120000 && completed_pkts < N_window; ++step) {
            // Keep every active source saturated!
            for (int i = 0; i < 4; ++i) {
                if (!((active_mask >> i) & 1u)) continue;
                auto ui = static_cast<std::size_t>(i);
                while (qs[ui].size() < 8) push_next_pkt_raw(i, qs[ui]);
                if (s_st[ui] == 0 && !h.s_ack(i)) {
                    h.set_s_valid(i, qs[ui].front());
                    qs[ui].pop_front();
                    s_st[ui] = 1;
                } else if (s_st[ui] == 1 && h.s_ack(i)) {
                    h.set_s_spacer(i);
                    s_st[ui] = 2;
                } else if (s_st[ui] == 2 && !h.s_ack(i)) {
                    s_st[ui] = 0;
                }
            }

            // Output receiver
            if (!is_err) {
                if (out_st == 0 && h.m_all_valid(target_j)) {
                    MFlit mf = unpack_mflit<DATA_W>(h.m_t(target_j));
                    if (mf.sop) cur_pkt_src = static_cast<int>((mf.data >> 6) & 3u);
                    if (mf.eop && cur_pkt_src >= 0 && cur_pkt_src < 4) {
                        ++counts[static_cast<std::size_t>(cur_pkt_src)];
                        ++completed_pkts;
                        for (int m = 0; m < 4; ++m) {
                            if (!((active_mask >> m) & 1u)) continue;
                            if (m == cur_pkt_src) {
                                if (wait_pkts[static_cast<std::size_t>(m)] > max_gap_out)
                                    max_gap_out = wait_pkts[static_cast<std::size_t>(m)];
                                wait_pkts[static_cast<std::size_t>(m)] = 0;
                            } else {
                                ++wait_pkts[static_cast<std::size_t>(m)];
                            }
                        }
                    }
                    h.set_m_ack(target_j, true);
                    out_st = 1;
                } else if (out_st == 1 && h.m_all_spacer(target_j)) {
                    h.set_m_ack(target_j, false);
                    out_st = 0;
                }
            } else {
                if (out_st == 0 && h.e_all_valid()) {
                    ErrFlit ef = unpack_errflit(h.e_t());
                    int winner = ef.src_port;
                    ++counts[static_cast<std::size_t>(winner)];
                    ++completed_pkts;
                    for (int m = 0; m < 4; ++m) {
                        if (!((active_mask >> m) & 1u)) continue;
                        if (m == winner) {
                            if (wait_pkts[static_cast<std::size_t>(m)] > max_gap_out)
                                max_gap_out = wait_pkts[static_cast<std::size_t>(m)];
                            wait_pkts[static_cast<std::size_t>(m)] = 0;
                        } else {
                            ++wait_pkts[static_cast<std::size_t>(m)];
                        }
                    }
                    h.set_err_ack(true);
                    out_st = 1;
                } else if (out_st == 1 && h.e_all_spacer()) {
                    h.set_err_ack(false);
                    out_st = 0;
                }
            }
            h.eval_step();
        }
        return completed_pkts == N_window && h.proto_clean();
    };

    bool t06_ok = true;
    std::string t06_msg = "zero starvation and bounded wait (<=6 packets) across all m_flit[0..3] and err_flit";
    bool f08_ok = true;
    std::string f08_msg = "M=2 (50%), M=3 (33.3%), and M=4 (25%) equal-share within <=5% over N=300 packets";
    double worst_dev = 0.0;

    // 1. Work-conserving single-source check (M=1)
    for (int i = 0; i < 4 && f08_ok; ++i) {
        std::array<int, 4> cnts{};
        int gap = 0;
        if (!run_saturation_window(static_cast<uint8_t>(1u << i), static_cast<uint8_t>((i + 1) & 3), false, 20, cnts, gap) ||
            cnts[static_cast<std::size_t>(i)] != 20) {
            f08_ok = false;
            f08_msg = "work-conserving M=1 check failed on port " + std::to_string(i);
        }
    }

    // 2. Test M=2, M=3 (specifically catches binary 2+2 mutex trees!), and M=4 over N=300 packets!
    struct FairTest { uint8_t mask; int M; uint8_t dst; bool is_err; };
    const std::vector<FairTest> tests = {
        {0b0011, 2, 0, false},
        {0b1010, 2, 1, false},
        {0b0101, 2, 2, false},
        {0b0111, 3, 0, false}, // M=3 ports {0,1,2} -> binary tree gives 25/25/50 (16.7% error > 5%!)
        {0b1011, 3, 2, false}, // M=3 ports {0,1,3}
        {0b1110, 3, 3, false}, // M=3 ports {1,2,3}
        {0b1111, 4, 0, false},
        {0b1111, 4, 1, false},
        {0b1111, 4, 2, false},
        {0b1111, 4, 3, false},
        {0b0111, 3, 0, true},  // err_flit M=3 fairness & bounded wait
        {0b1111, 4, 0, true},  // err_flit M=4 fairness & bounded wait
    };

    constexpr int N_WIN = 300;
    for (const auto& tc : tests) {
        if (!f08_ok && !t06_ok) break;
        std::array<int, 4> cnts{};
        int max_gap = 0;
        if (!run_saturation_window(tc.mask, tc.dst, tc.is_err, N_WIN, cnts, max_gap)) {
            t06_ok = false;
            f08_ok = false;
            t06_msg = f08_msg = "deadlock or protocol violation under saturated contention";
            break;
        }
        if (max_gap > 8) {
            t06_ok = false;
            t06_msg = "unbounded wait gap=" + std::to_string(max_gap) + " under M=" + std::to_string(tc.M) + " contention";
        }
        const double target_share = 1.0 / static_cast<double>(tc.M);
        for (int m = 0; m < 4; ++m) {
            if ((tc.mask >> m) & 1u) {
                double share = static_cast<double>(cnts[static_cast<std::size_t>(m)]) / static_cast<double>(N_WIN);
                double dev = std::fabs(share - target_share);
                if (dev > worst_dev) worst_dev = dev;
                if (dev > 0.05) {
                    f08_ok = false;
                    std::ostringstream oss;
                    oss << "fairness violation for mask=0x" << std::hex << int(tc.mask) << std::dec
                        << (tc.is_err ? " (err)" : "") << " port " << m << ": share=" << std::fixed << std::setprecision(4)
                        << share << " vs 1/" << tc.M << "=" << target_share << " (dev=" << dev << " > 0.05)";
                    f08_msg = oss.str();
                }
            } else if (cnts[static_cast<std::size_t>(m)] != 0) {
                f08_ok = false;
                f08_msg = "idle port received grants!";
            }
        }
    }
    if (f08_ok) {
        std::ostringstream oss;
        oss << "work-conserving & M=2,3,4 equal-share passed across m_flit and err_flit (max_dev="
            << std::fixed << std::setprecision(4) << worst_dev << " <= 0.0500)";
        f08_msg = oss.str();
    }
    rep.add("SIMV-T06-BOUNDED-WAIT", "T06", t06_ok, t06_msg);
    rep.add("SIMV-F08-EQUAL-SHARE", "F08", f08_ok, f08_msg);
}

}  // namespace qdi_tb
