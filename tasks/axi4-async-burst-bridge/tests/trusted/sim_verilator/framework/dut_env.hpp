// Reusable 3-clock-domain Verilator testbench environment for `axi4_async_burst_bridge`.
// Provides picosecond-accurate MultiClockEngine<3> scheduling, AXI4 Master/Slave BFMs,
// independent black-box golden scoreboards, protocol/timing/telemetry invariant monitors,
// and parameter-generic bit-width adaptation via -DP_* compile macros.
#pragma once

#include "async_clock_engine.hpp"
#include "case_api.hpp"
#include "Vdut.h"

#include <verilated.h>

#include <algorithm>
#include <array>
#include <cstdint>
#include <deque>
#include <memory>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

#ifndef P_ADDR_W
#define P_ADDR_W 24
#endif
#ifndef P_DATA_W
#define P_DATA_W 32
#endif
#ifndef P_ID_W
#define P_ID_W 3
#endif
#ifndef P_FIFO_DEPTH
#define P_FIFO_DEPTH 8
#endif

namespace bridge_tb {

constexpr unsigned ADDR_W     = static_cast<unsigned>(P_ADDR_W);
constexpr unsigned DATA_W     = static_cast<unsigned>(P_DATA_W);
constexpr unsigned ID_W       = static_cast<unsigned>(P_ID_W);
constexpr unsigned FIFO_DEPTH = static_cast<unsigned>(P_FIFO_DEPTH);
constexpr unsigned STRB_W     = DATA_W / 8U;
constexpr unsigned NUM_IDS    = 1U << ID_W;

constexpr uint64_t mask_bits(unsigned w) {
    return (w >= 64U) ? ~uint64_t(0) : ((uint64_t(1) << w) - 1ULL);
}

constexpr uint64_t ADDR_MASK = mask_bits(ADDR_W);
constexpr uint64_t DATA_MASK = mask_bits(DATA_W);
constexpr uint64_t ID_MASK   = mask_bits(ID_W);
constexpr uint64_t STRB_MASK = mask_bits(STRB_W);

constexpr unsigned DOM_S   = 0U;
constexpr unsigned DOM_M   = 1U;
constexpr unsigned DOM_CFG = 2U;

constexpr uint8_t RESP_OKAY   = 0U;
constexpr uint8_t RESP_EXOKAY = 1U;
constexpr uint8_t RESP_SLVERR = 2U;
constexpr uint8_t RESP_DECERR = 3U;

constexpr uint8_t BURST_FIXED = 0U;
constexpr uint8_t BURST_INCR  = 1U;

struct Rng {
    uint64_t state;
    explicit Rng(uint64_t seed = 0x9E3779B97F4A7C15ULL) : state(seed ? seed : 1ULL) {}

    uint64_t next() {
        uint64_t x = state;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        state = x;
        return x * 0x2545F4914F6CDD1DULL;
    }
    uint64_t range(uint64_t mod) { return mod ? (next() % mod) : 0ULL; }
    bool chance(unsigned pct) { return (next() % 100ULL) < pct; }
};

struct AwBeat {
    uint64_t id    = 0;
    uint64_t addr  = 0;
    uint8_t  len   = 0;
    uint8_t  size  = 0;
    uint8_t  burst = BURST_INCR;
};

struct WBeat {
    uint64_t data = 0;
    uint64_t strb = STRB_MASK;
    bool     last = true;
};

struct BBeat {
    uint64_t id   = 0;
    uint8_t  resp = RESP_OKAY;
};

struct ArBeat {
    uint64_t id    = 0;
    uint64_t addr  = 0;
    uint8_t  len   = 0;
    uint8_t  size  = 0;
    uint8_t  burst = BURST_INCR;
};

struct RBeat {
    uint64_t id   = 0;
    uint64_t data = 0;
    uint8_t  resp = RESP_OKAY;
    bool     last = true;
};

enum class ReadyMode { ALWAYS_HIGH, ALWAYS_LOW, PERIODIC, RANDOM };

struct ReadyPolicy {
    ReadyMode mode           = ReadyMode::ALWAYS_HIGH;
    unsigned  period         = 4U;
    unsigned  high_cycles    = 2U;
    unsigned  pct            = 50U;
    unsigned  max_consec_low = 12U;
    unsigned  consec_low     = 0U;
    uint64_t  tick           = 0ULL;

    bool next(Rng& rng) {
        bool r = true;
        switch (mode) {
            case ReadyMode::ALWAYS_HIGH: r = true; break;
            case ReadyMode::ALWAYS_LOW:  r = false; break;
            case ReadyMode::PERIODIC:
                r = (period == 0U) ? true : ((tick % period) < high_cycles);
                break;
            case ReadyMode::RANDOM:
                r = rng.chance(pct);
                break;
        }
        ++tick;
        if (mode != ReadyMode::ALWAYS_LOW && max_consec_low > 0U && !r && consec_low >= max_consec_low) {
            r = true;
        }
        consec_low = r ? 0U : (consec_low + 1U);
        return r;
    }

    void reset() {
        consec_low = 0U;
        tick = 0ULL;
    }
};

enum class WrOrder { AW_FIRST, W_FIRST, SAME_CYCLE, W_COMPLETE_BEFORE_AW };

struct WrSlaveRecipe {
    uint8_t  bresp      = RESP_OKAY;
    unsigned resp_delay = 0U;
};

struct RdSlaveRecipe {
    std::vector<uint8_t> rresps;
    uint64_t             data_seed  = 0x1000ULL;
    unsigned             resp_delay = 0U;
};

struct AwMasterItem {
    AwBeat   beat{};
    uint64_t seq             = 0;
    unsigned delay_cycles    = 0;
    bool     wait_w_started  = false;
    bool     wait_w_finished = false;
    bool     sync_same_cycle = false;
    uint64_t wait_countdown  = 0;
    bool     countdown_armed = false;
};

struct WMasterItem {
    WBeat    beat{};
    uint64_t seq             = 0;
    unsigned beat_idx        = 0;
    unsigned delay_cycles    = 0;
    bool     wait_aw_fired   = false;
    bool     sync_same_cycle = false;
    uint64_t wait_countdown  = 0;
    bool     countdown_armed = false;
};

struct ArMasterItem {
    ArBeat   beat{};
    uint64_t seq             = 0;
    unsigned delay_cycles    = 0;
    uint64_t wait_countdown  = 0;
    bool     countdown_armed = false;
};

struct OutSnapshot {
    // s_clk outputs
    uint8_t  s_awready = 0, s_wready = 0, s_bvalid = 0, s_bresp = 0;
    uint64_t s_bid = 0;
    uint8_t  s_arready = 0, s_rvalid = 0, s_rresp = 0, s_rlast = 0;
    uint64_t s_rid = 0, s_rdata = 0;
    // m_clk outputs
    uint8_t  m_awvalid = 0, m_awlen = 0, m_awsize = 0, m_awburst = 0;
    uint64_t m_awid = 0, m_awaddr = 0;
    uint8_t  m_wvalid = 0, m_wlast = 0;
    uint64_t m_wdata = 0, m_wstrb = 0;
    uint8_t  m_bready = 0;
    uint8_t  m_arvalid = 0, m_arlen = 0, m_arsize = 0, m_arburst = 0;
    uint64_t m_arid = 0, m_araddr = 0;
    uint8_t  m_rready = 0;
    // cfg_clk outputs
    uint8_t  stat_quiesced = 0, stat_busy = 0;
    uint8_t  stat_wr_done_pulse = 0, stat_rd_done_pulse = 0, stat_err_resp_pulse = 0;
    uint16_t stat_wr_cnt = 0, stat_rd_cnt = 0, stat_err_cnt = 0;

    bool eq_s(const OutSnapshot& o) const {
        return s_awready == o.s_awready && s_wready == o.s_wready &&
               s_bvalid == o.s_bvalid && s_bid == o.s_bid && s_bresp == o.s_bresp &&
               s_arready == o.s_arready && s_rvalid == o.s_rvalid && s_rid == o.s_rid &&
               s_rdata == o.s_rdata && s_rresp == o.s_rresp && s_rlast == o.s_rlast;
    }
    bool eq_m(const OutSnapshot& o) const {
        return m_awvalid == o.m_awvalid && m_awid == o.m_awid && m_awaddr == o.m_awaddr &&
               m_awlen == o.m_awlen && m_awsize == o.m_awsize && m_awburst == o.m_awburst &&
               m_wvalid == o.m_wvalid && m_wdata == o.m_wdata && m_wstrb == o.m_wstrb &&
               m_wlast == o.m_wlast && m_bready == o.m_bready &&
               m_arvalid == o.m_arvalid && m_arid == o.m_arid && m_araddr == o.m_araddr &&
               m_arlen == o.m_arlen && m_arsize == o.m_arsize && m_arburst == o.m_arburst &&
               m_rready == o.m_rready;
    }
    bool eq_cfg(const OutSnapshot& o) const {
        return stat_quiesced == o.stat_quiesced && stat_busy == o.stat_busy &&
               stat_wr_done_pulse == o.stat_wr_done_pulse &&
               stat_rd_done_pulse == o.stat_rd_done_pulse &&
               stat_err_resp_pulse == o.stat_err_resp_pulse &&
               stat_wr_cnt == o.stat_wr_cnt && stat_rd_cnt == o.stat_rd_cnt &&
               stat_err_cnt == o.stat_err_cnt;
    }
};

class DutEnv {
public:
    async_tb::CaseCtx& ctx;
    std::unique_ptr<VerilatedContext> vctx;
    std::unique_ptr<Vdut> dut;
    async_tb::MultiClockEngine<3> eng;
    Rng rng;

    // Reset state tracking
    std::array<bool, 3> rst_n_state{false, false, false};
    std::array<bool, 3> seen_post_release_rise{false, false, false};

    // Enable/disable specific checks (all enabled by default)
    bool check_t01_reset_quiet  = true;
    bool check_t02_spurious     = true;
    bool check_t04_persistence  = true;
    bool check_t06_latency      = true;
    bool check_t07_telemetry    = true;
    bool check_t08_no_comb_out  = true;
    bool check_counters_sync    = true;
    bool telemetry_rate_checked = true; // set false only if deliberately violating ENV-007
    bool allow_master_drive     = true;
    bool allow_slave_drive      = true;

    // Backpressure policies
    ReadyPolicy pol_m_awready{};
    ReadyPolicy pol_m_wready{};
    ReadyPolicy pol_m_arready{};
    ReadyPolicy pol_s_bready{};
    ReadyPolicy pol_s_rready{};

    // Slave reordering / interleaving controls
    bool slv_b_ooo_diff_id = false;
    bool slv_r_interleave  = false;
    unsigned slv_b_rr_cursor = 0U;
    unsigned slv_r_rr_cursor = 0U;

    // Master BFM queues
    std::deque<AwMasterItem> mst_aw_q;
    std::deque<WMasterItem>  mst_w_q;
    std::deque<ArMasterItem> mst_ar_q;

    // Slave recipe queues
    std::deque<WrSlaveRecipe> slv_wr_recipes;
    std::deque<RdSlaveRecipe> slv_rd_recipes;

    // Active driven master items
    bool         mst_aw_active = false;
    AwMasterItem mst_aw_cur{};
    bool         mst_w_active = false;
    WMasterItem  mst_w_cur{};
    bool         mst_ar_active = false;
    ArMasterItem mst_ar_cur{};

    // Active driven slave items
    bool     slv_b_active = false;
    BBeat    slv_b_cur{};
    bool     slv_r_active = false;
    RBeat    slv_r_cur{};

