// Full AXI4 AW, W, AR, R field-by-field passthrough sweep across all lengths 1..16, IDs, bursts, sizes, and boundary bit patterns (F01, F02, F03, F04, T06).
#include "dut_env.hpp"

using namespace bridge_tb;

ASYNC_CASE(case_axi_aw_w_ar_r_full, "F01", "F02", "F03", "F04", "T06") {
    DutEnv env(ctx, DutEnv::default_clocks(), 0x4001ULL);
    if (!env.reset_and_release()) {
        ctx.log.add("T06", "bridge failed initial ready convergence");
        return;
    }

    // Mild backpressure to ensure FIFO fill/drain transitions are exercised too
    env.pol_m_awready = ReadyPolicy{ReadyMode::PERIODIC, 5U, 4U, 80U, 4U, 0U, 0ULL};
    env.pol_m_wready  = ReadyPolicy{ReadyMode::PERIODIC, 7U, 5U, 80U, 4U, 0U, 0ULL};
    env.pol_m_arready = ReadyPolicy{ReadyMode::PERIODIC, 5U, 4U, 80U, 4U, 0U, 0ULL};
    env.pol_s_bready  = ReadyPolicy{ReadyMode::PERIODIC, 6U, 5U, 80U, 4U, 0U, 0ULL};
    env.pol_s_rready  = ReadyPolicy{ReadyMode::PERIODIC, 7U, 5U, 80U, 4U, 0U, 0ULL};

    const std::array<uint64_t, 6> boundary_addrs = {{
        0ULL,
        ADDR_MASK,
        (0xAAAAAAAAAAAAAAAAULL & ADDR_MASK),
        (0x5555555555555555ULL & ADDR_MASK),
        (1ULL << (ADDR_W - 1U)),
        (ADDR_MASK ^ (1ULL << (ADDR_W - 1U))),
    }};
    const std::array<uint64_t, 6> boundary_data = {{
        0ULL,
        DATA_MASK,
        (0xAAAAAAAAAAAAAAAAULL & DATA_MASK),
        (0x5555555555555555ULL & DATA_MASK),
        (1ULL << (DATA_W - 1U)),
        (0x0123456789ABCDEFULL & DATA_MASK),
    }};

    uint64_t exp_wr_txns = 0;
    uint64_t exp_w_beats = 0;
    uint64_t exp_rd_txns = 0;
    uint64_t exp_r_beats = 0;

    // 1. Sweep ALL burst lengths 0..15 (1..16 beats), BOTH burst types (FIXED, INCR), ALL IDs, ALL sizes 0..7
    const unsigned n_sweep = std::max(16U, NUM_IDS * 2U);
    for (unsigned i = 0; i < n_sweep; ++i) {
        const uint8_t  len   = static_cast<uint8_t>(i % 16U);
        const uint64_t id    = i & ID_MASK;
        const uint8_t  size  = static_cast<uint8_t>(i % 8U);
        const uint8_t  burst = (i & 1U) ? BURST_INCR : BURST_FIXED;
        const uint64_t waddr = (i < boundary_addrs.size()) ? boundary_addrs[i] : ((0x13579BDFULL * (i + 1U)) & ADDR_MASK);
        const uint64_t raddr = (i < boundary_addrs.size()) ? boundary_addrs[boundary_addrs.size() - 1U - i]
                                                           : ((0x2468ACE1ULL * (i + 1U)) & ADDR_MASK);

        std::vector<WBeat> wbeats;
        wbeats.reserve(static_cast<size_t>(len) + 1U);
        for (unsigned b = 0; b <= len; ++b) {
            const uint64_t d = (b < boundary_data.size())
                ? (boundary_data[b] ^ (static_cast<uint64_t>(i) * 0x0101010101010101ULL)) & DATA_MASK
                : ((0xFEDCBA9876543210ULL ^ (static_cast<uint64_t>(i) << 8) ^ (static_cast<uint64_t>(b) * 0x1111ULL)) & DATA_MASK);
            // Sweep zero, single-byte, alternating, and all-1s strobes
            uint64_t st = STRB_MASK;
            if (b % 4U == 0U)      st = 0ULL;
            else if (b % 4U == 1U) st = (1ULL << (b % STRB_W)) & STRB_MASK;
            else if (b % 4U == 2U) st = (0x55ULL & STRB_MASK);
            else                   st = STRB_MASK;
            wbeats.push_back(WBeat{d, st, b == len});
        }

        env.enqueue_write(AwBeat{id, waddr, len, size, burst}, wbeats, WrOrder::AW_FIRST,
                          WrSlaveRecipe{static_cast<uint8_t>(i % 4U), 0U});
        ++exp_wr_txns;
        exp_w_beats += (static_cast<uint64_t>(len) + 1ULL);

        std::vector<uint8_t> rresps(static_cast<size_t>(len) + 1U, RESP_OKAY);
        if (i % 4U == 1U) rresps[0] = RESP_EXOKAY;
        if (i % 4U == 2U) rresps[len] = RESP_SLVERR;
        if (i % 4U == 3U) rresps[len / 2U] = RESP_DECERR;
        env.enqueue_read(ArBeat{id, raddr, len, size, burst},
                         RdSlaveRecipe{std::move(rresps), boundary_data[i % boundary_data.size()] ^ (static_cast<uint64_t>(i) << 4), 0U});
        ++exp_rd_txns;
        exp_r_beats += (static_cast<uint64_t>(len) + 1ULL);
    }

    // 2. Walking-1 address & data bit checks to catch any bit-truncation / bit-swap across ADDR_W and DATA_W
    // pre_gap=2 keeps 1-beat completion rate strictly within ENV-007 (<= 32 events / 32 cfg_clk cycles) even on wide64_id4.
    for (unsigned bit = 0; bit < std::max(ADDR_W, DATA_W); ++bit) {
        const uint64_t a = (1ULL << (bit % ADDR_W)) & ADDR_MASK;
        const uint64_t d = (1ULL << (bit % DATA_W)) & DATA_MASK;
        const uint64_t st = (1ULL << (bit % STRB_W)) & STRB_MASK;
        const uint64_t id = bit & ID_MASK;
        env.enqueue_write(AwBeat{id, a, 0U, 0U, BURST_FIXED}, {WBeat{d, st, true}}, WrOrder::SAME_CYCLE,
                          WrSlaveRecipe{}, 2U);
        ++exp_wr_txns;
        ++exp_w_beats;

        env.enqueue_read(ArBeat{id, a, 0U, 0U, BURST_INCR}, RdSlaveRecipe{{RESP_OKAY}, d, 0U}, 2U);
        ++exp_rd_txns;
        ++exp_r_beats;
    }

    if (!env.drain_all(6000U)) return;

    if (env.total_m_aw_fires != exp_wr_txns) ctx.log.add("F01", "AW count mismatch");
    if (env.total_m_w_fires  != exp_w_beats) ctx.log.add("F02", "W beat count mismatch");
    if (env.total_m_ar_fires != exp_rd_txns) ctx.log.add("F03", "AR count mismatch");
    if (env.total_s_r_fires  != exp_r_beats) ctx.log.add("F04", "R beat count mismatch");

    std::ostringstream note;
    note << "ADDR_W=" << ADDR_W << " DATA_W=" << DATA_W << " ID_W=" << ID_W << " FIFO_DEPTH=" << FIFO_DEPTH
         << " verified wr=" << exp_wr_txns << "(" << exp_w_beats << " beats) rd=" << exp_rd_txns
         << "(" << exp_r_beats << " beats)";
    ctx.note(note.str());
}
