#pragma once

#include "verilated.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

namespace qdi_tb {

struct PointRec {
    std::string id;
    std::string feature;
    bool pass;
    std::string detail;
};

class CaseReport {
public:
    explicit CaseReport(std::string name) : case_name_(std::move(name)) {}

    void add(const std::string& id, const std::string& feature, bool ok, const std::string& detail) {
        points_.push_back(PointRec{id, feature, ok, detail});
        if (!ok) all_ok_ = false;
    }

    bool ok() const { return all_ok_ && !points_.empty(); }

    static std::string json_escape(const std::string& s) {
        std::ostringstream oss;
        for (unsigned char c : s) {
            switch (c) {
                case '"':  oss << "\\\""; break;
                case '\\': oss << "\\\\"; break;
                case '\n': oss << "\\n"; break;
                case '\r': oss << "\\r"; break;
                case '\t': oss << "\\t"; break;
                default:
                    if (c < 0x20) {
                        char buf[8];
                        std::snprintf(buf, sizeof(buf), "\\u%04x", static_cast<unsigned>(c));
                        oss << buf;
                    } else {
                        oss << static_cast<char>(c);
                    }
            }
        }
        return oss.str();
    }

    bool write_json(const std::string& path) const {
        std::ofstream ofs(path, std::ios::out | std::ios::trunc);
        if (!ofs) return false;
        ofs << "{\n  \"case\": \"" << json_escape(case_name_) << "\",\n"
            << "  \"ok\": " << (ok() ? "true" : "false") << ",\n"
            << "  \"points\": [\n";
        for (std::size_t i = 0; i < points_.size(); ++i) {
            const auto& p = points_[i];
            ofs << "    {\"id\": \"" << json_escape(p.id)
                << "\", \"feature\": \"" << json_escape(p.feature)
                << "\", \"result\": \"" << (p.pass ? "pass" : "fail")
                << "\", \"detail\": \"" << json_escape(p.detail) << "\"}";
            if (i + 1 < points_.size()) ofs << ",";
            ofs << "\n";
        }
        ofs << "  ]\n}\n";
        return ofs.good();
    }

private:
    std::string case_name_;
    std::vector<PointRec> points_;
    bool all_ok_ = true;
};

// Overloaded bit accessors for CData / SData / IData / QData / VlWide<N>
inline uint32_t port_get_bit(uint8_t v, int bit) { return (v >> bit) & 1u; }
inline uint32_t port_get_bit(uint16_t v, int bit) { return (v >> bit) & 1u; }
inline uint32_t port_get_bit(uint32_t v, int bit) { return (v >> bit) & 1u; }
inline uint32_t port_get_bit(uint64_t v, int bit) { return static_cast<uint32_t>((v >> bit) & 1ULL); }
template <std::size_t N>
inline uint32_t port_get_bit(const VlWide<N>& w, int bit) {
    return (w[static_cast<std::size_t>(bit >> 5)] >> (bit & 31)) & 1u;
}

inline void port_set_bit(uint8_t& v, int bit, uint32_t b) {
    if (b) v = static_cast<uint8_t>(v | (1u << bit));
    else   v = static_cast<uint8_t>(v & ~(1u << bit));
}
inline void port_set_bit(uint16_t& v, int bit, uint32_t b) {
    if (b) v = static_cast<uint16_t>(v | (1u << bit));
    else   v = static_cast<uint16_t>(v & ~(1u << bit));
}
inline void port_set_bit(uint32_t& v, int bit, uint32_t b) {
    if (b) v |= (1u << bit);
    else   v &= ~(1u << bit);
}
inline void port_set_bit(uint64_t& v, int bit, uint32_t b) {
    if (b) v |= (1ULL << bit);
    else   v &= ~(1ULL << bit);
}
template <std::size_t N>
inline void port_set_bit(VlWide<N>& w, int bit, uint32_t b) {
    const std::size_t idx = static_cast<std::size_t>(bit >> 5);
    const uint32_t mask = (1u << (bit & 31));
    if (b) w[idx] |= mask;
    else   w[idx] &= ~mask;
}

inline void port_zero(uint8_t& v) { v = 0; }
inline void port_zero(uint16_t& v) { v = 0; }
inline void port_zero(uint32_t& v) { v = 0; }
inline void port_zero(uint64_t& v) { v = 0; }
template <std::size_t N>
inline void port_zero(VlWide<N>& w) {
    for (std::size_t i = 0; i < N; ++i) w[i] = 0;
}

template <typename PortT>
inline uint32_t port_get_slice(const PortT& p, int lo, int width) {
    uint32_t out = 0;
    for (int b = 0; b < width; ++b) {
        if (port_get_bit(p, lo + b)) out |= (1u << b);
    }
    return out;
}

template <typename PortT>
inline void port_set_slice(PortT& p, int lo, int width, uint32_t val) {
    for (int b = 0; b < width; ++b) {
        port_set_bit(p, lo + b, (val >> b) & 1u);
    }
}

// Reference CRC-8/SMBus: poly=0x07, init=0x00, MSB-first, RefIn=false, RefOut=false, XorOut=0x00
inline uint8_t crc8_smbus_byte(uint8_t crc, uint8_t data) {
    uint8_t c = static_cast<uint8_t>(crc ^ data);
    for (int b = 0; b < 8; ++b) {
        if (c & 0x80u) c = static_cast<uint8_t>((c << 1) ^ 0x07u);
        else           c = static_cast<uint8_t>(c << 1);
    }
    return c;
}

template <int DATA_W>
inline uint8_t crc8_smbus_word(uint8_t crc, uint32_t word) {
    if constexpr (DATA_W == 8) {
        return crc8_smbus_byte(crc, static_cast<uint8_t>(word & 0xFFu));
    } else {
        uint8_t c = crc8_smbus_byte(crc, static_cast<uint8_t>((word >> 8) & 0xFFu));
        return crc8_smbus_byte(c, static_cast<uint8_t>(word & 0xFFu));
    }
}

// Compute the 8-bit or 16-bit tail word whose final CRC-8/SMBus remainder is 0x00!
template <int DATA_W>
inline uint32_t make_valid_fcs_tail(uint8_t running_crc, uint8_t pad_hi_byte = 0x5Au) {
    if constexpr (DATA_W == 8) {
        // Since crc8_smbus_byte(running_crc, tail) == crc8_smbus_byte(0, running_crc ^ tail) == 0 iff tail == running_crc!
        return static_cast<uint32_t>(running_crc);
    } else {
        uint8_t mid = crc8_smbus_byte(running_crc, pad_hi_byte);
        return (static_cast<uint32_t>(pad_hi_byte) << 8) | static_cast<uint32_t>(mid);
    }
}

struct SFlit {
    bool sop = false;
    bool eop = false;
    uint8_t dst = 0;
    uint8_t ttl = 1;
    uint32_t data = 0;
};

struct MFlit {
    bool crc_ok = false;
    bool sop = false;
    bool eop = false;
    uint8_t dst = 0;
    uint8_t ttl = 0;
    uint32_t data = 0;
};

struct ErrFlit {
    uint8_t src_port = 0;
    uint8_t orig_dst = 0;
    uint8_t err_flags = 0;
    uint8_t flit_cnt_m1 = 0;
};

template <int DATA_W>
inline uint32_t pack_sflit(const SFlit& f) {
    const uint32_t dmask = (DATA_W == 16) ? 0xFFFFu : 0xFFu;
    uint32_t v = (f.data & dmask);
    v |= (static_cast<uint32_t>(f.ttl & 0xFu) << DATA_W);
    v |= (static_cast<uint32_t>(f.dst & 0x3u) << (DATA_W + 4));
    v |= (static_cast<uint32_t>(f.eop ? 1u : 0u) << (DATA_W + 6));
    v |= (static_cast<uint32_t>(f.sop ? 1u : 0u) << (DATA_W + 7));
    return v;
}

template <int DATA_W>
inline MFlit unpack_mflit(uint32_t raw) {
    const uint32_t dmask = (DATA_W == 16) ? 0xFFFFu : 0xFFu;
    MFlit m;
    m.data   = raw & dmask;
    m.ttl    = static_cast<uint8_t>((raw >> DATA_W) & 0xFu);
    m.dst    = static_cast<uint8_t>((raw >> (DATA_W + 4)) & 0x3u);
    m.eop    = ((raw >> (DATA_W + 6)) & 1u) != 0;
    m.sop    = ((raw >> (DATA_W + 7)) & 1u) != 0;
    m.crc_ok = ((raw >> (DATA_W + 8)) & 1u) != 0;
    return m;
}

inline ErrFlit unpack_errflit(uint32_t raw) {
    ErrFlit e;
    e.flit_cnt_m1 = static_cast<uint8_t>(raw & 0xFu);
    e.err_flags   = static_cast<uint8_t>((raw >> 4) & 0x3u);
    e.orig_dst    = static_cast<uint8_t>((raw >> 6) & 0x3u);
    e.src_port    = static_cast<uint8_t>((raw >> 8) & 0x3u);
    return e;
}

template <int DATA_W>
inline std::pair<std::vector<SFlit>, std::vector<MFlit>> build_legal_packet(
    uint8_t dst,
    uint8_t ttl,
    const std::vector<uint32_t>& body_words,
    bool valid_fcs = true,
    uint32_t bad_xor = 1u,
    bool vary_body_hdr = false
) {
    const uint32_t dmask = (DATA_W == 16) ? 0xFFFFu : 0xFFu;
    std::vector<uint32_t> words = body_words;
    uint8_t rem = 0;
    for (std::size_t k = 0; k + 1 < words.size(); ++k) {
        words[k] &= dmask;
        rem = crc8_smbus_word<DATA_W>(rem, words[k]);
    }
    uint32_t tail_w = make_valid_fcs_tail<DATA_W>(rem, static_cast<uint8_t>((words.back() >> 8) & 0xFFu));
    if (!valid_fcs) {
        tail_w ^= (bad_xor & dmask);
        if (crc8_smbus_word<DATA_W>(rem, tail_w) == 0) {
            tail_w ^= 1u;
        }
    }
    words.back() = tail_w & dmask;
    uint8_t final_rem = crc8_smbus_word<DATA_W>(rem, words.back());

    std::vector<SFlit> s_out;
    std::vector<MFlit> m_out;
    const std::size_t L = words.size();
    for (std::size_t k = 0; k < L; ++k) {
        const bool is_sop = (k == 0);
        const bool is_eop = (k + 1 == L);
        uint8_t f_dst = dst;
        uint8_t f_ttl = ttl;
        if (!is_sop && vary_body_hdr) {
            f_dst = static_cast<uint8_t>(dst ^ 3u);
            f_ttl = (k & 1u) ? 0u : 15u;
        }
        SFlit sf{is_sop, is_eop, f_dst, f_ttl, words[k]};
        MFlit mf{
            is_eop && (final_rem == 0),
            is_sop,
            is_eop,
            f_dst,
            is_sop ? static_cast<uint8_t>(ttl - 1u) : f_ttl,
            words[k]
        };
        s_out.push_back(sf);
        m_out.push_back(mf);
    }
    return {s_out, m_out};
}

template <int DATA_W>
inline bool mflit_eq(const MFlit& a, const MFlit& b) {
    return a.crc_ok == b.crc_ok && a.sop == b.sop && a.eop == b.eop &&
           a.dst == b.dst && a.ttl == b.ttl && a.data == b.data;
}

// Deterministic xorshift64* PRNG
class Rng {
public:
    explicit Rng(uint64_t seed = 0x9E3779B97F4A7C15ULL) : s_(seed ? seed : 1ULL) {}
    uint64_t next64() {
        uint64_t x = s_;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        s_ = x;
        return x * 2685821657736338717ULL;
    }
    uint32_t next_u32() { return static_cast<uint32_t>(next64() >> 32); }
    int range(int lo, int hi) {
        if (hi <= lo) return lo;
        return lo + static_cast<int>(next_u32() % static_cast<uint32_t>(hi - lo + 1));
    }
private:
    uint64_t s_;
};

// Cycle/micro-step QDI Test Harness with continuous T01/T02 protocol invariant monitoring
template <typename DutT, int DATA_W>
class QdiHarness {
public:
    static constexpr int S_W = DATA_W + 8;
    static constexpr int M_W = DATA_W + 9;
    static constexpr int E_W = 10;
    static constexpr uint32_t S_ALL = (1u << S_W) - 1u;
    static constexpr uint32_t M_ALL = (1u << M_W) - 1u;
    static constexpr uint32_t E_ALL = (1u << E_W) - 1u;