    // cfg_clk synchronous driver state
    bool cfg_quiesce_req_drv = false;
    bool cfg_stat_clr_pulse_req = false;
    bool cfg_stat_clr_drv = false;
    bool prev_cfg_stat_clr_sampled = false;

    // Statistics counters (observability for non-vacuous assertions)
    uint64_t total_s_aw_fires = 0;
    uint64_t total_s_w_fires  = 0;
    uint64_t total_s_b_fires  = 0;
    uint64_t total_s_ar_fires = 0;
    uint64_t total_s_r_fires  = 0;
    uint64_t total_s_rlast_fires = 0;
    uint64_t total_m_aw_fires = 0;
    uint64_t total_m_w_fires  = 0;
    uint64_t total_m_b_fires  = 0;
    uint64_t total_m_ar_fires = 0;
    uint64_t total_m_r_fires  = 0;

    uint64_t stall_cycles_s_aw = 0;
    uint64_t stall_cycles_s_w  = 0;
    uint64_t stall_cycles_s_ar = 0;
    uint64_t stall_cycles_m_aw = 0;
    uint64_t stall_cycles_m_w  = 0;
    uint64_t stall_cycles_m_ar = 0;
    uint64_t stall_cycles_s_b  = 0;
    uint64_t stall_cycles_s_r  = 0;

    uint64_t obs_busy_high  = 0;
    uint64_t obs_wr_pulses  = 0;
    uint64_t obs_rd_pulses  = 0;
    uint64_t obs_err_pulses = 0;
    uint64_t obs_clr_collision_wr  = 0;
    uint64_t obs_clr_collision_rd  = 0;
    uint64_t obs_clr_collision_err = 0;

    uint64_t peak_inflight_wr = 0;
    uint64_t peak_inflight_rd = 0;
    uint64_t max_lat_aw = 0;
    uint64_t max_lat_w  = 0;
    uint64_t max_lat_ar = 0;
    uint64_t max_lat_b  = 0;
    uint64_t max_lat_r  = 0;

    // Optional hooks for custom test case observation (called at pre_edge / post_edge)
    std::function<void(unsigned, bool)> user_pre_edge;
    std::function<void(unsigned, bool)> user_post_edge;

    static std::array<async_tb::ClockSpec, 3> default_clocks() {
        return {
            async_tb::ClockSpec{4000ULL, 500ULL, 0ULL},
            async_tb::ClockSpec{5700ULL, 1100ULL, 0ULL},
            async_tb::ClockSpec{8300ULL, 1700ULL, 0ULL},
        };
    }

    explicit DutEnv(
        async_tb::CaseCtx& c,
        const std::array<async_tb::ClockSpec, 3>& clks = default_clocks(),
        uint64_t seed = 0xCAFEBABE12345678ULL
    )
        : ctx(c),
          vctx(std::make_unique<VerilatedContext>()),
          dut(std::make_unique<Vdut>(vctx.get())),
          eng(
              clks,
              [this](unsigned d, bool hi) { drive_clk(d, hi); },
              [this]() { dut->eval(); },
              [this](uint64_t t) { vctx->time(t); }
          ),
          rng(seed) {
        eng.pre_edge  = [this](unsigned d, bool rising) { on_pre_edge(d, rising); };
        eng.post_edge = [this](unsigned d, bool rising) { on_post_edge(d, rising); };
        init_inputs_in_reset();
    }

    ~DutEnv() {
        if (dut) dut->final();
    }

    DutEnv(const DutEnv&) = delete;
    DutEnv& operator=(const DutEnv&) = delete;

    // --- Port Bit Helpers ---
    OutSnapshot capture_outputs() const {
        OutSnapshot s{};
        s.s_awready = static_cast<uint8_t>(async_tb::get_bits(dut->s_awready, 0, 1));
        s.s_wready  = static_cast<uint8_t>(async_tb::get_bits(dut->s_wready, 0, 1));
        s.s_bvalid  = static_cast<uint8_t>(async_tb::get_bits(dut->s_bvalid, 0, 1));
        s.s_bid     = async_tb::get_bits(dut->s_bid, 0, ID_W);
        s.s_bresp   = static_cast<uint8_t>(async_tb::get_bits(dut->s_bresp, 0, 2));
        s.s_arready = static_cast<uint8_t>(async_tb::get_bits(dut->s_arready, 0, 1));
        s.s_rvalid  = static_cast<uint8_t>(async_tb::get_bits(dut->s_rvalid, 0, 1));
        s.s_rid     = async_tb::get_bits(dut->s_rid, 0, ID_W);
        s.s_rdata   = async_tb::get_bits(dut->s_rdata, 0, DATA_W);
        s.s_rresp   = static_cast<uint8_t>(async_tb::get_bits(dut->s_rresp, 0, 2));
        s.s_rlast   = static_cast<uint8_t>(async_tb::get_bits(dut->s_rlast, 0, 1));

        s.m_awvalid = static_cast<uint8_t>(async_tb::get_bits(dut->m_awvalid, 0, 1));
        s.m_awid    = async_tb::get_bits(dut->m_awid, 0, ID_W);
        s.m_awaddr  = async_tb::get_bits(dut->m_awaddr, 0, ADDR_W);
        s.m_awlen   = static_cast<uint8_t>(async_tb::get_bits(dut->m_awlen, 0, 4));
        s.m_awsize  = static_cast<uint8_t>(async_tb::get_bits(dut->m_awsize, 0, 3));
        s.m_awburst = static_cast<uint8_t>(async_tb::get_bits(dut->m_awburst, 0, 2));
        s.m_wvalid  = static_cast<uint8_t>(async_tb::get_bits(dut->m_wvalid, 0, 1));
        s.m_wdata   = async_tb::get_bits(dut->m_wdata, 0, DATA_W);
        s.m_wstrb   = async_tb::get_bits(dut->m_wstrb, 0, STRB_W);
        s.m_wlast   = static_cast<uint8_t>(async_tb::get_bits(dut->m_wlast, 0, 1));
        s.m_bready  = static_cast<uint8_t>(async_tb::get_bits(dut->m_bready, 0, 1));
        s.m_arvalid = static_cast<uint8_t>(async_tb::get_bits(dut->m_arvalid, 0, 1));
        s.m_arid    = async_tb::get_bits(dut->m_arid, 0, ID_W);
        s.m_araddr  = async_tb::get_bits(dut->m_araddr, 0, ADDR_W);
        s.m_arlen   = static_cast<uint8_t>(async_tb::get_bits(dut->m_arlen, 0, 4));
        s.m_arsize  = static_cast<uint8_t>(async_tb::get_bits(dut->m_arsize, 0, 3));
        s.m_arburst = static_cast<uint8_t>(async_tb::get_bits(dut->m_arburst, 0, 2));
        s.m_rready  = static_cast<uint8_t>(async_tb::get_bits(dut->m_rready, 0, 1));

        s.stat_quiesced       = static_cast<uint8_t>(async_tb::get_bits(dut->stat_quiesced, 0, 1));
        s.stat_busy           = static_cast<uint8_t>(async_tb::get_bits(dut->stat_busy, 0, 1));
        s.stat_wr_done_pulse  = static_cast<uint8_t>(async_tb::get_bits(dut->stat_wr_done_pulse, 0, 1));
        s.stat_rd_done_pulse  = static_cast<uint8_t>(async_tb::get_bits(dut->stat_rd_done_pulse, 0, 1));
        s.stat_err_resp_pulse = static_cast<uint8_t>(async_tb::get_bits(dut->stat_err_resp_pulse, 0, 1));
        s.stat_wr_cnt         = static_cast<uint16_t>(async_tb::get_bits(dut->stat_wr_cnt, 0, 16));
        s.stat_rd_cnt         = static_cast<uint16_t>(async_tb::get_bits(dut->stat_rd_cnt, 0, 16));
        s.stat_err_cnt        = static_cast<uint16_t>(async_tb::get_bits(dut->stat_err_cnt, 0, 16));
        return s;
    }

    void check_domain_all_zero(unsigned dom, const std::string& tag) {
        const OutSnapshot s = capture_outputs();
        const OutSnapshot z{};
        if (dom == DOM_S && !s.eq_s(z)) {
            std::ostringstream os;
            os << "[" << tag << "] s_clk outputs non-zero during reset/pre-edge: "
               << "awr=" << int(s.s_awready) << " wr=" << int(s.s_wready)
               << " bv=" << int(s.s_bvalid) << " arr=" << int(s.s_arready)
               << " rv=" << int(s.s_rvalid) << " rdata=0x" << std::hex << s.s_rdata;
            ctx.log.add("T01", os.str());
        } else if (dom == DOM_M && !s.eq_m(z)) {
            std::ostringstream os;
            os << "[" << tag << "] m_clk outputs non-zero during reset/pre-edge: "
               << "awv=" << int(s.m_awvalid) << " wv=" << int(s.m_wvalid)
               << " br=" << int(s.m_bready) << " arv=" << int(s.m_arvalid)
               << " rr=" << int(s.m_rready) << " wdata=0x" << std::hex << s.m_wdata;
            ctx.log.add("T01", os.str());
        } else if (dom == DOM_CFG && !s.eq_cfg(z)) {
            std::ostringstream os;
            os << "[" << tag << "] cfg_clk outputs non-zero during reset/pre-edge: "
               << "q=" << int(s.stat_quiesced) << " b=" << int(s.stat_busy)
               << " pulses=" << int(s.stat_wr_done_pulse) << "/" << int(s.stat_rd_done_pulse)
               << "/" << int(s.stat_err_resp_pulse)
               << " cnt=" << s.stat_wr_cnt << "/" << s.stat_rd_cnt << "/" << s.stat_err_cnt;
            ctx.log.add("T01", os.str());
        }
    }

    void init_inputs_in_reset() {
        async_tb::set_bits(dut->s_clk, 0, 1, 0);
        async_tb::set_bits(dut->m_clk, 0, 1, 0);
        async_tb::set_bits(dut->cfg_clk, 0, 1, 0);
        async_tb::set_bits(dut->s_rst_n, 0, 1, 0);
        async_tb::set_bits(dut->m_rst_n, 0, 1, 0);
        async_tb::set_bits(dut->cfg_rst_n, 0, 1, 0);
        rst_n_state = {false, false, false};
        seen_post_release_rise = {false, false, false};

        clear_axi_inputs();
        cfg_quiesce_req_drv = false;
        cfg_stat_clr_drv = false;
        cfg_stat_clr_pulse_req = false;
        async_tb::set_bits(dut->cfg_quiesce_req, 0, 1, 0);
        async_tb::set_bits(dut->cfg_stat_clr, 0, 1, 0);

        dut->eval();
        reset_scoreboard_state(true, true, true);
    }

