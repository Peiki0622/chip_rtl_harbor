// Multi-clock testbench environment, protocol monitors, BFMs, and golden scoreboards
// for `async_2phase_handshake_bridge`.
// Compiles cleanly under C++17 with `-Wall -Wextra -Werror`.
#pragma once

#include "Vdut.h"
#include "async_clock_engine.hpp"
#include "case_api.hpp"

#include <array>
#include <cstdint>
#include <deque>
#include <sstream>
#include <string>
#include <vector>

#ifndef P_DATA_W
#define P_DATA_W 32
#endif
#ifndef P_CHAN_CAP
#define P_CHAN_CAP 8
#endif

namespace bridge_tb {

constexpr unsigned kDataW   = static_cast<unsigned>(P_DATA_W);
constexpr unsigned kChanCap = static_cast<unsigned>(P_CHAN_CAP);

constexpr unsigned DOM_SRC = 0;
constexpr unsigned DOM_DST = 1;
constexpr unsigned DOM_CFG = 2;

inline uint64_t data_mask() {
    if constexpr (kDataW >= 64U) {
        return ~uint64_t(0);
    } else {
        return (uint64_t(1) << kDataW) - 1ULL;
    }
}

struct FwdBeat {
    uint64_t data = 0;
    bool last = false;
};

struct BwdBeat {
    uint64_t data = 0;
};

struct BridgeEnv {
    Vdut dut;
    async_tb::MultiClockEngine<3> eng;
    async_tb::ErrorLog* log = nullptr;
    async_tb::WitnessLog* wit = nullptr;  // optional non-vacuity witness sink (set by cases)

    // BFM queues and controls
    std::deque<FwdBeat> fwd_tx_q;
    std::deque<BwdBeat> bwd_tx_q;
    bool fwd_tx_en = true;
    bool bwd_tx_en = true;
    bool dst_ack_en = true;
    unsigned dst_ack_delay = 0;       // extra dst_clk cycles before acking
    bool bwd_ready_en = true;
    uint32_t bwd_ready_mask = 0xFFFFFFFFU;  // rotating bitmask for bwd_out_ready

    // Golden scoreboards
    std::deque<FwdBeat> fwd_exp;
    std::deque<BwdBeat> bwd_exp;
    uint64_t fwd_sent = 0;
    uint64_t fwd_done = 0;
    uint64_t fwd_pkts_done = 0;
    uint64_t bwd_accepted = 0;
    uint64_t bwd_done = 0;

    // Monitor enables
    bool check_protocol = true;
    bool allow_stat_clr_drop = false;

    // Internal BFM / monitor state
    bool fwd_in_valid_d = false;
    FwdBeat fwd_in_cur{};

    bool bwd_req_active = false;
    bool bwd_4p_wait_ack_low = false;
    BwdBeat bwd_cur{};

    unsigned dst_ack_wait_cnt = 0;
    bool dst_4p_in_flight = false;
    bool dst_4p_wait_req_low = false;
    uint64_t dst_held_data = 0;
    bool dst_held_last = false;
    bool dst_holding = false;

    bool bwd_hold_active = false;
    uint64_t bwd_hold_data = 0;

    // Snapshot for domain-only update checks (T03, T04, T05, T06, T07)
    uint8_t prev_fwd_in_ready = 0;
    uint8_t prev_bwd_out_valid = 0;
    uint64_t prev_bwd_out_data = 0;
    uint8_t prev_dst_req = 0;
    uint64_t prev_dst_data = 0;
    uint8_t prev_dst_last = 0;
    uint8_t prev_rsp_ack = 0;
    uint8_t prev_stat_busy = 0;
    uint8_t prev_stat_fwd_busy = 0;
    uint8_t prev_stat_bwd_busy = 0;
    uint16_t prev_stat_fwd_beats = 0;
    uint16_t prev_stat_fwd_pkts = 0;
    uint16_t prev_stat_bwd_beats = 0;
    bool snap_valid = false;
    uint64_t snap_ps = ~uint64_t(0);
    std::array<bool, 3> rising_at_ps{};