    DutT dut;
    uint64_t steps = 0;

    // Continuous protocol counters
    uint64_t code11_errs = 0;
    uint64_t mono_errs = 0;
    uint64_t sack_errs = 0;
    uint64_t rst_errs = 0;
    std::string first_proto_err;
    bool monitor_enabled = true;

    QdiHarness() {
        dut.rst_n = 0;
        port_zero(dut.s_flit_t);
        port_zero(dut.s_flit_f);
        dut.m_ack = 0;
        dut.err_ack = 0;
        dut.eval();
        capture_prev();
        prev_valid_ = true;
    }

    void record_proto_err(const std::string& msg) {
        if (first_proto_err.empty()) first_proto_err = msg;
    }

    void eval_step() {
        dut.eval();
        ++steps;
        if (monitor_enabled) {
            check_invariants();
        }
        capture_prev();
        prev_valid_ = true;
    }

    void apply_reset(int hold_steps = 4, int release_steps = 4) {
        monitor_enabled = false;
        dut.rst_n = 0;
        dut.eval();
        // Verify immediate async reset silence even before zeroing inputs if desired by caller;
        // here implement clean ENV-002 reset sequence:
        port_zero(dut.s_flit_t);
        port_zero(dut.s_flit_f);
        dut.m_ack = 0;
        dut.err_ack = 0;
        for (int k = 0; k < hold_steps; ++k) {
            dut.eval();
            if (dut.s_ack != 0 || any_m_nonzero() || dut.err_flit_t != 0 || dut.err_flit_f != 0) {
                ++rst_errs;
                record_proto_err("non-zero output during rst_n=0");
            }
        }
        dut.rst_n = 1;
        for (int k = 0; k < release_steps; ++k) {
            dut.eval();
        }
        capture_prev();
        prev_valid_ = true;
        monitor_enabled = true;
    }

