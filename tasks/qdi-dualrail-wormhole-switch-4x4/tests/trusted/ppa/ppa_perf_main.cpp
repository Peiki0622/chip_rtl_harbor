#include "Vdut_ppa.h"
#include "qdi_tb_common.hpp"

#include <array>
#include <cstdint>
#include <cstring>
#include <deque>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

namespace {

using qdi_tb::MFlit;
using qdi_tb::SFlit;
using qdi_tb::build_legal_packet;
using qdi_tb::pack_sflit;
using qdi_tb::port_get_slice;
using qdi_tb::port_set_bit;
using qdi_tb::port_set_slice;
using qdi_tb::port_zero;
using qdi_tb::unpack_mflit;

constexpr int DATA_W = 8;
constexpr int S_W = 16;
constexpr int M_W = 17;
constexpr uint32_t S_ALL = 0xFFFFu;
constexpr uint32_t M_ALL = 0x1FFFFu;
constexpr uint32_t E_ALL = 0x3FFu;

inline void hop_step(Vdut_ppa& d, uint64_t& hops, bool& bad_code11) {
    d.ppa_hop_clk = 0;
    d.eval();
    d.ppa_hop_clk = 1;
    d.eval();
    ++hops;
    if (d.rst_n) {
        for (int j = 0; j < 4; ++j) {
            uint32_t mt = port_get_slice(d.m_flit_t, j * M_W, M_W);
            uint32_t mf = port_get_slice(d.m_flit_f, j * M_W, M_W);
            if ((mt & mf) != 0) bad_code11 = true;
        }
        if (((d.err_flit_t & d.err_flit_f) & E_ALL) != 0) bad_code11 = true;
    }
}

inline void reset_dut(Vdut_ppa& d) {
    d.rst_n = 0;
    port_zero(d.s_flit_t);
    port_zero(d.s_flit_f);
    d.m_ack = 0;
    d.err_ack = 0;
    uint64_t dummy = 0;
    bool bad = false;
    for (int k = 0; k < 8; ++k) hop_step(d, dummy, bad);
    d.rst_n = 1;
    for (int k = 0; k < 8; ++k) hop_step(d, dummy, bad);
}

bool write_perf_json(const std::string& path, bool ok, uint64_t p1, uint64_t p2, const std::string& err) {
    std::ofstream ofs(path, std::ios::out | std::ios::trunc);
    if (!ofs) return false;
    uint64_t total = p1 + p2;
    ofs << "{\n"
        << "  \"ok\": " << (ok ? "true" : "false") << ",\n"
        << "  \"phase1_steps\": " << p1 << ",\n"
        << "  \"phase2_steps\": " << p2 << ",\n"
        << "  \"perf_steps\": " << total << ",\n"
        << "  \"error\": \"" << qdi_tb::CaseReport::json_escape(err) << "\"\n"
        << "}\n";
    return ofs.good();
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    std::string out_path;
    for (int i = 1; i < argc; ++i) {
        if (std::strcmp(argv[i], "--out") == 0 && i + 1 < argc) {
            out_path = argv[++i];
        }
    }
    if (out_path.empty()) {
        std::cerr << "Usage: " << argv[0] << " --out <json>\n";
        return 2;
    }

    Vdut_ppa dut;
    bool bad_code11 = false;

    // ========================================================================
    // Phase 1: Lightly-loaded sequential cut-through latency across all 16 (i,j)
    // ========================================================================
    reset_dut(dut);
    uint64_t phase1_hops = 0;
    const std::array<int, 4> p1_lens{{1, 2, 4, 8}};
    for (int i = 0; i < 4; ++i) {
        for (int j = 0; j < 4; ++j) {
            int L = p1_lens[static_cast<std::size_t>((i + j) & 3)];
            std::vector<uint32_t> words(static_cast<std::size_t>(L), 0u);
            for (int k = 0; k + 1 < L; ++k) words[static_cast<std::size_t>(k)] = static_cast<uint32_t>(0x30 + k + j);
            auto [sfs, mfs] = build_legal_packet<DATA_W>(static_cast<uint8_t>(j), 7, words, true);

            std::size_t tx_idx = 0;
            int s_st = 0;
            int m_st = 0;
            std::size_t rx_cnt = 0;
            uint64_t guard = 0;
            while ((tx_idx < sfs.size() || s_st != 0 || rx_cnt < mfs.size() || m_st != 0) && guard < 20000) {
                if (s_st == 0 && tx_idx < sfs.size() && (((dut.s_ack >> i) & 1u) == 0)) {
                    uint32_t raw = pack_sflit<DATA_W>(sfs[tx_idx++]);
                    port_set_slice(dut.s_flit_t, i * S_W, S_W, raw & S_ALL);
                    port_set_slice(dut.s_flit_f, i * S_W, S_W, (~raw) & S_ALL);
                    s_st = 1;
                } else if (s_st == 1 && (((dut.s_ack >> i) & 1u) != 0)) {
                    port_set_slice(dut.s_flit_t, i * S_W, S_W, 0u);
                    port_set_slice(dut.s_flit_f, i * S_W, S_W, 0u);
                    s_st = 2;
                } else if (s_st == 2 && (((dut.s_ack >> i) & 1u) == 0)) {
                    s_st = 0;
                }

                uint32_t mt = port_get_slice(dut.m_flit_t, j * M_W, M_W);
                uint32_t mf = port_get_slice(dut.m_flit_f, j * M_W, M_W);
                if (m_st == 0 && ((mt ^ mf) == M_ALL)) {
                    MFlit got = unpack_mflit<DATA_W>(mt);
                    if (rx_cnt >= mfs.size() || !qdi_tb::mflit_eq<DATA_W>(got, mfs[rx_cnt])) {
                        write_perf_json(out_path, false, 0, 0, "Phase 1 packet mismatch");
                        return 0;
                    }
                    ++rx_cnt;
                    port_set_bit(dut.m_ack, j, 1u);
                    m_st = 1;
                } else if (m_st == 1 && ((mt | mf) == 0)) {
                    port_set_bit(dut.m_ack, j, 0u);
                    m_st = 0;
                }
                hop_step(dut, phase1_hops, bad_code11);
                ++guard;
            }
            if (guard >= 20000 || bad_code11) {
                write_perf_json(out_path, false, 0, 0, "Phase 1 timeout or 2'b11 violation");
                return 0;
            }
        }
    }

    // ========================================================================
    // Phase 2: Sustained 4x4 concurrent wormhole + contention + error burst
    // ========================================================================
    reset_dut(dut);
    uint64_t phase2_hops = 0;
    std::array<std::deque<uint32_t>, 4> tx_q{};
    std::array<std::size_t, 4> exp_m_flits{{0, 0, 0, 0}};
    std::size_t exp_err_frames = 0;

    for (int i = 0; i < 4; ++i) {
        for (int p = 0; p < 24; ++p) {
            uint8_t dst = static_cast<uint8_t>((i + p) & 3);
            if (p % 6 == 5) {
                int L = 1 + (p % 4);
                for (int k = 0; k < L; ++k) {
                    tx_q[static_cast<std::size_t>(i)].push_back(
                        pack_sflit<DATA_W>(SFlit{k == 0, k + 1 == L, dst, 0, static_cast<uint32_t>(0x80 + k)})
                    );
                }
                ++exp_err_frames;
            } else {
                int L = p1_lens[static_cast<std::size_t>((i + p) & 3)];
                std::vector<uint32_t> words(static_cast<std::size_t>(L), 0u);
                for (int k = 0; k + 1 < L; ++k) {
                    words[static_cast<std::size_t>(k)] = static_cast<uint32_t>((i << 6) ^ (p * 5 + k));
                }
                auto [sfs, mfs] = build_legal_packet<DATA_W>(dst, 9, words, true);
                (void)mfs;
                for (const auto& sf : sfs) {
                    tx_q[static_cast<std::size_t>(i)].push_back(pack_sflit<DATA_W>(sf));
                }
                exp_m_flits[dst] += static_cast<std::size_t>(L);
            }
        }
    }

    std::array<int, 4> s_st{{0, 0, 0, 0}};
    std::array<int, 4> m_st{{0, 0, 0, 0}};
    std::array<std::size_t, 4> got_m{{0, 0, 0, 0}};
    int e_st = 0;
    std::size_t got_err = 0;
    uint64_t guard2 = 0;

    while (guard2 < 500000) {
        bool all_done = (got_err == exp_err_frames) && (e_st == 0);
        for (int k = 0; k < 4; ++k) {
            auto uk = static_cast<std::size_t>(k);
            if (!tx_q[uk].empty() || s_st[uk] != 0 || got_m[uk] != exp_m_flits[uk] || m_st[uk] != 0) {
                all_done = false;
            }
        }
        if (all_done) break;

        for (int i = 0; i < 4; ++i) {
            auto ui = static_cast<std::size_t>(i);
            bool sa = ((dut.s_ack >> i) & 1u) != 0;
            if (s_st[ui] == 0 && !tx_q[ui].empty() && !sa) {
                uint32_t raw = tx_q[ui].front();
                tx_q[ui].pop_front();
                port_set_slice(dut.s_flit_t, i * S_W, S_W, raw & S_ALL);
                port_set_slice(dut.s_flit_f, i * S_W, S_W, (~raw) & S_ALL);
                s_st[ui] = 1;
            } else if (s_st[ui] == 1 && sa) {
                port_set_slice(dut.s_flit_t, i * S_W, S_W, 0u);
                port_set_slice(dut.s_flit_f, i * S_W, S_W, 0u);
                s_st[ui] = 2;
            } else if (s_st[ui] == 2 && !sa) {
                s_st[ui] = 0;
            }
        }

        for (int j = 0; j < 4; ++j) {
            auto uj = static_cast<std::size_t>(j);
            uint32_t mt = port_get_slice(dut.m_flit_t, j * M_W, M_W);
            uint32_t mf = port_get_slice(dut.m_flit_f, j * M_W, M_W);
            if (m_st[uj] == 0 && ((mt ^ mf) == M_ALL)) {
                MFlit got = unpack_mflit<DATA_W>(mt);
                if (got.eop && !got.crc_ok) {
                    write_perf_json(out_path, false, 0, 0, "Phase 2 tail crc_ok!=1");
                    return 0;
                }
                ++got_m[uj];
                port_set_bit(dut.m_ack, j, 1u);
                m_st[uj] = 1;
            } else if (m_st[uj] == 1 && ((mt | mf) == 0)) {
                port_set_bit(dut.m_ack, j, 0u);
                m_st[uj] = 0;
            }
        }

        uint32_t et = dut.err_flit_t & E_ALL;
        uint32_t ef = dut.err_flit_f & E_ALL;
        if (e_st == 0 && ((et ^ ef) == E_ALL)) {
            ++got_err;
            dut.err_ack = 1u;
            e_st = 1;
        } else if (e_st == 1 && ((et | ef) == 0)) {
            dut.err_ack = 0u;
            e_st = 0;
        }

        hop_step(dut, phase2_hops, bad_code11);
        ++guard2;
    }

    if (guard2 >= 500000 || bad_code11) {
        write_perf_json(out_path, false, 0, 0, "Phase 2 timeout or 2'b11 violation");
        return 0;
    }
    if (!write_perf_json(out_path, true, phase1_hops, phase2_hops, "")) {
        return 2;
    }
    return 0;
}