    uint32_t bwd_ready_rot = 0;

    explicit BridgeEnv(
        async_tb::ErrorLog* err_log = nullptr,
        const std::array<async_tb::ClockSpec, 3>& clk_cfg = {{
            {4000, 0, 0},
            {5300, 700, 0},
            {8100, 1300, 0},
        }}
    )
        : eng(
              clk_cfg,
              [this](unsigned dom, bool hi) { drive_clk(dom, hi); },
              [this]() { dut.eval(); },
              {}
          ),
          log(err_log) {
        init_inputs();
        eng.pre_edge = [this](unsigned dom, bool rising) { on_pre_edge(dom, rising); };
        eng.post_edge = [this](unsigned dom, bool rising) { on_post_edge(dom, rising); };
    }

    void init_inputs() {
        dut.src_clk = 0;
        dut.dst_clk = 0;
        dut.cfg_clk = 0;
        dut.src_rst_n = 0;
        dut.dst_rst_n = 0;
        dut.cfg_rst_n = 0;
        dut.fwd_in_valid = 0;
        async_tb::set_bits(dut.fwd_in_data, 0, kDataW, 0);
        dut.fwd_in_last = 0;
        dut.bwd_out_ready = 0;
        dut.dst_ack = 0;
        dut.rsp_req = 0;
        async_tb::set_bits(dut.rsp_data, 0, kDataW, 0);
        dut.cfg_4phase_en = 0;
        dut.cfg_stat_clr = 0;
        dut.eval();
        reset_bfm_state();
    }

    void reset_bfm_state() {
        fwd_in_valid_d = false;
        bwd_req_active = false;
        bwd_4p_wait_ack_low = false;
        dst_ack_wait_cnt = 0;
        dst_4p_in_flight = false;
        dst_4p_wait_req_low = false;
        dst_holding = false;
        bwd_hold_active = false;
        snap_valid = false;
        snap_ps = ~uint64_t(0);
        rising_at_ps.fill(false);
        bwd_ready_rot = 0;
    }

    void clear_scoreboards() {
        fwd_tx_q.clear();
        bwd_tx_q.clear();
        fwd_exp.clear();
        bwd_exp.clear();
        fwd_sent = 0;
        fwd_done = 0;
        fwd_pkts_done = 0;
        bwd_accepted = 0;
        bwd_done = 0;
    }

    void drive_clk(unsigned dom, bool hi) {
        const uint8_t v = hi ? 1U : 0U;
        if (dom == DOM_SRC) dut.src_clk = v;
        else if (dom == DOM_DST) dut.dst_clk = v;
        else if (dom == DOM_CFG) dut.cfg_clk = v;
    }

    void err(const std::string& feat, const std::string& msg) {
        if (log) log->add(feat, msg);
    }

    // Record that the antecedent of `feat`'s assertion was actually exercised by the DUT.
    void mark_witness(const char* feat) {
        if (wit) wit->mark(feat);
    }

    void take_snapshot() {
        prev_fwd_in_ready   = dut.fwd_in_ready;
        prev_bwd_out_valid  = dut.bwd_out_valid;
        prev_bwd_out_data   = async_tb::get_bits(dut.bwd_out_data, 0, kDataW);
        prev_dst_req        = dut.dst_req;
        prev_dst_data       = async_tb::get_bits(dut.dst_data, 0, kDataW);
        prev_dst_last       = dut.dst_last;
        prev_rsp_ack        = dut.rsp_ack;
        prev_stat_busy      = dut.stat_busy;
        prev_stat_fwd_busy  = dut.stat_fwd_busy;
        prev_stat_bwd_busy  = dut.stat_bwd_busy;
        prev_stat_fwd_beats = static_cast<uint16_t>(dut.stat_fwd_beats);
        prev_stat_fwd_pkts  = static_cast<uint16_t>(dut.stat_fwd_pkts);
        prev_stat_bwd_beats = static_cast<uint16_t>(dut.stat_bwd_beats);
        snap_valid = true;
    }