    void clear_axi_inputs() {
        async_tb::set_bits(dut->s_awvalid, 0, 1, 0);
        async_tb::set_bits(dut->s_awid, 0, ID_W, 0);
        async_tb::set_bits(dut->s_awaddr, 0, ADDR_W, 0);
        async_tb::set_bits(dut->s_awlen, 0, 4, 0);
        async_tb::set_bits(dut->s_awsize, 0, 3, 0);
        async_tb::set_bits(dut->s_awburst, 0, 2, 0);

        async_tb::set_bits(dut->s_wvalid, 0, 1, 0);
        async_tb::set_bits(dut->s_wdata, 0, DATA_W, 0);
        async_tb::set_bits(dut->s_wstrb, 0, STRB_W, 0);
        async_tb::set_bits(dut->s_wlast, 0, 1, 0);

        async_tb::set_bits(dut->s_bready, 0, 1, 1);

        async_tb::set_bits(dut->s_arvalid, 0, 1, 0);
        async_tb::set_bits(dut->s_arid, 0, ID_W, 0);
        async_tb::set_bits(dut->s_araddr, 0, ADDR_W, 0);
        async_tb::set_bits(dut->s_arlen, 0, 4, 0);
        async_tb::set_bits(dut->s_arsize, 0, 3, 0);
        async_tb::set_bits(dut->s_arburst, 0, 2, 0);

        async_tb::set_bits(dut->s_rready, 0, 1, 1);

        async_tb::set_bits(dut->m_awready, 0, 1, 1);
        async_tb::set_bits(dut->m_wready, 0, 1, 1);
        async_tb::set_bits(dut->m_bvalid, 0, 1, 0);
        async_tb::set_bits(dut->m_bid, 0, ID_W, 0);
        async_tb::set_bits(dut->m_bresp, 0, 2, 0);

        async_tb::set_bits(dut->m_arready, 0, 1, 1);
        async_tb::set_bits(dut->m_rvalid, 0, 1, 0);
        async_tb::set_bits(dut->m_rid, 0, ID_W, 0);
        async_tb::set_bits(dut->m_rdata, 0, DATA_W, 0);
        async_tb::set_bits(dut->m_rresp, 0, 2, 0);
        async_tb::set_bits(dut->m_rlast, 0, 1, 0);
    }

    // Assert or release a single domain's async reset immediately at current timestamp
    void set_reset(unsigned dom, bool rst_n_val) {
        const bool prev = rst_n_state[dom];
        rst_n_state[dom] = rst_n_val;
        if (dom == DOM_S) {
            async_tb::set_bits(dut->s_rst_n, 0, 1, rst_n_val ? 1ULL : 0ULL);
        } else if (dom == DOM_M) {
            async_tb::set_bits(dut->m_rst_n, 0, 1, rst_n_val ? 1ULL : 0ULL);
        } else {
            async_tb::set_bits(dut->cfg_rst_n, 0, 1, rst_n_val ? 1ULL : 0ULL);
        }

        if (!rst_n_val) {
            seen_post_release_rise[dom] = false;
            // Per ENV-003/ENV-004, inputs valid / clr are 0 while in reset window
            if (dom == DOM_S) {
                mst_aw_active = false;
                mst_w_active  = false;
                mst_ar_active = false;
                async_tb::set_bits(dut->s_awvalid, 0, 1, 0);
                async_tb::set_bits(dut->s_wvalid, 0, 1, 0);
                async_tb::set_bits(dut->s_arvalid, 0, 1, 0);
            } else if (dom == DOM_M) {
                slv_b_active = false;
                slv_r_active = false;
                async_tb::set_bits(dut->m_bvalid, 0, 1, 0);
                async_tb::set_bits(dut->m_rvalid, 0, 1, 0);
            } else {
                cfg_stat_clr_drv = false;
                cfg_stat_clr_pulse_req = false;
                prev_cfg_stat_clr_sampled = false;
                async_tb::set_bits(dut->cfg_stat_clr, 0, 1, 0);
            }
            reset_scoreboard_state(dom == DOM_S, dom == DOM_M, dom == DOM_CFG);
        } else if (!prev && rst_n_val) {
            seen_post_release_rise[dom] = false;
        }

        dut->eval();

        if (check_t01_reset_quiet) {
            if (!rst_n_val) {
                check_domain_all_zero(dom, "async_rst_assert");
            } else if (!prev && rst_n_val) {
                // Immediately after release, before first local posedge, outputs MUST stay 0 (T01)
                check_domain_all_zero(dom, "post_release_pre_edge");
            }
        }
    }

    bool all_domains_released_and_active() const {
        return rst_n_state[0] && rst_n_state[1] && rst_n_state[2] &&
               seen_post_release_rise[0] && seen_post_release_rise[1] && seen_post_release_rise[2];
    }

    // Standard reset + staggered or simultaneous release + wait for bridge ready
    bool reset_and_release(
        const std::array<unsigned, 3>& order = {DOM_S, DOM_M, DOM_CFG},
        const std::array<unsigned, 3>& gap_cycles = {0U, 0U, 0U},
        unsigned hold_cfg_cycles = 4U
    ) {
        allow_master_drive = false;
        allow_slave_drive  = false;
        clear_axi_inputs();
        cfg_quiesce_req_drv = false;
        cfg_stat_clr_drv = false;
        cfg_stat_clr_pulse_req = false;
        async_tb::set_bits(dut->cfg_quiesce_req, 0, 1, 0);
        async_tb::set_bits(dut->cfg_stat_clr, 0, 1, 0);

        set_reset(DOM_S, false);
        set_reset(DOM_M, false);
        set_reset(DOM_CFG, false);
        eng.step_domain_cycles(DOM_CFG, hold_cfg_cycles);

        for (size_t i = 0; i < 3; ++i) {
            if (gap_cycles[i] > 0U) {
                eng.step_domain_cycles(order[i], gap_cycles[i]);
            }
            set_reset(order[i], true);
        }

        // Wait until all 3 domains have had at least 1 post-release rising edge and idle address channels are ready (F17)
        bool ready = wait_until([this]() {
            return all_domains_released_and_active() &&
                   async_tb::get_bits(dut->s_awready, 0, 1) == 1ULL &&
                   async_tb::get_bits(dut->s_arready, 0, 1) == 1ULL;
        }, DOM_CFG, 64U);

        if (!ready) {
            // The bridge never presented a usable interface, so none of the clauses this case
            // declares can be observed: mark the case aborted so they are not credited vacuously.
            ctx.log.abort_case("s_awready/s_arready did not converge within 64 cfg_clk cycles after reset release");
        }

        allow_master_drive = true;
        allow_slave_drive  = true;
        return ready;
    }

    void reset_scoreboard_state(bool clear_s, bool clear_m, bool clear_cfg) {
        if (clear_s || clear_m) {
            exp_aw_q_.clear();
            exp_w_q_.clear();
            s_aw_lens_q_.clear();
            m_w_burst_counts_q_.clear();
            m_w_beat_idx_ = 0U;
            exp_ar_q_.clear();
            exp_r_q_.clear();
            for (auto& q : exp_b_by_id_) q.clear();
            for (auto& q : exp_r_by_id_) q.clear();
            for (auto& q : exp_ar_len_by_id_) q.clear();
            s_r_beat_idx_by_id_.fill(0U);
            slv_aw_q_.clear();
            slv_w_done_cnt_ = 0U;
            for (auto& q : slv_b_pending_) q.clear();
            for (auto& q : slv_r_pending_) q.clear();
            sb_rd_err_sticky_.fill(false);

            wr_aw_started_seq_ = 0;
            wr_w_started_seq_  = 0;
            wr_w_finished_seq_ = 0;
            wr_b_done_cnt_     = 0;
            rd_ar_started_cnt_ = 0;
            rd_rlast_done_cnt_ = 0;
            next_wr_enqueue_seq_ = 0;
            next_rd_enqueue_seq_ = 0;
            w_in_burst_sb_     = false;
            aw_fire_m_rises_.clear();

            for (auto& p : persist_) p.armed = false;
            beat_first_shown_.fill(false);
            last_out_fire_rises_.fill(0ULL);
        }
        if (clear_s || clear_cfg) {
            ev_wr_q_.clear();
            ev_rd_q_.clear();
            ev_err_q_.clear();
            idle_since_valid_ = false;
            busy_since_valid_ = false;
        }
        if (clear_cfg) {
            exp_wr_cnt_ = 0U;
            exp_rd_cnt_ = 0U;
            exp_err_cnt_ = 0U;
            prev_cfg_stat_clr_sampled = false;
        }
    }

    // --- Transaction Enqueue Helpers ---
    void enqueue_write(
        const AwBeat& aw,
        const std::vector<WBeat>& beats,
        WrOrder order = WrOrder::AW_FIRST,
        WrSlaveRecipe recipe = {},
        unsigned pre_gap = 0U,
        unsigned aw_w_gap = 0U,
        unsigned beat_gap = 0U
    ) {
        const uint64_t seq = ++next_wr_enqueue_seq_;
        AwBeat aw_masked = aw;
        aw_masked.id    &= ID_MASK;
        aw_masked.addr  &= ADDR_MASK;
        aw_masked.len   &= 0xFU;
        aw_masked.size  &= 0x7U;
        aw_masked.burst &= 0x3U;

        AwMasterItem aw_item{};
        aw_item.beat = aw_masked;
        aw_item.seq  = seq;

        if (order == WrOrder::AW_FIRST) {
            aw_item.delay_cycles = pre_gap;
        } else if (order == WrOrder::W_FIRST) {
            aw_item.wait_w_started = true;
            aw_item.delay_cycles   = aw_w_gap;
        } else if (order == WrOrder::W_COMPLETE_BEFORE_AW) {
            aw_item.wait_w_finished = true;
            aw_item.delay_cycles    = aw_w_gap;
        } else {
            aw_item.sync_same_cycle = true;
            aw_item.delay_cycles    = pre_gap;
        }
        mst_aw_q.push_back(aw_item);

        for (size_t i = 0; i < beats.size(); ++i) {
            WMasterItem wi{};
            wi.beat.data = beats[i].data & DATA_MASK;
            wi.beat.strb = beats[i].strb & STRB_MASK;
            wi.beat.last = (i + 1 == beats.size());
            wi.seq       = seq;
            wi.beat_idx  = static_cast<unsigned>(i);
            if (i == 0) {
                if (order == WrOrder::AW_FIRST) {
                    wi.wait_aw_fired = true;
                    wi.delay_cycles  = aw_w_gap;
                } else if (order == WrOrder::SAME_CYCLE) {
                    wi.sync_same_cycle = true;
                    wi.delay_cycles    = pre_gap;
                } else {
                    wi.delay_cycles = pre_gap;
                }
            } else {
                wi.delay_cycles = beat_gap;
            }
            mst_w_q.push_back(wi);
        }
        slv_wr_recipes.push_back(recipe);
    }

    void enqueue_write_auto(
        uint64_t id,
        uint64_t addr,
        uint8_t len,
        uint8_t size = 1U,
        uint8_t burst = BURST_INCR,
        WrOrder order = WrOrder::AW_FIRST,
        WrSlaveRecipe recipe = {},
        uint64_t data_seed = 0x10000ULL,
        unsigned pre_gap = 0U,
        unsigned aw_w_gap = 0U,
        unsigned beat_gap = 0U
    ) {
        AwBeat aw{id & ID_MASK, addr & ADDR_MASK, static_cast<uint8_t>(len & 0xFU),
                  static_cast<uint8_t>(size & 0x7U), static_cast<uint8_t>(burst & 0x3U)};
        std::vector<WBeat> beats;
        const size_t n = static_cast<size_t>(aw.len) + 1U;
        beats.reserve(n);
        for (size_t i = 0; i < n; ++i) {
            const uint64_t d = (data_seed + i * 0x1010101010101ULL + (id << 8)) & DATA_MASK;
            const uint64_t st = (((i % 3U) == 0U) ? STRB_MASK : ((1ULL << (i % STRB_W)) | 1ULL)) & STRB_MASK;
            beats.push_back(WBeat{d, st, i + 1 == n});
        }
        enqueue_write(aw, beats, order, recipe, pre_gap, aw_w_gap, beat_gap);
    }

    void enqueue_read(
        const ArBeat& ar,
        RdSlaveRecipe recipe = {},
        unsigned pre_gap = 0U
    ) {
        ArMasterItem item{};
        item.beat.id    = ar.id & ID_MASK;
        item.beat.addr  = ar.addr & ADDR_MASK;
        item.beat.len   = static_cast<uint8_t>(ar.len & 0xFU);
        item.beat.size  = static_cast<uint8_t>(ar.size & 0x7U);
        item.beat.burst = static_cast<uint8_t>(ar.burst & 0x3U);
        item.seq        = ++next_rd_enqueue_seq_;
        item.delay_cycles = pre_gap;
        mst_ar_q.push_back(item);
        slv_rd_recipes.push_back(std::move(recipe));
    }

