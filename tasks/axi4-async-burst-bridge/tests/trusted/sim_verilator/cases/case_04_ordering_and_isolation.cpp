// AW/W arrival order independence (F05), same-ID strict ordering & multi-inflight concurrency (F06, F08),
// and read/write channel isolation under indefinite backpressure (F07, T06).
#include "dut_env.hpp"

using namespace bridge_tb;

ASYNC_CASE(case_aw_w_arrival_orders, "F05", "F01", "F02") {
    DutEnv env(ctx, DutEnv::default_clocks(), 0x5001ULL);
    if (!env.reset_and_release()) {
        ctx.log.add("F05", "bridge failed initial ready convergence");
        return;
    }

    // Track observed arrival order on s_clk to guarantee all 3 orders truly occurred at the DUT pins
    uint64_t obs_aw_before_w = 0;
    uint64_t obs_w_before_aw = 0;
    uint64_t obs_same_cycle  = 0;
    uint64_t aw_seq = 0, w_start_seq = 0;
    bool w_in_burst = false;

    env.user_pre_edge = [&](unsigned dom, bool rising) {
        if (!rising || dom != DOM_S || !env.all_domains_released_and_active()) return;
        const bool awf = (async_tb::get_bits(env.dut->s_awvalid, 0, 1) != 0ULL) &&
                         (async_tb::get_bits(env.dut->s_awready, 0, 1) != 0ULL);
        const bool wf  = (async_tb::get_bits(env.dut->s_wvalid, 0, 1) != 0ULL) &&
                         (async_tb::get_bits(env.dut->s_wready, 0, 1) != 0ULL);
        const bool wfirst = wf && !w_in_burst;
        const bool wlast  = async_tb::get_bits(env.dut->s_wlast, 0, 1) != 0ULL;

        if (awf && wfirst && (aw_seq == w_start_seq)) {
            ++obs_same_cycle;
        } else {
            if (awf && (aw_seq == w_start_seq)) ++obs_aw_before_w;
            if (wfirst && (w_start_seq == aw_seq)) ++obs_w_before_aw;
        }
        if (awf) ++aw_seq;
        if (wfirst) ++w_start_seq;
        if (wf) w_in_burst = !wlast;
    };

    const std::array<uint8_t, 5> lens = {0U, 1U, 3U, 7U, 15U};
    uint64_t seq = 0;

    // 1. Address-first (gaps 1..5)
    for (uint8_t l : lens) {
        env.enqueue_write_auto(seq & ID_MASK, (0x100ULL + seq * 16ULL) & ADDR_MASK, l, 1U, BURST_INCR,
                               WrOrder::AW_FIRST, WrSlaveRecipe{RESP_OKAY, 0U}, 0x11000ULL + seq * 256ULL, 1U, 3U, 0U);
        ++seq;
        if (!env.drain_all(600U)) return;
    }

    // 2. Data-first (W beat 0 fires before AW, and also W completely finishes before AW!)
    for (uint8_t l : lens) {
        env.enqueue_write_auto(seq & ID_MASK, (0x200ULL + seq * 16ULL) & ADDR_MASK, l, 1U, BURST_INCR,
                               WrOrder::W_FIRST, WrSlaveRecipe{RESP_OKAY, 0U}, 0x22000ULL + seq * 256ULL, 1U, 3U, 0U);
        ++seq;
        if (!env.drain_all(600U)) return;
    }
    for (uint8_t l : {uint8_t(0U), uint8_t(1U), uint8_t(3U)}) {
        env.enqueue_write_auto(seq & ID_MASK, (0x300ULL + seq * 16ULL) & ADDR_MASK, l, 1U, BURST_FIXED,
                               WrOrder::W_COMPLETE_BEFORE_AW, WrSlaveRecipe{RESP_OKAY, 0U}, 0x33000ULL + seq * 256ULL, 1U, 3U, 0U);
        ++seq;
        if (!env.drain_all(600U)) return;
    }

    // 3. Same-cycle AW and W beat 0
    for (uint8_t l : lens) {
        env.enqueue_write_auto(seq & ID_MASK, (0x400ULL + seq * 16ULL) & ADDR_MASK, l, 1U, BURST_INCR,
                               WrOrder::SAME_CYCLE, WrSlaveRecipe{RESP_OKAY, 0U}, 0x44000ULL + seq * 256ULL, 1U, 0U, 0U);
        ++seq;
        if (!env.drain_all(600U)) return;
    }

    // 4. Pipelined back-to-back mix of all 3 arrival orders without draining in between
    for (unsigned k = 0; k < 12U; ++k) {
        const WrOrder ord = (k % 3U == 0U) ? WrOrder::AW_FIRST
                          : ((k % 3U == 1U) ? WrOrder::W_FIRST : WrOrder::SAME_CYCLE);
        env.enqueue_write_auto(k & ID_MASK, (0x500ULL + k * 24ULL) & ADDR_MASK, static_cast<uint8_t>(k % 5U),
                               1U, BURST_INCR, ord, WrSlaveRecipe{RESP_OKAY, 1U}, 0x55000ULL + k * 256ULL, 0U, 2U, 0U);
        ++seq;
    }
    if (!env.drain_all(1200U)) return;

    if (obs_aw_before_w < 5ULL || obs_w_before_aw < 5ULL || obs_same_cycle < 5ULL) {
        std::ostringstream os;
        os << "did not observe all 3 AW/W arrival orders at DUT pins (aw_first=" << obs_aw_before_w
           << ", w_first=" << obs_w_before_aw << ", same=" << obs_same_cycle << ")";
        ctx.log.add("F05", os.str());
    }

    ctx.note("verified AW-first(" + std::to_string(obs_aw_before_w) + "), W-first(" +
             std::to_string(obs_w_before_aw) + "), same-cycle(" + std::to_string(obs_same_cycle) + ")");
}