    void check_reset_quiet(const char* ctx_tag) {
        if (!check_protocol) return;
        if (dut.src_rst_n == 0) {
            if (dut.fwd_in_ready != 0 || dut.bwd_out_valid != 0) {
                err("T01", std::string(ctx_tag) + ": src domain outputs not 0 during src_rst_n==0");
            }
        }
        if (dut.dst_rst_n == 0) {
            if (dut.dst_req != 0 || dut.rsp_ack != 0) {
                err("T01", std::string(ctx_tag) + ": dst domain outputs not 0 during dst_rst_n==0");
            }
        }
        if (dut.cfg_rst_n == 0) {
            if (dut.stat_busy != 0 || dut.stat_fwd_busy != 0 || dut.stat_bwd_busy != 0 ||
                dut.stat_fwd_beats != 0 || dut.stat_fwd_pkts != 0 || dut.stat_bwd_beats != 0) {
                err("T01", std::string(ctx_tag) + ": cfg domain outputs not 0 during cfg_rst_n==0");
            }
        }
    }

    void on_pre_edge(unsigned dom, bool rising) {
        if (eng.now_ps != snap_ps) {
            take_snapshot();
            snap_ps = eng.now_ps;
            rising_at_ps.fill(false);
        }
        if (rising) {
            rising_at_ps[dom] = true;
            return;
        }

        if (dom == DOM_SRC) {
            if (dut.src_rst_n == 0) {
                dut.fwd_in_valid = 0;
                dut.bwd_out_ready = 0;
                fwd_in_valid_d = false;
                return;
            }
            if (!fwd_in_valid_d && fwd_tx_en && !fwd_tx_q.empty()) {
                fwd_in_cur = fwd_tx_q.front();
                fwd_tx_q.pop_front();
                fwd_in_valid_d = true;
                dut.fwd_in_valid = 1;
                async_tb::set_bits(dut.fwd_in_data, 0, kDataW, fwd_in_cur.data & data_mask());
                dut.fwd_in_last = fwd_in_cur.last ? 1 : 0;
            }
            if (bwd_ready_en) {
                const bool rdy = ((bwd_ready_mask >> (bwd_ready_rot & 31U)) & 1U) != 0U;
                dut.bwd_out_ready = rdy ? 1 : 0;
                ++bwd_ready_rot;
            } else {
                dut.bwd_out_ready = 0;
            }
        } else if (dom == DOM_DST) {
            if (dut.dst_rst_n == 0) {
                dut.dst_ack = 0;
                dut.rsp_req = 0;
                return;
            }
            const bool is_4p = (dut.cfg_4phase_en != 0);
            // Forward sink: drive dst_ack
            if (!is_4p) {
                if (dut.dst_req != dut.dst_ack) {
                    if (dst_ack_en) {
                        if (dst_ack_wait_cnt >= dst_ack_delay) {
                            dut.dst_ack = dut.dst_req;
                            dst_ack_wait_cnt = 0;
                        } else {
                            ++dst_ack_wait_cnt;
                        }
                    }
                } else {
                    dst_ack_wait_cnt = 0;
                }
            } else {
                if (dut.dst_req == 1 && dut.dst_ack == 0) {
                    if (dst_ack_en) {
                        if (dst_ack_wait_cnt >= dst_ack_delay) {
                            dut.dst_ack = 1;
                            dst_ack_wait_cnt = 0;
                        } else {
                            ++dst_ack_wait_cnt;
                        }
                    }
                } else if (dut.dst_req == 0 && dut.dst_ack == 1) {
                    if (dst_ack_en) {
                        dut.dst_ack = 0;
                        dst_ack_wait_cnt = 0;
                    }
                } else {
                    dst_ack_wait_cnt = 0;
                }
            }

            // Backward source: drive rsp_req and rsp_data
            if (!is_4p) {
                if (!bwd_req_active && bwd_tx_en && !bwd_tx_q.empty() && dut.rsp_req == dut.rsp_ack) {
                    bwd_cur = bwd_tx_q.front();
                    bwd_tx_q.pop_front();
                    bwd_req_active = true;
                    async_tb::set_bits(dut.rsp_data, 0, kDataW, bwd_cur.data & data_mask());
                    dut.rsp_req = dut.rsp_ack ^ 1U;
                }
            } else {
                if (bwd_4p_wait_ack_low) {
                    if (dut.rsp_ack == 0) {
                        bwd_4p_wait_ack_low = false;
                    }
                }
                if (!bwd_req_active && !bwd_4p_wait_ack_low && bwd_tx_en && !bwd_tx_q.empty() &&
                    dut.rsp_req == 0 && dut.rsp_ack == 0) {
                    bwd_cur = bwd_tx_q.front();
                    bwd_tx_q.pop_front();
                    bwd_req_active = true;
                    async_tb::set_bits(dut.rsp_data, 0, kDataW, bwd_cur.data & data_mask());
                    dut.rsp_req = 1;
                } else if (bwd_req_active && dut.rsp_req == 1 && dut.rsp_ack == 1) {
                    dut.rsp_req = 0;
                    bwd_req_active = false;
                    bwd_4p_wait_ack_low = true;
                }
            }
        }
    }