    // --- Wait / Drain Helpers ---
    bool wait_until(const std::function<bool()>& pred, unsigned dom, uint64_t max_cycles) {
        const uint64_t start = eng.rises[dom];
        while (!pred()) {
            if (eng.rises[dom] - start >= max_cycles) return false;
            eng.step_next_edge();
        }
        return true;
    }

    bool all_traffic_drained() const {
        if (!mst_aw_q.empty() || !mst_w_q.empty() || !mst_ar_q.empty()) return false;
        if (mst_aw_active || mst_w_active || mst_ar_active) return false;
        if (slv_b_active || slv_r_active) return false;
        if (!exp_aw_q_.empty() || !exp_w_q_.empty() || !exp_ar_q_.empty() || !exp_r_q_.empty()) return false;
        if (!s_aw_lens_q_.empty() || !m_w_burst_counts_q_.empty()) return false;
        for (const auto& q : exp_b_by_id_) { if (!q.empty()) return false; }
        for (const auto& q : exp_r_by_id_) { if (!q.empty()) return false; }
        if (wr_inflight_sb() != 0 || rd_inflight_sb() != 0 || w_in_burst_sb_) return false;
        if (!ev_wr_q_.empty() || !ev_rd_q_.empty() || !ev_err_q_.empty()) return false;
        return true;
    }

    bool drain_all(uint64_t max_cfg_cycles = 2000U) {
        bool ok = wait_until([this]() {
            return all_traffic_drained() && async_tb::get_bits(dut->stat_busy, 0, 1) == 0ULL;
        }, DOM_CFG, max_cfg_cycles);
        if (!ok) {
            std::ostringstream os;
            os << "drain timeout: mst(aw=" << mst_aw_q.size() + (mst_aw_active ? 1 : 0)
               << ",w=" << mst_w_q.size() + (mst_w_active ? 1 : 0)
               << ",ar=" << mst_ar_q.size() + (mst_ar_active ? 1 : 0)
               << ") exp(aw=" << exp_aw_q_.size() << ",w=" << exp_w_q_.size()
               << ",ar=" << exp_ar_q_.size() << ",r=" << exp_r_q_.size()
               << ") inflight(wr=" << wr_inflight_sb() << ",rd=" << rd_inflight_sb()
               << ") ev(wr=" << ev_wr_q_.size() << ",rd=" << ev_rd_q_.size() << ",err=" << ev_err_q_.size()
               << ") busy=" << async_tb::get_bits(dut->stat_busy, 0, 1);
            ctx.log.add("T06", os.str());
        }
        return ok;
    }

    uint64_t wr_inflight_sb() const {
        const uint64_t started = std::max(wr_aw_started_seq_, wr_w_started_seq_);
        return (started >= wr_b_done_cnt_) ? (started - wr_b_done_cnt_) : 0ULL;
    }

    uint64_t rd_inflight_sb() const {
        return (rd_ar_started_cnt_ >= rd_rlast_done_cnt_) ? (rd_ar_started_cnt_ - rd_rlast_done_cnt_) : 0ULL;
    }

    void request_stat_clr_pulse() {
        cfg_stat_clr_pulse_req = true;
    }

    void set_quiesce_req(bool req) {
        cfg_quiesce_req_drv = req;
    }

    void set_all_ready_high() {
        pol_m_awready = ReadyPolicy{};
        pol_m_wready  = ReadyPolicy{};
        pol_m_arready = ReadyPolicy{};
        pol_s_bready  = ReadyPolicy{};
        pol_s_rready  = ReadyPolicy{};
    }

private:
    enum ChIdx : size_t { CH_MAW = 0, CH_MW = 1, CH_MAR = 2, CH_SB = 3, CH_SR = 4 };

    struct PersistState {
        bool     armed = false;
        uint64_t f0 = 0, f1 = 0, f2 = 0, f3 = 0, f4 = 0;
    };

    struct ExpAw {
        AwBeat   beat{};
        uint64_t src_m_rises = 0;
        uint64_t src_ps = 0;
    };
    struct ExpW {
        WBeat    beat{};
        uint64_t txn_seq = 0;
        uint64_t src_m_rises = 0;
        uint64_t src_ps = 0;
    };
    struct ExpAr {
        ArBeat   beat{};
        uint64_t src_m_rises = 0;
        uint64_t src_ps = 0;
    };
    struct ExpB {
        BBeat    beat{};
        uint64_t src_s_rises = 0;
        uint64_t src_ps = 0;
    };
    struct ExpR {
        RBeat    beat{};
        uint64_t src_s_rises = 0;
        uint64_t src_ps = 0;
    };
    struct SlvPendingB {
        BBeat    beat{};
        uint64_t ready_m_rises = 0;
    };
    struct SlvPendingR {
        uint64_t             id = 0;
        uint8_t              len = 0;
        unsigned             beat_idx = 0;
        uint64_t             data_seed = 0;
        std::vector<uint8_t> rresps;
        uint64_t             ready_m_rises = 0;
    };
    struct ExpEvent {
        uint64_t time_ps = 0;
        uint64_t cfg_rises = 0;
    };

    std::array<PersistState, 5> persist_{};
    std::array<bool, 5>         beat_first_shown_{false, false, false, false, false};
    std::array<uint64_t, 5>     last_out_fire_rises_{0, 0, 0, 0, 0};

    // Scoreboard queues
    std::deque<ExpAw>    exp_aw_q_;
    std::deque<ExpW>     exp_w_q_;
    std::deque<uint8_t>  s_aw_lens_q_;
    std::deque<unsigned> m_w_burst_counts_q_;
    unsigned             m_w_beat_idx_ = 0U;
    std::deque<ExpAr>  exp_ar_q_;
    std::deque<ExpR>   exp_r_q_;
    std::array<std::deque<ExpB>, NUM_IDS>    exp_b_by_id_{};
    std::array<std::deque<ExpR>, NUM_IDS>    exp_r_by_id_{};
    std::array<std::deque<uint8_t>, NUM_IDS> exp_ar_len_by_id_{};
    std::array<unsigned, NUM_IDS>            s_r_beat_idx_by_id_{};
    std::array<bool, NUM_IDS>                sb_rd_err_sticky_{};

    // Slave BFM internal queues
    std::deque<AwBeat> slv_aw_q_;
    uint64_t           slv_w_done_cnt_ = 0;
    std::array<std::deque<SlvPendingB>, NUM_IDS> slv_b_pending_{};
    std::array<std::deque<SlvPendingR>, NUM_IDS> slv_r_pending_{};

    // Event scoreboard
    std::deque<ExpEvent> ev_wr_q_;
    std::deque<ExpEvent> ev_rd_q_;
    std::deque<ExpEvent> ev_err_q_;

    // Upstream sequence counters
    uint64_t next_wr_enqueue_seq_ = 0;
    uint64_t next_rd_enqueue_seq_ = 0;
    uint64_t wr_aw_started_seq_   = 0;
    uint64_t wr_w_started_seq_    = 0;
    uint64_t wr_w_finished_seq_   = 0;
    uint64_t wr_b_done_cnt_       = 0;
    uint64_t rd_ar_started_cnt_   = 0;
    uint64_t rd_rlast_done_cnt_   = 0;
    bool     w_in_burst_sb_       = false;
    std::map<uint64_t, std::pair<uint64_t, uint64_t>> aw_fire_m_rises_;

    // Handshake flags captured at pre_edge, consumed at post_edge
    bool s_aw_fired_edge_ = false;
    bool s_w_fired_edge_  = false;
    bool s_ar_fired_edge_ = false;
    bool m_b_fired_edge_  = false;
    bool m_r_fired_edge_  = false;

    // Telemetry shadow counters
    uint16_t exp_wr_cnt_  = 0U;
    uint16_t exp_rd_cnt_  = 0U;
    uint16_t exp_err_cnt_ = 0U;

    // Busy convergence tracking
    bool     busy_since_valid_ = false;
    uint64_t busy_since_cfg_rises_ = 0;
    bool     idle_since_valid_ = false;
    uint64_t idle_since_cfg_rises_ = 0;

    void reconcile_w_burst_lens() {
        while (!s_aw_lens_q_.empty() && !m_w_burst_counts_q_.empty()) {
            const unsigned exp_beats = static_cast<unsigned>(s_aw_lens_q_.front()) + 1U;
            const unsigned got_beats = m_w_burst_counts_q_.front();
            s_aw_lens_q_.pop_front();
            m_w_burst_counts_q_.pop_front();
            if (got_beats != exp_beats) {
                std::ostringstream os;
                os << "m_w burst beat count mismatch: exp=" << exp_beats << " got=" << got_beats;
                ctx.log.add("F02", os.str());
            }
        }
    }

    void drive_clk(unsigned d, bool hi) {
        const uint64_t v = hi ? 1ULL : 0ULL;
        if (d == DOM_S)        async_tb::set_bits(dut->s_clk, 0, 1, v);
        else if (d == DOM_M)   async_tb::set_bits(dut->m_clk, 0, 1, v);
        else                   async_tb::set_bits(dut->cfg_clk, 0, 1, v);
    }

    void check_persist(ChIdx ch, bool valid, bool ready, uint64_t f0, uint64_t f1, uint64_t f2, uint64_t f3, uint64_t f4, const char* name) {
        auto& p = persist_[static_cast<size_t>(ch)];
        if (p.armed) {
            if (!valid || p.f0 != f0 || p.f1 != f1 || p.f2 != f2 || p.f3 != f3 || p.f4 != f4) {
                std::ostringstream os;
                os << name << " violated T04 persistence under ready=0 (valid=" << int(valid)
                   << " prev=(" << std::hex << p.f0 << "," << p.f1 << "," << p.f2 << "," << p.f3 << "," << p.f4
                   << ") cur=(" << f0 << "," << f1 << "," << f2 << "," << f3 << "," << f4 << "))";
                ctx.log.add("T04", os.str());
            }
        }
        if (valid && !ready) {
            p.armed = true;
            p.f0 = f0; p.f1 = f1; p.f2 = f2; p.f3 = f3; p.f4 = f4;
        } else {
            p.armed = false;
        }
    }

    void on_pre_edge(unsigned d, bool rising) {
        if (user_pre_edge) user_pre_edge(d, rising);
        if (!rising) return;

        // T01: Check quiet while in reset or before first post-release rising edge
        if (check_t01_reset_quiet && (!rst_n_state[d] || !seen_post_release_rise[d])) {
            check_domain_all_zero(d, rst_n_state[d] ? "pre_first_rise_after_release" : "during_reset_rise");
        }

        if (!rst_n_state[d]) return;

        if (d == DOM_S)        sample_s_pre_edge();
        else if (d == DOM_M)   sample_m_pre_edge();
        else                   sample_cfg_pre_edge();
    }