    bool any_m_nonzero() const {
        for (int j = 0; j < 4; ++j) {
            if (m_t(j) != 0 || m_f(j) != 0) return true;
        }
        return false;
    }

    uint32_t s_t(int i) const { return port_get_slice(dut.s_flit_t, i * S_W, S_W); }
    uint32_t s_f(int i) const { return port_get_slice(dut.s_flit_f, i * S_W, S_W); }
    uint32_t m_t(int j) const { return port_get_slice(dut.m_flit_t, j * M_W, M_W); }
    uint32_t m_f(int j) const { return port_get_slice(dut.m_flit_f, j * M_W, M_W); }
    uint32_t e_t() const { return dut.err_flit_t & E_ALL; }
    uint32_t e_f() const { return dut.err_flit_f & E_ALL; }

    bool s_ack(int i) const { return ((dut.s_ack >> i) & 1u) != 0; }
    bool m_ack(int j) const { return ((dut.m_ack >> j) & 1u) != 0; }
    void set_m_ack(int j, bool v) { port_set_bit(dut.m_ack, j, v ? 1u : 0u); }
    void set_err_ack(bool v) { dut.err_ack = v ? 1u : 0u; }

    bool m_all_valid(int j) const { return (m_t(j) ^ m_f(j)) == M_ALL && (m_t(j) & m_f(j)) == 0; }
    bool m_all_spacer(int j) const { return (m_t(j) | m_f(j)) == 0; }
    bool e_all_valid() const { return (e_t() ^ e_f()) == E_ALL && (e_t() & e_f()) == 0; }
    bool e_all_spacer() const { return (e_t() | e_f()) == 0; }