    void on_post_edge(unsigned dom, bool rising) {
        check_reset_quiet("post_edge");

        // Non-vacuity witness for T01: reset-quiet / local-edge assertions only discriminate
        // when the DUT actually drives a controlled output away from 0 outside reset.
        if (dut.fwd_in_ready != 0 || dut.bwd_out_valid != 0 || dut.dst_req != 0 || dut.rsp_ack != 0 ||
            dut.stat_busy != 0 || dut.stat_fwd_busy != 0 || dut.stat_bwd_busy != 0 ||
            dut.stat_fwd_beats != 0 || dut.stat_fwd_pkts != 0 || dut.stat_bwd_beats != 0) {
            mark_witness("T01");
        }

        const uint64_t cur_bwd_data = async_tb::get_bits(dut.bwd_out_data, 0, kDataW);
        const uint64_t cur_dst_data = async_tb::get_bits(dut.dst_data, 0, kDataW);

        // Domain-only output update checks (outputs may only change on their own rising edge when not in reset)
        if (check_protocol && snap_valid) {
            if (dut.src_rst_n != 0 && !rising_at_ps[DOM_SRC]) {
                if (dut.fwd_in_ready != prev_fwd_in_ready ||
                    dut.bwd_out_valid != prev_bwd_out_valid ||
                    (dut.bwd_out_valid != 0 && cur_bwd_data != prev_bwd_out_data)) {
                    err("T03", "src domain output changed outside src_clk rising edge");
                }
            }
            if (dut.dst_rst_n != 0 && !rising_at_ps[DOM_DST]) {
                if (dut.dst_req != prev_dst_req ||
                    dut.rsp_ack != prev_rsp_ack ||
                    (dut.dst_req != 0 && (cur_dst_data != prev_dst_data || dut.dst_last != prev_dst_last))) {
                    const char* feat = (dut.cfg_4phase_en != 0) ? "T05" : "T04";
                    err(feat, "dst domain output changed outside dst_clk rising edge");
                }
            }
            if (dut.cfg_rst_n != 0 && !rising_at_ps[DOM_CFG]) {
                if (dut.stat_busy != prev_stat_busy ||
                    dut.stat_fwd_busy != prev_stat_fwd_busy ||
                    dut.stat_bwd_busy != prev_stat_bwd_busy ||
                    dut.stat_fwd_beats != prev_stat_fwd_beats ||
                    dut.stat_fwd_pkts != prev_stat_fwd_pkts ||
                    dut.stat_bwd_beats != prev_stat_bwd_beats) {
                    err("T07", "cfg domain stat output changed outside cfg_clk rising edge");
                }
            }
        }

        if (!rising) {
            return;
        }

        // Rising edge sampling & protocol checking
        if (dom == DOM_SRC && dut.src_rst_n != 0) {
            // Forward input handshake (sampled values before this rising edge: fwd_in_valid & prev_fwd_in_ready)
            if (dut.fwd_in_valid != 0 && prev_fwd_in_ready != 0) {
                fwd_exp.push_back(fwd_in_cur);
                ++fwd_sent;
                fwd_in_valid_d = false;
                dut.fwd_in_valid = 0;
            }
            // Backward output handshake & T03 hold check
            if (prev_bwd_out_valid != 0) {
                if (dut.bwd_out_ready != 0) {
                    // Beat transferred!
                    ++bwd_done;
                    if (bwd_exp.empty()) {
                        err("F02", "unexpected bwd_out beat with empty golden scoreboard");
                    } else {
                        const BwdBeat exp = bwd_exp.front();
                        bwd_exp.pop_front();
                        if ((prev_bwd_out_data & data_mask()) != (exp.data & data_mask())) {
                            std::ostringstream oss;
                            oss << "bwd_out_data mismatch: got=0x" << std::hex << prev_bwd_out_data
                                << " exp=0x" << (exp.data & data_mask());
                            err("F02", oss.str());
                        }
                    }
                    bwd_hold_active = false;
                } else {
                    // bwd_out_valid==1 && bwd_out_ready==0 -> must hold valid and data!
                    mark_witness("T03");
                    if (check_protocol) {
                        if (dut.bwd_out_valid == 0) {
                            err("T03", "bwd_out_valid dropped while bwd_out_ready==0");
                        } else if (cur_bwd_data != prev_bwd_out_data) {
                            err("T03", "bwd_out_data changed while bwd_out_valid==1 && bwd_out_ready==0");
                        }
                    }
                    bwd_hold_active = true;
                    bwd_hold_data = prev_bwd_out_data;
                }
            }
        } else if (dom == DOM_DST && dut.dst_rst_n != 0) {
            const bool is_4p = (dut.cfg_4phase_en != 0);
            if (!is_4p) {
                // 2-phase forward check (T04)
                if (dst_holding) {
                    if (dut.dst_ack == prev_dst_req) {
                        // Beat completed at this rising edge!
                        dst_holding = false;
                        ++fwd_done;
                        if (dst_held_last) ++fwd_pkts_done;
                        if (fwd_exp.empty()) {
                            err("F01", "2-phase dst completed beat with empty golden scoreboard");
                        } else {
                            const FwdBeat exp = fwd_exp.front();
                            fwd_exp.pop_front();
                            if ((dst_held_data & data_mask()) != (exp.data & data_mask()) ||
                                dst_held_last != exp.last) {
                                std::ostringstream oss;
                                oss << "2-phase dst mismatch: got=(0x" << std::hex << dst_held_data
                                    << "," << std::dec << dst_held_last << ") exp=(0x" << std::hex
                                    << (exp.data & data_mask()) << "," << std::dec << exp.last << ")";
                                err("F01", oss.str());
                            }
                        }
                    } else if (check_protocol) {
                        // Still waiting for ack: dst_req, dst_data, dst_last must remain unchanged!
                        if (dut.dst_req != prev_dst_req || cur_dst_data != dst_held_data ||
                            (dut.dst_last != 0) != dst_held_last) {
                            err("T04", "2-phase dst_req/dst_data/dst_last changed before dst_ack==dst_req");
                        }
                    }
                }
                if (!dst_holding && dut.dst_req != prev_dst_req) {
                    // New beat initiated at this rising edge!
                    mark_witness("T04");
                    dst_holding = true;
                    dst_held_data = cur_dst_data;
                    dst_held_last = (dut.dst_last != 0);
                }

                // 2-phase backward check (T06)
                if (dut.rsp_ack != prev_rsp_ack) {
                    mark_witness("T06");
                    if (check_protocol && dut.rsp_req == prev_rsp_ack) {
                        err("T06", "2-phase rsp_ack toggled without pending rsp_req != rsp_ack");
                    }
                    if (dut.rsp_ack == dut.rsp_req) {
                        ++bwd_accepted;
                        bwd_exp.push_back({async_tb::get_bits(dut.rsp_data, 0, kDataW) & data_mask()});
                        bwd_req_active = false;
                    }
                }
            } else {
                // 4-phase forward check (T05)
                if (dst_4p_in_flight) {
                    if (!dst_4p_wait_req_low) {
                        // Waiting for dst_ack == 1
                        if (dut.dst_ack == 1) {
                            dst_4p_wait_req_low = true;
                        } else if (check_protocol) {
                            if (dut.dst_req != 1 || cur_dst_data != dst_held_data ||
                                (dut.dst_last != 0) != dst_held_last) {
                                err("T05", "4-phase dst_req/data/last changed before dst_ack==1");
                            }
                        }
                    } else {
                        // dst_ack==1 was sampled; wait for dst_req==0 and dst_ack==0
                        if (check_protocol && dut.dst_req == 0 &&
                            (cur_dst_data != dst_held_data || (dut.dst_last != 0) != dst_held_last)) {
                            err("T05", "4-phase dst_data/dst_last changed before next beat initiation");
                        }
                        if (prev_dst_req == 0 && dut.dst_ack == 0) {
                            // 4-phase cycle complete!
                            dst_4p_in_flight = false;
                            dst_4p_wait_req_low = false;
                            ++fwd_done;
                            if (dst_held_last) ++fwd_pkts_done;
                            if (fwd_exp.empty()) {
                                err("F01", "4-phase dst completed beat with empty golden scoreboard");
                            } else {
                                const FwdBeat exp = fwd_exp.front();
                                fwd_exp.pop_front();
                                if ((dst_held_data & data_mask()) != (exp.data & data_mask()) ||
                                    dst_held_last != exp.last) {
                                    std::ostringstream oss;
                                    oss << "4-phase dst mismatch: got=(0x" << std::hex << dst_held_data
                                        << "," << std::dec << dst_held_last << ") exp=(0x" << std::hex
                                        << (exp.data & data_mask()) << "," << std::dec << exp.last << ")";
                                    err("F01", oss.str());
                                }
                            }
                        }
                    }
                }
                if (!dst_4p_in_flight && prev_dst_req == 0 && dut.dst_req == 1) {
                    mark_witness("T05");
                    if (check_protocol && dut.dst_ack != 0) {
                        err("T05", "4-phase dst_req asserted while dst_ack != 0");
                    }
                    dst_4p_in_flight = true;
                    dst_4p_wait_req_low = false;
                    dst_held_data = cur_dst_data;
                    dst_held_last = (dut.dst_last != 0);
                }

                // 4-phase backward check (T06)
                if (prev_rsp_ack == 0 && dut.rsp_ack == 1) {
                    mark_witness("T06");
                    if (check_protocol && dut.rsp_req != 1) {
                        err("T06", "4-phase rsp_ack rose while rsp_req != 1");
                    }
                    ++bwd_accepted;
                    bwd_exp.push_back({async_tb::get_bits(dut.rsp_data, 0, kDataW) & data_mask()});
                } else if (prev_rsp_ack == 1 && dut.rsp_ack == 0) {
                    mark_witness("T06");
                    if (check_protocol && dut.rsp_req != 0) {
                        err("T06", "4-phase rsp_ack fell while rsp_req != 0");
                    }
                }
            }
        } else if (dom == DOM_CFG && dut.cfg_rst_n != 0) {
            // Non-vacuity witness for T07: an audit output must actually update on a cfg_clk edge.
            if (dut.stat_busy != prev_stat_busy || dut.stat_fwd_busy != prev_stat_fwd_busy ||
                dut.stat_bwd_busy != prev_stat_bwd_busy || dut.stat_fwd_beats != prev_stat_fwd_beats ||
                dut.stat_fwd_pkts != prev_stat_fwd_pkts || dut.stat_bwd_beats != prev_stat_bwd_beats) {
                mark_witness("T07");
            }
            if (check_protocol) {
                const uint8_t exp_busy = (dut.stat_fwd_busy != 0 || dut.stat_bwd_busy != 0) ? 1U : 0U;
                if (dut.stat_busy != exp_busy) {
                    err("F09", "stat_busy != (stat_fwd_busy || stat_bwd_busy)");
                }
                if (dut.cfg_stat_clr == 0 && !allow_stat_clr_drop) {
                    if (dut.stat_fwd_beats < prev_stat_fwd_beats) {
                        err("F06", "stat_fwd_beats decreased without cfg_stat_clr");
                    }
                    if (dut.stat_fwd_pkts < prev_stat_fwd_pkts) {
                        err("F06", "stat_fwd_pkts decreased without cfg_stat_clr");
                    }
                    if (dut.stat_bwd_beats < prev_stat_bwd_beats) {
                        err("F07", "stat_bwd_beats decreased without cfg_stat_clr");
                    }
                }
            }
        }
    }