    void on_post_edge(unsigned d, bool rising) {
        if (rising && rst_n_state[d]) {
            seen_post_release_rise[d] = true;
            // Adjust simultaneous-edge trigger timestamps per T06/T11 ("first target rise strictly AFTER source edge")
            if (d == DOM_M) {
                if (!exp_aw_q_.empty() && exp_aw_q_.back().src_ps == eng.now_ps) exp_aw_q_.back().src_m_rises = eng.rises[DOM_M];
                if (!exp_w_q_.empty()  && exp_w_q_.back().src_ps  == eng.now_ps) exp_w_q_.back().src_m_rises  = eng.rises[DOM_M];
                if (!exp_ar_q_.empty() && exp_ar_q_.back().src_ps == eng.now_ps) exp_ar_q_.back().src_m_rises = eng.rises[DOM_M];
                if (!aw_fire_m_rises_.empty()) {
                    auto it = std::prev(aw_fire_m_rises_.end());
                    if (it->second.second == eng.now_ps) it->second.first = eng.rises[DOM_M];
                }
            } else if (d == DOM_S) {
                for (auto& q : exp_b_by_id_) {
                    if (!q.empty() && q.back().src_ps == eng.now_ps) q.back().src_s_rises = eng.rises[DOM_S];
                }
                if (!exp_r_q_.empty() && exp_r_q_.back().src_ps == eng.now_ps) exp_r_q_.back().src_s_rises = eng.rises[DOM_S];
            } else {
                if (!ev_wr_q_.empty() && ev_wr_q_.back().time_ps == eng.now_ps) ev_wr_q_.back().cfg_rises = eng.rises[DOM_CFG];
                if (!ev_rd_q_.empty() && ev_rd_q_.back().time_ps == eng.now_ps) ev_rd_q_.back().cfg_rises = eng.rises[DOM_CFG];
                for (auto it = ev_err_q_.rbegin(); it != ev_err_q_.rend() && it->time_ps == eng.now_ps; ++it) {
                    it->cfg_rises = eng.rises[DOM_CFG];
                }
            }
        }
        if (rising && rst_n_state[d]) {
            // Snapshot outputs before changing TB inputs to detect illegal combinational feedthrough (T08)
            const OutSnapshot before = check_t08_no_comb_out ? capture_outputs() : OutSnapshot{};
            if (d == DOM_S)        drive_s_post_edge();
            else if (d == DOM_M)   drive_m_post_edge();
            else                   drive_cfg_post_edge();

            if (check_t08_no_comb_out && all_domains_released_and_active()) {
                dut->eval();
                const OutSnapshot after = capture_outputs();
                if (!before.eq_s(after) || !before.eq_m(after)) {
                    ctx.log.add("T03", "AXI output port changed combinationally when input changed between clock edges");
                }
                if (!before.eq_cfg(after)) {
                    ctx.log.add("T07", "cfg output port changed combinationally when input changed between clock edges");
                }
            }
        }
        if (user_post_edge) user_post_edge(d, rising);
    }

    void sample_s_pre_edge() {
        const uint64_t cur_s_edge = eng.rises[DOM_S] + 1ULL;
        const bool awv = async_tb::get_bits(dut->s_awvalid, 0, 1) != 0ULL;
        const bool awr = async_tb::get_bits(dut->s_awready, 0, 1) != 0ULL;
        const bool wv  = async_tb::get_bits(dut->s_wvalid, 0, 1) != 0ULL;
        const bool wr  = async_tb::get_bits(dut->s_wready, 0, 1) != 0ULL;
        const bool bv  = async_tb::get_bits(dut->s_bvalid, 0, 1) != 0ULL;
        const bool br  = async_tb::get_bits(dut->s_bready, 0, 1) != 0ULL;
        const bool arv = async_tb::get_bits(dut->s_arvalid, 0, 1) != 0ULL;
        const bool arr = async_tb::get_bits(dut->s_arready, 0, 1) != 0ULL;
        const bool rv  = async_tb::get_bits(dut->s_rvalid, 0, 1) != 0ULL;
        const bool rr  = async_tb::get_bits(dut->s_rready, 0, 1) != 0ULL;

        const uint64_t s_bid   = async_tb::get_bits(dut->s_bid, 0, ID_W);
        const uint8_t  s_bresp = static_cast<uint8_t>(async_tb::get_bits(dut->s_bresp, 0, 2));
        const uint64_t s_rid   = async_tb::get_bits(dut->s_rid, 0, ID_W);
        const uint64_t s_rdata = async_tb::get_bits(dut->s_rdata, 0, DATA_W);
        const uint8_t  s_rresp = static_cast<uint8_t>(async_tb::get_bits(dut->s_rresp, 0, 2));
        const bool     s_rlast = async_tb::get_bits(dut->s_rlast, 0, 1) != 0ULL;

        // T04 persistence check on s_b and s_r
        if (check_t04_persistence && seen_post_release_rise[DOM_S]) {
            check_persist(CH_SB, bv, br, s_bid, s_bresp, 0, 0, 0, "s_b");
            check_persist(CH_SR, rv, rr, s_rid, s_rdata, s_rresp, s_rlast ? 1ULL : 0ULL, 0, "s_r");
        }
        if (awv && !awr) ++stall_cycles_s_aw;
        if (wv  && !wr)  ++stall_cycles_s_w;
        if (arv && !arr) ++stall_cycles_s_ar;
        if (bv && !br) ++stall_cycles_s_b;
        if (rv && !rr) ++stall_cycles_s_r;

        // T06 latency check on first presentation of s_b / s_r
        if (bv && !beat_first_shown_[CH_SB]) {
            beat_first_shown_[CH_SB] = true;
            if (check_t06_latency && all_domains_released_and_active() && s_bid < NUM_IDS && !exp_b_by_id_[s_bid].empty()) {
                const uint64_t start = std::max(exp_b_by_id_[s_bid].front().src_s_rises, last_out_fire_rises_[CH_SB]);
                if (cur_s_edge > start) {
                    const uint64_t lat = cur_s_edge - start;
                    if (lat > max_lat_b) max_lat_b = lat;
                    if (lat > 16ULL) {
                        ctx.log.add("T06", "s_b forwarding latency exceeded 16 s_clk cycles: " + std::to_string(lat));
                    }
                }
            }
        }
        if (rv && !beat_first_shown_[CH_SR]) {
            beat_first_shown_[CH_SR] = true;
            if (check_t06_latency && all_domains_released_and_active() && !exp_r_q_.empty()) {
                const uint64_t start = std::max(exp_r_q_.front().src_s_rises, last_out_fire_rises_[CH_SR]);
                if (cur_s_edge > start) {
                    const uint64_t lat = cur_s_edge - start;
                    if (lat > max_lat_r) max_lat_r = lat;
                    if (lat > 16ULL) {
                        ctx.log.add("T06", "s_r forwarding latency exceeded 16 s_clk cycles: " + std::to_string(lat));
                    }
                }
            }
        }

        // Upstream AW handshake
        s_aw_fired_edge_ = (awv && awr);
        if (s_aw_fired_edge_) {
            ++total_s_aw_fires;
            ++wr_aw_started_seq_;
            AwBeat aw{};
            aw.id    = async_tb::get_bits(dut->s_awid, 0, ID_W);
            aw.addr  = async_tb::get_bits(dut->s_awaddr, 0, ADDR_W);
            aw.len   = static_cast<uint8_t>(async_tb::get_bits(dut->s_awlen, 0, 4));
            aw.size  = static_cast<uint8_t>(async_tb::get_bits(dut->s_awsize, 0, 3));
            aw.burst = static_cast<uint8_t>(async_tb::get_bits(dut->s_awburst, 0, 2));
            exp_aw_q_.push_back(ExpAw{aw, eng.rises[DOM_M], eng.now_ps});
            s_aw_lens_q_.push_back(aw.len);
            reconcile_w_burst_lens();
            aw_fire_m_rises_[wr_aw_started_seq_] = {eng.rises[DOM_M], eng.now_ps};
            if (aw_fire_m_rises_.size() > 256U) {
                aw_fire_m_rises_.erase(aw_fire_m_rises_.begin());
            }
        }

        // Upstream W handshake
        s_w_fired_edge_ = (wv && wr);
        if (s_w_fired_edge_) {
            ++total_s_w_fires;
            WBeat wb{};
            wb.data = async_tb::get_bits(dut->s_wdata, 0, DATA_W);
            wb.strb = async_tb::get_bits(dut->s_wstrb, 0, STRB_W);
            wb.last = async_tb::get_bits(dut->s_wlast, 0, 1) != 0ULL;
            if (!w_in_burst_sb_) {
                ++wr_w_started_seq_;
            }
            const uint64_t cur_w_seq = wr_w_started_seq_;
            w_in_burst_sb_ = !wb.last;
            if (wb.last) {
                ++wr_w_finished_seq_;
            }
            exp_w_q_.push_back(ExpW{wb, cur_w_seq, eng.rises[DOM_M], eng.now_ps});
        }

        // Upstream AR handshake
        s_ar_fired_edge_ = (arv && arr);
        if (s_ar_fired_edge_) {
            ++total_s_ar_fires;
            ++rd_ar_started_cnt_;
            ArBeat ar{};
            ar.id    = async_tb::get_bits(dut->s_arid, 0, ID_W);
            ar.addr  = async_tb::get_bits(dut->s_araddr, 0, ADDR_W);
            ar.len   = static_cast<uint8_t>(async_tb::get_bits(dut->s_arlen, 0, 4));
            ar.size  = static_cast<uint8_t>(async_tb::get_bits(dut->s_arsize, 0, 3));
            ar.burst = static_cast<uint8_t>(async_tb::get_bits(dut->s_arburst, 0, 2));
            exp_ar_q_.push_back(ExpAr{ar, eng.rises[DOM_M], eng.now_ps});
            exp_ar_len_by_id_[ar.id].push_back(ar.len);
        }

        // Upstream B handshake
        if (bv && !all_domains_released_and_active() && check_t02_spurious) {
            ctx.log.add("T02", "spurious s_bvalid before all domains released");
        }
        if (bv && br) {
            ++total_s_b_fires;
            last_out_fire_rises_[CH_SB] = cur_s_edge;
            beat_first_shown_[CH_SB] = false;
            ++wr_b_done_cnt_;

            if (s_bid >= NUM_IDS || exp_b_by_id_[s_bid].empty()) {
                ctx.log.add(all_domains_released_and_active() ? "F06" : "T02",
                            "unexpected s_b response with id=" + std::to_string(s_bid));
            } else {
                const ExpB eb = exp_b_by_id_[s_bid].front();
                exp_b_by_id_[s_bid].pop_front();
                if (eb.beat.id != s_bid || eb.beat.resp != s_bresp) {
                    std::ostringstream os;
                    os << "s_b mismatch: exp(id=" << eb.beat.id << ",resp=" << int(eb.beat.resp)
                       << ") got(id=" << s_bid << ",resp=" << int(s_bresp) << ")";
                    ctx.log.add("F06", os.str());
                }
            }

            if (telemetry_rate_checked) {
                ev_wr_q_.push_back(ExpEvent{eng.now_ps, eng.rises[DOM_CFG]});
                if (s_bresp != RESP_OKAY) {
                    ev_err_q_.push_back(ExpEvent{eng.now_ps, eng.rises[DOM_CFG]});
                }
            }
        }

        // Upstream R handshake
        if (rv && !all_domains_released_and_active() && check_t02_spurious) {
            ctx.log.add("T02", "spurious s_rvalid before all domains released");
        }
        if (rv && rr) {
            ++total_s_r_fires;
            last_out_fire_rises_[CH_SR] = cur_s_edge;
            beat_first_shown_[CH_SR] = false;

            if (exp_r_q_.empty()) {
                ctx.log.add(all_domains_released_and_active() ? "F04" : "T02",
                            "unexpected s_r beat (global exp_r_q empty)");
            } else {
                const ExpR er = exp_r_q_.front();
                exp_r_q_.pop_front();
                if (er.beat.id != s_rid || er.beat.data != s_rdata ||
                    er.beat.resp != s_rresp || er.beat.last != s_rlast) {
                    std::ostringstream os;
                    os << "s_r mismatch: exp(id=" << er.beat.id << ",data=0x" << std::hex << er.beat.data
                       << ",resp=" << std::dec << int(er.beat.resp) << ",last=" << int(er.beat.last)
                       << ") got(id=" << s_rid << ",data=0x" << std::hex << s_rdata
                       << ",resp=" << std::dec << int(s_rresp) << ",last=" << int(s_rlast) << ")";
                    ctx.log.add("F04", os.str());
                }
            }

            if (s_rid >= NUM_IDS || exp_r_by_id_[s_rid].empty()) {
                ctx.log.add("F06", "unexpected s_r beat for id=" + std::to_string(s_rid));
            } else {
                const ExpR er_id = exp_r_by_id_[s_rid].front();
                exp_r_by_id_[s_rid].pop_front();
                if (er_id.beat.id != s_rid || er_id.beat.data != s_rdata ||
                    er_id.beat.resp != s_rresp || er_id.beat.last != s_rlast) {
                    ctx.log.add("F06", "s_r per-ID order/payload mismatch for id=" + std::to_string(s_rid));
                }
            }

            // Verify R beat count vs AR len + 1
            if (s_rid < NUM_IDS && !exp_ar_len_by_id_[s_rid].empty()) {
                const unsigned exp_len = exp_ar_len_by_id_[s_rid].front();
                const unsigned cur_idx = s_r_beat_idx_by_id_[s_rid];
                const bool should_last = (cur_idx == exp_len);
                if (s_rlast != should_last) {
                    std::ostringstream os;
                    os << "s_rlast mismatch on id=" << s_rid << " beat=" << cur_idx
                       << " arlen=" << exp_len << " got_last=" << int(s_rlast);
                    ctx.log.add("F04", os.str());
                }
                if (s_rlast) {
                    s_r_beat_idx_by_id_[s_rid] = 0U;
                    exp_ar_len_by_id_[s_rid].pop_front();
                } else {
                    s_r_beat_idx_by_id_[s_rid] = cur_idx + 1U;
                }
            }

            // Per-RID sticky error & read completion telemetry
            if (s_rid < NUM_IDS) {
                if (s_rresp != RESP_OKAY) sb_rd_err_sticky_[s_rid] = true;
                if (s_rlast) {
                    ++total_s_rlast_fires;
                    ++rd_rlast_done_cnt_;
                    if (telemetry_rate_checked) {
                        ev_rd_q_.push_back(ExpEvent{eng.now_ps, eng.rises[DOM_CFG]});
                        if (sb_rd_err_sticky_[s_rid]) {
                            ev_err_q_.push_back(ExpEvent{eng.now_ps, eng.rises[DOM_CFG]});
                        }
                    }
                    sb_rd_err_sticky_[s_rid] = false;
                }
            }
        }

        // Peak inflight & busy/idle edge tracking
        const uint64_t wi = wr_inflight_sb();
        const uint64_t ri = rd_inflight_sb();
        if (wi > peak_inflight_wr) peak_inflight_wr = wi;
        if (ri > peak_inflight_rd) peak_inflight_rd = ri;

        const bool any_inflight = (wi > 0ULL) || (ri > 0ULL) || w_in_burst_sb_;
        if (all_domains_released_and_active()) {
            if (any_inflight) {
                idle_since_valid_ = false;
                if (!busy_since_valid_) {
                    busy_since_valid_ = true;
                    busy_since_cfg_rises_ = eng.rises[DOM_CFG];
                }
            } else {
                busy_since_valid_ = false;
                if (!idle_since_valid_) {
                    idle_since_valid_ = true;
                    idle_since_cfg_rises_ = eng.rises[DOM_CFG];
                }
            }
        }
    }