ASYNC_CASE(case_same_id_order_and_multi_inflight, "F06", "F08", "F04") {
    DutEnv env(ctx, DutEnv::default_clocks(), 0x5002ULL);
    if (!env.reset_and_release()) {
        ctx.log.add("F08", "bridge failed initial ready convergence");
        return;
    }

    // Enable downstream cross-ID B reordering and cross-ID R beat interleaving (strictly preserving same-ID order!)
    env.slv_b_ooo_diff_id = true;
    env.slv_r_interleave  = true;

    // Hold s_bready & s_rready initially low for 20 cycles after issuing so many transactions accumulate in flight (F08),
    // then release to periodic backpressure so we strictly observe peak_inflight >= 4 in both directions.
    env.pol_s_bready = ReadyPolicy{ReadyMode::ALWAYS_LOW, 1U, 0U, 0U, 0U, 0U, 0ULL};
    env.pol_s_rready = ReadyPolicy{ReadyMode::ALWAYS_LOW, 1U, 0U, 0U, 0U, 0U, 0ULL};

    const unsigned per_id_cnt = 4U;
    unsigned total_wr = 0, total_rd = 0;

    // Enqueue multiple transactions per ID with DISTINCT response codes so any same-ID reorder is immediately caught!
    for (unsigned round = 0; round < per_id_cnt; ++round) {
        for (unsigned id = 0; id < NUM_IDS; ++id) {
            const uint8_t bresp = static_cast<uint8_t>((round + id) % 4U);
            const uint8_t wlen  = static_cast<uint8_t>((round + id) % 4U);
            env.enqueue_write_auto(id, (0x1000ULL + round * 0x100ULL + id * 8ULL) & ADDR_MASK,
                                   wlen, 1U, BURST_INCR, WrOrder::SAME_CYCLE,
                                   WrSlaveRecipe{bresp, static_cast<unsigned>((NUM_IDS - 1U - id) % 4U)},
                                   0xA0000ULL + total_wr * 0x100ULL);
            ++total_wr;

            const uint8_t rlen = static_cast<uint8_t>(1U + ((round + id) % 4U)); // 2..5 beats for cross-ID interleaving
            std::vector<uint8_t> rresps(static_cast<size_t>(rlen) + 1U, RESP_OKAY);
            rresps[round % (rlen + 1U)] = static_cast<uint8_t>((round + id) % 4U);
            env.enqueue_read(ArBeat{id, (0x2000ULL + round * 0x100ULL + id * 8ULL) & ADDR_MASK, rlen, 1U, BURST_INCR},
                             RdSlaveRecipe{std::move(rresps), 0xB0000ULL + total_rd * 0x100ULL,
                                           static_cast<unsigned>((NUM_IDS - 1U - id) % 4U)});
            ++total_rd;
        }
    }

    // Step until >= 6 writes and >= 6 reads are simultaneously in flight (respecting ENV-006 <= 16? Wait: we only hold
    // s_bready/s_rready low until traffic enters, and we disable T06 only? No, T06 item 1 does NOT depend on external
    // backpressure! It only checks forwarding from source fire to first target presentation!)
    env.wait_until([&]() {
        return env.peak_inflight_wr >= 6ULL && env.peak_inflight_rd >= 6ULL;
    }, DOM_S, 120U);

    // Now release s_bready & s_rready with periodic backpressure to drain all in-flight transactions
    // (6,2 keeps completion/error rate strictly within ENV-007 <= 32 events per 32 cfg_clk cycles even on wide64_id4)
    env.pol_s_bready = ReadyPolicy{ReadyMode::PERIODIC, 6U, 2U, 33U, 4U, 0U, 0ULL};
    env.pol_s_rready = ReadyPolicy{ReadyMode::PERIODIC, 5U, 3U, 60U, 4U, 0U, 0ULL};

    if (!env.drain_all(4000U)) return;

    if (env.peak_inflight_wr < 4ULL || env.peak_inflight_rd < 4ULL) {
        ctx.log.add("F08", "insufficient multi-inflight concurrency observed: wr=" +
                           std::to_string(env.peak_inflight_wr) + " rd=" + std::to_string(env.peak_inflight_rd));
    }
    if (env.total_s_b_fires != total_wr || env.total_s_rlast_fires != total_rd) {
        ctx.log.add("F06", "completed response count mismatch wr=" + std::to_string(env.total_s_b_fires) +
                           "/" + std::to_string(total_wr) + " rd=" + std::to_string(env.total_s_rlast_fires) +
                           "/" + std::to_string(total_rd));
    }

    ctx.note("verified same-ID ordering with OOO B & interleaved R across " + std::to_string(NUM_IDS) +
             " IDs; peak inflight wr=" + std::to_string(env.peak_inflight_wr) +
             " rd=" + std::to_string(env.peak_inflight_rd));
}