    void apply_reset_and_staggered_release(
        const std::array<unsigned, 3>& order = {DOM_SRC, DOM_DST, DOM_CFG},
        unsigned gap_cycles = 4
    ) {
        dut.src_rst_n = 0;
        dut.dst_rst_n = 0;
        dut.cfg_rst_n = 0;
        dut.fwd_in_valid = 0;
        dut.bwd_out_ready = 0;
        dut.dst_ack = 0;
        dut.rsp_req = 0;
        dut.cfg_stat_clr = 0;
        dut.eval();
        reset_bfm_state();
        clear_scoreboards();
        check_reset_quiet("assert_reset");

        eng.step_domain_cycles(DOM_CFG, 3);

        for (unsigned d : order) {
            if (d == DOM_SRC) dut.src_rst_n = 1;
            else if (d == DOM_DST) dut.dst_rst_n = 1;
            else if (d == DOM_CFG) dut.cfg_rst_n = 1;
            dut.eval();
            eng.step_domain_cycles(d, gap_cycles);
        }
        eng.step_domain_cycles(DOM_CFG, 4);
    }

    void wait_idle_32_cfg() {
        eng.step_domain_cycles(DOM_CFG, 36);
    }

    bool wait_until_drained(uint64_t max_cfg_cycles = 2000) {
        for (uint64_t c = 0; c < max_cfg_cycles; ++c) {
            if (fwd_tx_q.empty() && !fwd_in_valid_d && fwd_exp.empty() &&
                bwd_tx_q.empty() && !bwd_req_active && !bwd_4p_wait_ack_low && bwd_exp.empty() &&
                !dst_holding && !dst_4p_in_flight) {
                return true;
            }
            eng.step_domain_cycles(DOM_CFG, 1);
        }
        return false;
    }

    void switch_mode(bool four_phase) {
        // Respect ENV-004: wait idle 32 cfg cycles, ensure handshake lines 0, toggle cfg_4phase_en, wait 32 cfg cycles.
        wait_idle_32_cfg();
        dut.cfg_4phase_en = four_phase ? 1 : 0;
        dut.eval();
        wait_idle_32_cfg();
    }

    void pulse_stat_clr() {
        // Drive cfg_stat_clr=1 cleanly before a cfg_clk rising edge, then deassert.
        while (eng.high[DOM_CFG]) eng.step_next_edge();
        dut.cfg_stat_clr = 1;
        allow_stat_clr_drop = true;
        dut.eval();
        eng.step_domain_cycles(DOM_CFG, 1);
        while (eng.high[DOM_CFG]) eng.step_next_edge();
        dut.cfg_stat_clr = 0;
        allow_stat_clr_drop = false;
        dut.eval();
    }
};

}  // namespace bridge_tb