    void drive_s_post_edge() {
        // Retire fired master beats
        if (s_aw_fired_edge_) {
            mst_aw_active = false;
            s_aw_fired_edge_ = false;
        }
        if (s_w_fired_edge_) {
            mst_w_active = false;
            s_w_fired_edge_ = false;
        }
        if (s_ar_fired_edge_) {
            mst_ar_active = false;
            s_ar_fired_edge_ = false;
        }

        // Launch next master beats obeying ENV-002 (never modify active valid beat)
        if (allow_master_drive && all_domains_released_and_active()) {
            // Check SAME_CYCLE synchronization between head of AW and head of W
            bool same_cycle_launch = false;
            if (!mst_aw_active && !mst_w_active && !mst_aw_q.empty() && !mst_w_q.empty()) {
                auto& awh = mst_aw_q.front();
                auto& wh  = mst_w_q.front();
                if (awh.sync_same_cycle && wh.sync_same_cycle && awh.seq == wh.seq) {
                    if (!awh.countdown_armed) {
                        awh.wait_countdown = awh.delay_cycles;
                        awh.countdown_armed = true;
                    }
                    if (awh.wait_countdown == 0ULL) {
                        mst_aw_cur = awh;
                        mst_aw_q.pop_front();
                        mst_aw_active = true;
                        mst_w_cur = wh;
                        mst_w_q.pop_front();
                        mst_w_active = true;
                        same_cycle_launch = true;
                    } else {
                        --awh.wait_countdown;
                    }
                }
            }

            if (!same_cycle_launch) {
                // AW launch
                if (!mst_aw_active && !mst_aw_q.empty()) {
                    auto& awh = mst_aw_q.front();
                    if (!awh.sync_same_cycle) {
                        bool prereq = true;
                        if (awh.wait_w_started  && wr_w_started_seq_  < awh.seq) prereq = false;
                        if (awh.wait_w_finished && wr_w_finished_seq_ < awh.seq) prereq = false;
                        if (prereq) {
                            if (!awh.countdown_armed) {
                                awh.wait_countdown = awh.delay_cycles;
                                awh.countdown_armed = true;
                            }
                            if (awh.wait_countdown == 0ULL) {
                                mst_aw_cur = awh;
                                mst_aw_q.pop_front();
                                mst_aw_active = true;
                            } else {
                                --awh.wait_countdown;
                            }
                        }
                    }
                }
                // W launch
                if (!mst_w_active && !mst_w_q.empty()) {
                    auto& wh = mst_w_q.front();
                    if (!wh.sync_same_cycle) {
                        bool prereq = true;
                        if (wh.wait_aw_fired && wr_aw_started_seq_ < wh.seq) prereq = false;
                        if (prereq) {
                            if (!wh.countdown_armed) {
                                wh.wait_countdown = wh.delay_cycles;
                                wh.countdown_armed = true;
                            }
                            if (wh.wait_countdown == 0ULL) {
                                mst_w_cur = wh;
                                mst_w_q.pop_front();
                                mst_w_active = true;
                            } else {
                                --wh.wait_countdown;
                            }
                        }
                    }
                }
            }

            // AR launch
            if (!mst_ar_active && !mst_ar_q.empty()) {
                auto& arh = mst_ar_q.front();
                if (!arh.countdown_armed) {
                    arh.wait_countdown = arh.delay_cycles;
                    arh.countdown_armed = true;
                }
                if (arh.wait_countdown == 0ULL) {
                    mst_ar_cur = arh;
                    mst_ar_q.pop_front();
                    mst_ar_active = true;
                } else {
                    --arh.wait_countdown;
                }
            }
        }

        // Apply driven master signals
        if (mst_aw_active) {
            async_tb::set_bits(dut->s_awvalid, 0, 1, 1ULL);
            async_tb::set_bits(dut->s_awid, 0, ID_W, mst_aw_cur.beat.id);
            async_tb::set_bits(dut->s_awaddr, 0, ADDR_W, mst_aw_cur.beat.addr);
            async_tb::set_bits(dut->s_awlen, 0, 4, mst_aw_cur.beat.len);
            async_tb::set_bits(dut->s_awsize, 0, 3, mst_aw_cur.beat.size);
            async_tb::set_bits(dut->s_awburst, 0, 2, mst_aw_cur.beat.burst);
        } else {
            async_tb::set_bits(dut->s_awvalid, 0, 1, 0ULL);
        }

        if (mst_w_active) {
            async_tb::set_bits(dut->s_wvalid, 0, 1, 1ULL);
            async_tb::set_bits(dut->s_wdata, 0, DATA_W, mst_w_cur.beat.data);
            async_tb::set_bits(dut->s_wstrb, 0, STRB_W, mst_w_cur.beat.strb);
            async_tb::set_bits(dut->s_wlast, 0, 1, mst_w_cur.beat.last ? 1ULL : 0ULL);
        } else {
            async_tb::set_bits(dut->s_wvalid, 0, 1, 0ULL);
        }

        if (mst_ar_active) {
            async_tb::set_bits(dut->s_arvalid, 0, 1, 1ULL);
            async_tb::set_bits(dut->s_arid, 0, ID_W, mst_ar_cur.beat.id);
            async_tb::set_bits(dut->s_araddr, 0, ADDR_W, mst_ar_cur.beat.addr);
            async_tb::set_bits(dut->s_arlen, 0, 4, mst_ar_cur.beat.len);
            async_tb::set_bits(dut->s_arsize, 0, 3, mst_ar_cur.beat.size);
            async_tb::set_bits(dut->s_arburst, 0, 2, mst_ar_cur.beat.burst);
        } else {
            async_tb::set_bits(dut->s_arvalid, 0, 1, 0ULL);
        }

        // Upstream ready policies
        async_tb::set_bits(dut->s_bready, 0, 1, pol_s_bready.next(rng) ? 1ULL : 0ULL);
        async_tb::set_bits(dut->s_rready, 0, 1, pol_s_rready.next(rng) ? 1ULL : 0ULL);
    }