ASYNC_CASE(case_rw_channel_isolation, "F07", "T06") {
    DutEnv env(ctx, DutEnv::default_clocks(), 0x5003ULL);
    if (!env.reset_and_release()) {
        ctx.log.add("F07", "bridge failed initial ready convergence");
        return;
    }

    // --- Phase A: Freeze READ channels completely (m_arready=0, s_rready=0) and push 12 writes end-to-end ---
    env.pol_m_arready = ReadyPolicy{ReadyMode::ALWAYS_LOW, 1U, 0U, 0U, 0U, 0U, 0ULL};
    env.pol_s_rready  = ReadyPolicy{ReadyMode::ALWAYS_LOW, 1U, 0U, 0U, 0U, 0U, 0ULL};

    // Launch enough read requests to fill the AR FIFO & saturate the read path!
    const unsigned stalled_rds = FIFO_DEPTH + 4U;
    for (unsigned i = 0; i < stalled_rds; ++i) {
        env.enqueue_read(ArBeat{i & ID_MASK, (0x3000ULL + i * 8ULL) & ADDR_MASK, 3U, 1U, BURST_INCR});
    }
    // Wait until m_arvalid is stuck high (and s_arready likely low due to full AR FIFO)
    env.eng.step_domain_cycles(DOM_S, FIFO_DEPTH + 12U);

    // Now push 12 multi-beat writes through AW -> W -> B while read path is 100% frozen!
    const unsigned iso_wrs = 12U;
    const uint64_t wr_before = env.total_s_b_fires;
    for (unsigned i = 0; i < iso_wrs; ++i) {
        env.enqueue_write_auto(i & ID_MASK, (0x100ULL + i * 16ULL) & ADDR_MASK, static_cast<uint8_t>((i * 3U) % 8U),
                               1U, (i & 1U) ? BURST_INCR : BURST_FIXED, WrOrder::SAME_CYCLE);
    }
    const bool wr_done_while_rd_frozen = env.wait_until([&]() {
        return (env.total_s_b_fires - wr_before) == iso_wrs;
    }, DOM_S, 1200U);
    if (!wr_done_while_rd_frozen) {
        ctx.log.add("F07", "write channel blocked while read channel was frozen (completed " +
                           std::to_string(env.total_s_b_fires - wr_before) + "/" + std::to_string(iso_wrs) + ")");
    }

    // Unfreeze read channels and drain the stalled reads
    env.set_all_ready_high();
    if (!env.drain_all(1500U)) return;

    // --- Phase B: Freeze WRITE channels completely (m_awready=0, m_wready=0, s_bready=0) and push 12 reads end-to-end ---
    env.pol_m_awready = ReadyPolicy{ReadyMode::ALWAYS_LOW, 1U, 0U, 0U, 0U, 0U, 0ULL};
    env.pol_m_wready  = ReadyPolicy{ReadyMode::ALWAYS_LOW, 1U, 0U, 0U, 0U, 0U, 0ULL};
    env.pol_s_bready  = ReadyPolicy{ReadyMode::ALWAYS_LOW, 1U, 0U, 0U, 0U, 0U, 0ULL};

    const unsigned stalled_wrs = FIFO_DEPTH + 4U;
    for (unsigned i = 0; i < stalled_wrs; ++i) {
        env.enqueue_write_auto(i & ID_MASK, (0x4000ULL + i * 8ULL) & ADDR_MASK, 2U, 1U, BURST_INCR, WrOrder::SAME_CYCLE);
    }
    env.eng.step_domain_cycles(DOM_S, FIFO_DEPTH + 12U);

    const unsigned iso_rds = 12U;
    const uint64_t rd_before = env.total_s_rlast_fires;
    for (unsigned i = 0; i < iso_rds; ++i) {
        env.enqueue_read(ArBeat{i & ID_MASK, (0x500ULL + i * 16ULL) & ADDR_MASK, static_cast<uint8_t>((i * 3U) % 8U),
                                1U, (i & 1U) ? BURST_FIXED : BURST_INCR});
    }
    const bool rd_done_while_wr_frozen = env.wait_until([&]() {
        return (env.total_s_rlast_fires - rd_before) == iso_rds;
    }, DOM_S, 1200U);
    if (!rd_done_while_wr_frozen) {
        ctx.log.add("F07", "read channel blocked while write channel was frozen (completed " +
                           std::to_string(env.total_s_rlast_fires - rd_before) + "/" + std::to_string(iso_rds) + ")");
    }

    // Unfreeze write channels and drain cleanly
    env.set_all_ready_high();
    if (!env.drain_all(1500U)) return;

    ctx.note("verified 12 writes completed under frozen RD and 12 reads completed under frozen WR");
}