    void set_s_spacer(int i) {
        port_set_slice(dut.s_flit_t, i * S_W, S_W, 0u);
        port_set_slice(dut.s_flit_f, i * S_W, S_W, 0u);
    }

    void set_s_valid(int i, uint32_t raw) {
        port_set_slice(dut.s_flit_t, i * S_W, S_W, raw & S_ALL);
        port_set_slice(dut.s_flit_f, i * S_W, S_W, (~raw) & S_ALL);
    }

    void set_s_bit_valid(int i, int b, uint32_t bit_val) {
        if (bit_val & 1u) {
            port_set_bit(dut.s_flit_t, i * S_W + b, 1u);
            port_set_bit(dut.s_flit_f, i * S_W + b, 0u);
        } else {
            port_set_bit(dut.s_flit_t, i * S_W + b, 0u);
            port_set_bit(dut.s_flit_f, i * S_W + b, 1u);
        }
    }

    void set_s_bit_spacer(int i, int b) {
        port_set_bit(dut.s_flit_t, i * S_W + b, 0u);
        port_set_bit(dut.s_flit_f, i * S_W + b, 0u);
    }

    //Blocking single-port helper when no other ports need concurrent stepping
    bool push_flit_blocking(int i, const SFlit& flit, int max_steps = 500) {
        uint32_t raw = pack_sflit<DATA_W>(flit);
        set_s_valid(i, raw);
        int g = 0;
        while (!s_ack(i) && g < max_steps) { eval_step(); ++g; }
        if (!s_ack(i)) return false;
        set_s_spacer(i);
        g = 0;
        while (s_ack(i) && g < max_steps) { eval_step(); ++g; }
        return !s_ack(i);
    }

    bool pop_m_blocking(int j, MFlit& out, int max_steps = 500) {
        int g = 0;
        while (!m_all_valid(j) && g < max_steps) { eval_step(); ++g; }
        if (!m_all_valid(j)) return false;
        out = unpack_mflit<DATA_W>(m_t(j));
        set_m_ack(j, true);
        g = 0;
        while (!m_all_spacer(j) && g < max_steps) { eval_step(); ++g; }
        if (!m_all_spacer(j)) return false;
        set_m_ack(j, false);
        eval_step();
        return true;
    }