    void sample_m_pre_edge() {
        const uint64_t cur_m_edge = eng.rises[DOM_M] + 1ULL;
        const bool awv = async_tb::get_bits(dut->m_awvalid, 0, 1) != 0ULL;
        const bool awr = async_tb::get_bits(dut->m_awready, 0, 1) != 0ULL;
        const bool wv  = async_tb::get_bits(dut->m_wvalid, 0, 1) != 0ULL;
        const bool wr  = async_tb::get_bits(dut->m_wready, 0, 1) != 0ULL;
        const bool bv  = async_tb::get_bits(dut->m_bvalid, 0, 1) != 0ULL;
        const bool br  = async_tb::get_bits(dut->m_bready, 0, 1) != 0ULL;
        const bool arv = async_tb::get_bits(dut->m_arvalid, 0, 1) != 0ULL;
        const bool arr = async_tb::get_bits(dut->m_arready, 0, 1) != 0ULL;
        const bool rv  = async_tb::get_bits(dut->m_rvalid, 0, 1) != 0ULL;
        const bool rr  = async_tb::get_bits(dut->m_rready, 0, 1) != 0ULL;

        const uint64_t m_awid    = async_tb::get_bits(dut->m_awid, 0, ID_W);
        const uint64_t m_awaddr  = async_tb::get_bits(dut->m_awaddr, 0, ADDR_W);
        const uint8_t  m_awlen   = static_cast<uint8_t>(async_tb::get_bits(dut->m_awlen, 0, 4));
        const uint8_t  m_awsize  = static_cast<uint8_t>(async_tb::get_bits(dut->m_awsize, 0, 3));
        const uint8_t  m_awburst = static_cast<uint8_t>(async_tb::get_bits(dut->m_awburst, 0, 2));

        const uint64_t m_wdata   = async_tb::get_bits(dut->m_wdata, 0, DATA_W);
        const uint64_t m_wstrb   = async_tb::get_bits(dut->m_wstrb, 0, STRB_W);
        const bool     m_wlast   = async_tb::get_bits(dut->m_wlast, 0, 1) != 0ULL;

        const uint64_t m_arid    = async_tb::get_bits(dut->m_arid, 0, ID_W);
        const uint64_t m_araddr  = async_tb::get_bits(dut->m_araddr, 0, ADDR_W);
        const uint8_t  m_arlen   = static_cast<uint8_t>(async_tb::get_bits(dut->m_arlen, 0, 4));
        const uint8_t  m_arsize  = static_cast<uint8_t>(async_tb::get_bits(dut->m_arsize, 0, 3));
        const uint8_t  m_arburst = static_cast<uint8_t>(async_tb::get_bits(dut->m_arburst, 0, 2));

        // T04 persistence check on m_aw, m_w, m_ar
        if (check_t04_persistence && seen_post_release_rise[DOM_M]) {
            check_persist(CH_MAW, awv, awr, m_awid, m_awaddr, m_awlen, m_awsize, m_awburst, "m_aw");
            check_persist(CH_MW,  wv,  wr,  m_wdata, m_wstrb, m_wlast ? 1ULL : 0ULL, 0, 0, "m_w");
            check_persist(CH_MAR, arv, arr, m_arid, m_araddr, m_arlen, m_arsize, m_arburst, "m_ar");
        }
        if (awv && !awr) ++stall_cycles_m_aw;
        if (wv  && !wr)  ++stall_cycles_m_w;
        if (arv && !arr) ++stall_cycles_m_ar;

        // Spurious valid check during reset window
        if ((awv || wv || arv) && !all_domains_released_and_active() && check_t02_spurious) {
            ctx.log.add("T02", "spurious m_awvalid/m_wvalid/m_arvalid before all domains released");
        }

        // T06 latency check on first presentation of m_aw, m_w, m_ar
        if (awv && !beat_first_shown_[CH_MAW]) {
            beat_first_shown_[CH_MAW] = true;
            if (check_t06_latency && all_domains_released_and_active() && !exp_aw_q_.empty()) {
                const uint64_t start = std::max(exp_aw_q_.front().src_m_rises, last_out_fire_rises_[CH_MAW]);
                if (cur_m_edge > start) {
                    const uint64_t lat = cur_m_edge - start;
                    if (lat > max_lat_aw) max_lat_aw = lat;
                    if (lat > 16ULL) {
                        ctx.log.add("T06", "m_aw forwarding latency exceeded 16 m_clk cycles: " + std::to_string(lat));
                    }
                }
            }
        }
        if (wv && !beat_first_shown_[CH_MW]) {
            beat_first_shown_[CH_MW] = true;
            if (check_t06_latency && all_domains_released_and_active() && !exp_w_q_.empty()) {
                const auto& ew = exp_w_q_.front();
                auto it = aw_fire_m_rises_.find(ew.txn_seq);
                if (it != aw_fire_m_rises_.end()) {
                    const uint64_t src_trig = std::max(ew.src_m_rises, it->second.first);
                    const uint64_t start    = std::max(src_trig, last_out_fire_rises_[CH_MW]);
                    if (cur_m_edge > start) {
                        const uint64_t lat = cur_m_edge - start;
                        if (lat > max_lat_w) max_lat_w = lat;
                        if (lat > 16ULL) {
                            ctx.log.add("T06", "m_w forwarding latency exceeded 16 m_clk cycles: " + std::to_string(lat));
                        }
                    }
                }
            }
        }
        if (arv && !beat_first_shown_[CH_MAR]) {
            beat_first_shown_[CH_MAR] = true;
            if (check_t06_latency && all_domains_released_and_active() && !exp_ar_q_.empty()) {
                const uint64_t start = std::max(exp_ar_q_.front().src_m_rises, last_out_fire_rises_[CH_MAR]);
                if (cur_m_edge > start) {
                    const uint64_t lat = cur_m_edge - start;
                    if (lat > max_lat_ar) max_lat_ar = lat;
                    if (lat > 16ULL) {
                        ctx.log.add("T06", "m_ar forwarding latency exceeded 16 m_clk cycles: " + std::to_string(lat));
                    }
                }
            }
        }

        // Downstream AW handshake
        if (awv && awr) {
            ++total_m_aw_fires;
            last_out_fire_rises_[CH_MAW] = cur_m_edge;
            beat_first_shown_[CH_MAW] = false;
            if (exp_aw_q_.empty()) {
                ctx.log.add("F01", "unexpected m_aw beat (exp_aw_q empty)");
            } else {
                const AwBeat exp = exp_aw_q_.front().beat;
                exp_aw_q_.pop_front();
                if (exp.id != m_awid || exp.addr != m_awaddr || exp.len != m_awlen ||
                    exp.size != m_awsize || exp.burst != m_awburst) {
                    std::ostringstream os;
                    os << "m_aw mismatch: exp(id=" << exp.id << ",addr=0x" << std::hex << exp.addr
                       << ",len=" << std::dec << int(exp.len) << ",size=" << int(exp.size)
                       << ",burst=" << int(exp.burst) << ") got(id=" << m_awid << ",addr=0x"
                       << std::hex << m_awaddr << ",len=" << std::dec << int(m_awlen)
                       << ",size=" << int(m_awsize) << ",burst=" << int(m_awburst) << ")";
                    ctx.log.add("F01", os.str());
                }
            }
            slv_aw_q_.push_back(AwBeat{m_awid, m_awaddr, m_awlen, m_awsize, m_awburst});
        }

        // Downstream W handshake
        if (wv && wr) {
            ++total_m_w_fires;
            last_out_fire_rises_[CH_MW] = cur_m_edge;
            beat_first_shown_[CH_MW] = false;
            if (exp_w_q_.empty()) {
                ctx.log.add("F02", "unexpected m_w beat (exp_w_q empty)");
            } else {
                const ExpW ew = exp_w_q_.front();
                exp_w_q_.pop_front();
                if (ew.beat.data != m_wdata || ew.beat.strb != m_wstrb || ew.beat.last != m_wlast) {
                    std::ostringstream os;
                    os << "m_w mismatch: exp(data=0x" << std::hex << ew.beat.data << ",strb=0x" << ew.beat.strb
                       << ",last=" << std::dec << int(ew.beat.last) << ") got(data=0x" << std::hex << m_wdata
                       << ",strb=0x" << m_wstrb << ",last=" << std::dec << int(m_wlast) << ")";
                    ctx.log.add("F02", os.str());
                }
                if (m_wlast) {
                    aw_fire_m_rises_.erase(ew.txn_seq);
                }
            }
            if (m_wlast) {
                m_w_burst_counts_q_.push_back(m_w_beat_idx_ + 1U);
                m_w_beat_idx_ = 0U;
                reconcile_w_burst_lens();
                ++slv_w_done_cnt_;
            } else {
                ++m_w_beat_idx_;
            }
        }

        // Match completed writes at slave -> schedule B responses
        while (!slv_aw_q_.empty() && slv_w_done_cnt_ > 0ULL) {
            const AwBeat aw = slv_aw_q_.front();
            slv_aw_q_.pop_front();
            --slv_w_done_cnt_;
            WrSlaveRecipe rec{};
            if (!slv_wr_recipes.empty()) {
                rec = slv_wr_recipes.front();
                slv_wr_recipes.pop_front();
            }
            slv_b_pending_[aw.id].push_back(SlvPendingB{BBeat{aw.id, rec.bresp}, eng.rises[DOM_M] + rec.resp_delay});
        }

        // Downstream AR handshake -> schedule R beats
        if (arv && arr) {
            ++total_m_ar_fires;
            last_out_fire_rises_[CH_MAR] = cur_m_edge;
            beat_first_shown_[CH_MAR] = false;
            if (exp_ar_q_.empty()) {
                ctx.log.add("F03", "unexpected m_ar beat (exp_ar_q empty)");
            } else {
                const ArBeat exp = exp_ar_q_.front().beat;
                exp_ar_q_.pop_front();
                if (exp.id != m_arid || exp.addr != m_araddr || exp.len != m_arlen ||
                    exp.size != m_arsize || exp.burst != m_arburst) {
                    std::ostringstream os;
                    os << "m_ar mismatch: exp(id=" << exp.id << ",addr=0x" << std::hex << exp.addr
                       << ",len=" << std::dec << int(exp.len) << ",size=" << int(exp.size)
                       << ",burst=" << int(exp.burst) << ") got(id=" << m_arid << ",addr=0x"
                       << std::hex << m_araddr << ",len=" << std::dec << int(m_arlen)
                       << ",size=" << int(m_arsize) << ",burst=" << int(m_arburst) << ")";
                    ctx.log.add("F03", os.str());
                }
            }
            RdSlaveRecipe rec{};
            if (!slv_rd_recipes.empty()) {
                rec = std::move(slv_rd_recipes.front());
                slv_rd_recipes.pop_front();
            } else {
                rec.data_seed = (m_araddr << 4) ^ (m_arid << 12) ^ 0x5A5AULL;
            }
            slv_r_pending_[m_arid].push_back(SlvPendingR{
                m_arid, m_arlen, 0U, rec.data_seed, std::move(rec.rresps), eng.rises[DOM_M] + rec.resp_delay
            });
        }

        // Downstream B handshake
        m_b_fired_edge_ = (bv && br);
        if (m_b_fired_edge_) {
            ++total_m_b_fires;
            BBeat bb{};
            bb.id   = async_tb::get_bits(dut->m_bid, 0, ID_W);
            bb.resp = static_cast<uint8_t>(async_tb::get_bits(dut->m_bresp, 0, 2));
            exp_b_by_id_[bb.id].push_back(ExpB{bb, eng.rises[DOM_S], eng.now_ps});
        }

        // Downstream R handshake
        m_r_fired_edge_ = (rv && rr);
        if (m_r_fired_edge_) {
            ++total_m_r_fires;
            RBeat rb{};
            rb.id   = async_tb::get_bits(dut->m_rid, 0, ID_W);
            rb.data = async_tb::get_bits(dut->m_rdata, 0, DATA_W);
            rb.resp = static_cast<uint8_t>(async_tb::get_bits(dut->m_rresp, 0, 2));
            rb.last = async_tb::get_bits(dut->m_rlast, 0, 1) != 0ULL;
            exp_r_q_.push_back(ExpR{rb, eng.rises[DOM_S], eng.now_ps});
            exp_r_by_id_[rb.id].push_back(ExpR{rb, eng.rises[DOM_S], eng.now_ps});
        }
    }

    void drive_m_post_edge() {
        if (m_b_fired_edge_) {
            slv_b_active = false;
            m_b_fired_edge_ = false;
        }
        if (m_r_fired_edge_) {
            slv_r_active = false;
            m_r_fired_edge_ = false;
        }

        if (allow_slave_drive && all_domains_released_and_active()) {
            // Schedule next B beat
            if (!slv_b_active) {
                unsigned pick = NUM_IDS;
                if (slv_b_ooo_diff_id) {
                    for (unsigned k = 0; k < NUM_IDS; ++k) {
                        const unsigned id = (slv_b_rr_cursor + k) % NUM_IDS;
                        if (!slv_b_pending_[id].empty() && slv_b_pending_[id].front().ready_m_rises <= eng.rises[DOM_M]) {
                            pick = id;
                            slv_b_rr_cursor = (id + 1U) % NUM_IDS;
                            break;
                        }
                    }
                } else {
                    for (unsigned id = 0; id < NUM_IDS; ++id) {
                        if (!slv_b_pending_[id].empty() && slv_b_pending_[id].front().ready_m_rises <= eng.rises[DOM_M]) {
                            if (pick == NUM_IDS ||
                                slv_b_pending_[id].front().ready_m_rises < slv_b_pending_[pick].front().ready_m_rises) {
                                pick = id;
                            }
                        }
                    }
                }
                if (pick < NUM_IDS) {
                    slv_b_cur = slv_b_pending_[pick].front().beat;
                    slv_b_pending_[pick].pop_front();
                    slv_b_active = true;
                }
            }

            // Schedule next R beat
            if (!slv_r_active) {
                unsigned pick = NUM_IDS;
                if (slv_r_interleave) {
                    for (unsigned k = 0; k < NUM_IDS; ++k) {
                        const unsigned id = (slv_r_rr_cursor + k) % NUM_IDS;
                        if (!slv_r_pending_[id].empty() && slv_r_pending_[id].front().ready_m_rises <= eng.rises[DOM_M]) {
                            pick = id;
                            slv_r_rr_cursor = (id + 1U) % NUM_IDS;
                            break;
                        }
                    }
                } else {
                    for (unsigned id = 0; id < NUM_IDS; ++id) {
                        if (!slv_r_pending_[id].empty() && slv_r_pending_[id].front().ready_m_rises <= eng.rises[DOM_M]) {
                            if (pick == NUM_IDS ||
                                slv_r_pending_[id].front().ready_m_rises < slv_r_pending_[pick].front().ready_m_rises) {
                                pick = id;
                            }
                        }
                    }
                }
                if (pick < NUM_IDS) {
                    auto& rt = slv_r_pending_[pick].front();
                    const uint64_t beat_data =
                        (rt.data_seed + static_cast<uint64_t>(rt.beat_idx) * 0x0102030405060708ULL + (rt.id << 4)) & DATA_MASK;
                    const uint8_t beat_resp =
                        (rt.beat_idx < rt.rresps.size()) ? static_cast<uint8_t>(rt.rresps[rt.beat_idx] & 0x3U) : RESP_OKAY;
                    const bool is_last = (rt.beat_idx == static_cast<unsigned>(rt.len));
                    slv_r_cur = RBeat{rt.id, beat_data, beat_resp, is_last};
                    slv_r_active = true;
                    if (is_last) {
                        slv_r_pending_[pick].pop_front();
                    } else {
                        ++rt.beat_idx;
                    }
                }
            }
        }

        if (slv_b_active) {
            async_tb::set_bits(dut->m_bvalid, 0, 1, 1ULL);
            async_tb::set_bits(dut->m_bid, 0, ID_W, slv_b_cur.id);
            async_tb::set_bits(dut->m_bresp, 0, 2, slv_b_cur.resp);
        } else {
            async_tb::set_bits(dut->m_bvalid, 0, 1, 0ULL);
        }

        if (slv_r_active) {
            async_tb::set_bits(dut->m_rvalid, 0, 1, 1ULL);
            async_tb::set_bits(dut->m_rid, 0, ID_W, slv_r_cur.id);
            async_tb::set_bits(dut->m_rdata, 0, DATA_W, slv_r_cur.data);
            async_tb::set_bits(dut->m_rresp, 0, 2, slv_r_cur.resp);
            async_tb::set_bits(dut->m_rlast, 0, 1, slv_r_cur.last ? 1ULL : 0ULL);
        } else {
            async_tb::set_bits(dut->m_rvalid, 0, 1, 0ULL);
        }

        async_tb::set_bits(dut->m_awready, 0, 1, pol_m_awready.next(rng) ? 1ULL : 0ULL);
        async_tb::set_bits(dut->m_wready,  0, 1, pol_m_wready.next(rng)  ? 1ULL : 0ULL);
        async_tb::set_bits(dut->m_arready, 0, 1, pol_m_arready.next(rng) ? 1ULL : 0ULL);
    }

    void sample_cfg_pre_edge() {
        const uint64_t cur_cfg_edge = eng.rises[DOM_CFG] + 1ULL;
        const bool q_out    = async_tb::get_bits(dut->stat_quiesced, 0, 1) != 0ULL;
        const bool busy_out = async_tb::get_bits(dut->stat_busy, 0, 1) != 0ULL;
        if (busy_out) ++obs_busy_high;
        const bool wr_p     = async_tb::get_bits(dut->stat_wr_done_pulse, 0, 1) != 0ULL;
        const bool rd_p     = async_tb::get_bits(dut->stat_rd_done_pulse, 0, 1) != 0ULL;
        const bool err_p    = async_tb::get_bits(dut->stat_err_resp_pulse, 0, 1) != 0ULL;
        const uint16_t wr_c  = static_cast<uint16_t>(async_tb::get_bits(dut->stat_wr_cnt, 0, 16));
        const uint16_t rd_c  = static_cast<uint16_t>(async_tb::get_bits(dut->stat_rd_cnt, 0, 16));
        const uint16_t err_c = static_cast<uint16_t>(async_tb::get_bits(dut->stat_err_cnt, 0, 16));

        if (!all_domains_released_and_active() && check_t02_spurious) {
            if (wr_p || rd_p || err_p || busy_out) {
                ctx.log.add("T02", "spurious cfg telemetry pulse or stat_busy before all domains released");
            }
        }

        // T07/T10/F11 mutual exclusion between stat_busy and stat_quiesced
        if (check_t07_telemetry) {
            if (q_out && busy_out) {
                ctx.log.add("T07", "stat_busy and stat_quiesced asserted simultaneously");
                ctx.log.add("F11", "stat_quiesced asserted while stat_busy is high");
            }
        }

        // F15/F16 exact pulse-to-counter sync and synchronous clear priority
        if (check_counters_sync && seen_post_release_rise[DOM_CFG]) {
            if (prev_cfg_stat_clr_sampled) {
                if (wr_p)  ++obs_clr_collision_wr;
                if (rd_p)  ++obs_clr_collision_rd;
                if (err_p) ++obs_clr_collision_err;
                exp_wr_cnt_  = 0U;
                exp_rd_cnt_  = 0U;
                exp_err_cnt_ = 0U;
                if (wr_c != 0U || rd_c != 0U || err_c != 0U) {
                    std::ostringstream os;
                    os << "cfg_stat_clr did not clear counters with priority: wr=" << wr_c
                       << " rd=" << rd_c << " err=" << err_c;
                    ctx.log.add("F16", os.str());
                }
            } else {
                if (wr_p  && exp_wr_cnt_  != 0xFFFFU) ++exp_wr_cnt_;
                if (rd_p  && exp_rd_cnt_  != 0xFFFFU) ++exp_rd_cnt_;
                if (err_p && exp_err_cnt_ != 0xFFFFU) ++exp_err_cnt_;
                if (wr_c != exp_wr_cnt_ || rd_c != exp_rd_cnt_ || err_c != exp_err_cnt_) {
                    std::ostringstream os;
                    os << "counter/pulse sync mismatch: exp(" << exp_wr_cnt_ << "," << exp_rd_cnt_ << "," << exp_err_cnt_
                       << ") got(" << wr_c << "," << rd_c << "," << err_c << ") pulses="
                       << int(wr_p) << "/" << int(rd_p) << "/" << int(err_p);
                    ctx.log.add("F15", os.str());
                }
            }
        }

        // F13/F14/T07/T11 event matching & bounded reporting (<= 32 cfg_clk cycles)
        if (wr_p) {
            ++obs_wr_pulses;
            if (telemetry_rate_checked && check_t07_telemetry) {
                if (ev_wr_q_.empty()) {
                    ctx.log.add("F13", "spurious stat_wr_done_pulse with no matching s_b handshake");
                } else {
                    const ExpEvent ev = ev_wr_q_.front();
                    ev_wr_q_.pop_front();
                    if (eng.now_ps < ev.time_ps) {
                        ctx.log.add("F13", "stat_wr_done_pulse appeared before s_b handshake");
                    } else if (cur_cfg_edge > ev.cfg_rises + 32ULL) {
                        ctx.log.add("T07", "stat_wr_done_pulse latency exceeded 32 cfg_clk cycles");
                    }
                }
            }
        }
        if (rd_p) {
            ++obs_rd_pulses;
            if (telemetry_rate_checked && check_t07_telemetry) {
                if (ev_rd_q_.empty()) {
                    ctx.log.add("F13", "spurious stat_rd_done_pulse with no matching s_rlast handshake");
                } else {
                    const ExpEvent ev = ev_rd_q_.front();
                    ev_rd_q_.pop_front();
                    if (eng.now_ps < ev.time_ps) {
                        ctx.log.add("F13", "stat_rd_done_pulse appeared before s_rlast handshake");
                    } else if (cur_cfg_edge > ev.cfg_rises + 32ULL) {
                        ctx.log.add("T07", "stat_rd_done_pulse latency exceeded 32 cfg_clk cycles");
                    }
                }
            }
        }
        if (err_p) {
            ++obs_err_pulses;
            if (telemetry_rate_checked && check_t07_telemetry) {
                if (ev_err_q_.empty()) {
                    ctx.log.add("F14", "spurious stat_err_resp_pulse with no non-OKAY transaction");
                } else {
                    const ExpEvent ev = ev_err_q_.front();
                    ev_err_q_.pop_front();
                    if (eng.now_ps < ev.time_ps) {
                        ctx.log.add("F14", "stat_err_resp_pulse appeared before error completion edge");
                    } else if (cur_cfg_edge > ev.cfg_rises + 32ULL) {
                        ctx.log.add("T07", "stat_err_resp_pulse latency exceeded 32 cfg_clk cycles");
                    }
                }
            }
        }

        // Check overdue un-reported telemetry events
        if (telemetry_rate_checked && check_t07_telemetry && all_domains_released_and_active()) {
            if (!ev_wr_q_.empty() && cur_cfg_edge > ev_wr_q_.front().cfg_rises + 32ULL) {
                ctx.log.add("F13", "missing/late stat_wr_done_pulse (>32 cfg_clk cycles)");
                ev_wr_q_.pop_front();
            }
            if (!ev_rd_q_.empty() && cur_cfg_edge > ev_rd_q_.front().cfg_rises + 32ULL) {
                ctx.log.add("F13", "missing/late stat_rd_done_pulse (>32 cfg_clk cycles)");
                ev_rd_q_.pop_front();
            }
            if (!ev_err_q_.empty() && cur_cfg_edge > ev_err_q_.front().cfg_rises + 32ULL) {
                ctx.log.add("F14", "missing/late stat_err_resp_pulse (>32 cfg_clk cycles)");
                ev_err_q_.pop_front();
            }

            // Busy convergence checks (T07 / T10)
            if (busy_since_valid_ && cur_cfg_edge > busy_since_cfg_rises_ + 16ULL && !busy_out) {
                ctx.log.add("T07", "stat_busy did not rise within 16 cfg_clk cycles of inflight transaction");
                busy_since_valid_ = false;
            }
            if (idle_since_valid_ && cur_cfg_edge > idle_since_cfg_rises_ + 16ULL && busy_out) {
                ctx.log.add("T07", "stat_busy did not fall within 16 cfg_clk cycles after drain");
                idle_since_valid_ = false;
            }
        }

        prev_cfg_stat_clr_sampled = (async_tb::get_bits(dut->cfg_stat_clr, 0, 1) != 0ULL);
    }

    void drive_cfg_post_edge() {
        async_tb::set_bits(dut->cfg_quiesce_req, 0, 1, cfg_quiesce_req_drv ? 1ULL : 0ULL);
        if (cfg_stat_clr_pulse_req) {
            cfg_stat_clr_drv = true;
            cfg_stat_clr_pulse_req = false;
        } else {
            cfg_stat_clr_drv = false;
        }
        async_tb::set_bits(dut->cfg_stat_clr, 0, 1, cfg_stat_clr_drv ? 1ULL : 0ULL);
    }
};

}  // namespace bridge_tb