    bool pop_err_blocking(ErrFlit& out, int max_steps = 500) {
        int g = 0;
        while (!e_all_valid() && g < max_steps) { eval_step(); ++g; }
        if (!e_all_valid()) return false;
        out = unpack_errflit(e_t());
        set_err_ack(true);
        g = 0;
        while (!e_all_spacer() && g < max_steps) { eval_step(); ++g; }
        if (!e_all_spacer()) return false;
        set_err_ack(false);
        eval_step();
        return true;
    }

    bool proto_clean() const {
        return code11_errs == 0 && mono_errs == 0 && sack_errs == 0;
    }

private:
    bool prev_valid_ = false;
    uint8_t prev_rst_n_ = 0;
    uint8_t prev_s_ack_ = 0;
    uint8_t prev_m_ack_ = 0;
    uint8_t prev_e_ack_ = 0;
    std::array<uint32_t, 4> prev_m_t_{};
    std::array<uint32_t, 4> prev_m_f_{};
    uint32_t prev_e_t_ = 0;
    uint32_t prev_e_f_ = 0;

    void capture_prev() {
        prev_rst_n_ = dut.rst_n & 1u;
        prev_s_ack_ = dut.s_ack & 0xFu;
        prev_m_ack_ = dut.m_ack & 0xFu;
        prev_e_ack_ = dut.err_ack & 1u;
        for (int j = 0; j < 4; ++j) {
            prev_m_t_[static_cast<std::size_t>(j)] = m_t(j);
            prev_m_f_[static_cast<std::size_t>(j)] = m_f(j);
        }
        prev_e_t_ = e_t();
        prev_e_f_ = e_f();
    }

    void check_invariants() {
        if ((dut.rst_n & 1u) == 0) {
            if (dut.s_ack != 0 || any_m_nonzero() || e_t() != 0 || e_f() != 0) {
                ++rst_errs;
                record_proto_err("outputs not Spacer/0 while rst_n==0");
            }
            return;
        }
        for (int j = 0; j < 4; ++j) {
            if ((m_t(j) & m_f(j)) != 0) {
                ++code11_errs;
                record_proto_err("illegal 2'b11 codeword on m_flit");
            }
        }
        if ((e_t() & e_f()) != 0) {
            ++code11_errs;
            record_proto_err("illegal 2'b11 codeword on err_flit");
        }
        if (!prev_valid_ || prev_rst_n_ == 0) return;

        for (int i = 0; i < 4; ++i) {
            bool pa = ((prev_s_ack_ >> i) & 1u) != 0;
            bool ca = s_ack(i);
            if (!pa && ca) {
                if ((s_t(i) ^ s_f(i)) != S_ALL) {
                    ++sack_errs;
                    record_proto_err("s_ack rose before all s_flit bits were valid");
                }
            }
            if (pa && !ca) {
                if ((s_t(i) | s_f(i)) != 0) {
                    ++sack_errs;
                    record_proto_err("s_ack fell before all s_flit bits returned to Spacer");
                }
            }
        }
        for (int j = 0; j < 4; ++j) {
            bool pa = ((prev_m_ack_ >> j) & 1u) != 0;
            bool ca = m_ack(j);
            uint32_t pt = prev_m_t_[static_cast<std::size_t>(j)];
            uint32_t pf = prev_m_f_[static_cast<std::size_t>(j)];
            if (!pa && !ca) {
                if (((m_t(j) & pt) != pt) || ((m_f(j) & pf) != pf)) {
                    ++mono_errs;
                    record_proto_err("m_flit dropped valid rail while m_ack==0");
                }
            }
            if (pa && ca) {
                if (((m_t(j) & ~pt) != 0) || ((m_f(j) & ~pf) != 0)) {
                    ++mono_errs;
                    record_proto_err("m_flit asserted rail during RTZ while m_ack==1");
                }
            }
        }
        bool pea = prev_e_ack_ != 0;
        bool cea = (dut.err_ack & 1u) != 0;
        if (!pea && !cea) {
            if (((e_t() & prev_e_t_) != prev_e_t_) || ((e_f() & prev_e_f_) != prev_e_f_)) {
                ++mono_errs;
                record_proto_err("err_flit dropped valid rail while err_ack==0");
            }
        }
        if (pea && cea) {
            if (((e_t() & ~prev_e_t_) != 0) || ((e_f() & ~prev_e_f_) != 0)) {
                ++mono_errs;
                record_proto_err("err_flit asserted rail during RTZ while err_ack==1");
            }
        }
    }
};

}  // namespace qdi_tb
