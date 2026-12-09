// Generic picosecond-accurate multi-clock event-driven engine and type-safe Verilator port bit helpers.
// Compiles cleanly under C++17 with `-Wall -Wextra -Werror`.
#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <limits>
#include <stdexcept>
#include <type_traits>
#include <utility>

namespace async_tb {

struct ClockSpec {
    uint64_t period_ps = 4000;
    uint64_t phase_ps = 0;
    uint64_t jitter_ps = 0;
};

inline void validate_clock_spec(const ClockSpec& c) {
    if (c.period_ps < 2ULL ||
        c.jitter_ps > c.period_ps - 2ULL ||
        c.jitter_ps > std::numeric_limits<uint64_t>::max() - c.period_ps) {
        throw std::invalid_argument("ClockSpec period_ps including jitter_ps must allow two distinct edges");
    }
}

// Type-safe bit-field read for both scalar Verilator ports (CData/SData/IData/QData)
// and wide Verilator ports (VlWide<K> / arrays of little-endian 32-bit limbs).
template <class T>
inline uint64_t get_bits(const T& port, unsigned bit_off, unsigned width) {
    if (width == 0U) return 0ULL;
    if (width > 64U) throw std::invalid_argument("get_bits: width exceeds 64 bits");

    if constexpr (std::is_integral_v<T>) {
        if (bit_off >= 64U) return 0ULL;
        const uint64_t mask = (width == 64U) ? ~uint64_t(0) : ((uint64_t(1) << width) - 1ULL);
        return (static_cast<uint64_t>(port) >> bit_off) & mask;
    } else {
        uint64_t out = 0ULL;
        unsigned done = 0U;
        while (done < width) {
            const unsigned pos = bit_off + done;
            const unsigned limb_idx = pos / 32U;
            const unsigned shift = pos % 32U;
            const unsigned chunk = std::min(width - done, 32U - shift);
            const uint64_t chunk_mask = (chunk == 32U) ? uint64_t(UINT32_MAX) : ((uint64_t(1) << chunk) - 1ULL);
            const uint64_t bits = (static_cast<uint64_t>(port[limb_idx]) >> shift) & chunk_mask;
            out |= (bits << done);
            done += chunk;
        }
        return out;
    }
}

// Type-safe bit-field write for both scalar and wide (VlWide<K>) Verilator ports.
template <class T>
inline void set_bits(T& port, unsigned bit_off, unsigned width, uint64_t val) {
    if (width == 0U) return;
    if (width > 64U) throw std::invalid_argument("set_bits: width exceeds 64 bits");

    if constexpr (std::is_integral_v<T>) {
        if (bit_off >= 64U) return;
        const uint64_t mask = (width == 64U) ? ~uint64_t(0) : ((uint64_t(1) << width) - 1ULL);
        const uint64_t shifted_mask = mask << bit_off;
        const uint64_t cur = static_cast<uint64_t>(port);
        port = static_cast<T>((cur & ~shifted_mask) | ((val & mask) << bit_off));
    } else {
        unsigned done = 0U;
        while (done < width) {
            const unsigned pos = bit_off + done;
            const unsigned limb_idx = pos / 32U;
            const unsigned shift = pos % 32U;
            const unsigned chunk = std::min(width - done, 32U - shift);
            const uint32_t chunk_mask = (chunk == 32U) ? UINT32_MAX : ((uint32_t(1) << chunk) - 1U);
            const uint32_t bits = static_cast<uint32_t>((val >> done) & chunk_mask);
            const uint32_t cur = static_cast<uint32_t>(port[limb_idx]);
            const uint32_t next_limb = (cur & ~(chunk_mask << shift)) | (bits << shift);
            port[limb_idx] = next_limb;
            done += chunk;
        }
    }
}

template <std::size_t N>
class MultiClockEngine {
    static_assert(N > 0, "MultiClockEngine requires at least 1 clock domain");

public:
    // Hook receives (domain_index, rising_edge).
    // All pre_edge drives at a given timestamp execute before any simultaneous clock toggle.
    // All post_edge observations execute after the DUT settles at that timestamp.
    using Hook = std::function<void(unsigned, bool)>;
    using ClockDriveFn = std::function<void(unsigned, bool)>;
    using EvalFn = std::function<void()>;
    using TimeFn = std::function<void(uint64_t)>;

    std::array<ClockSpec, N> clocks{};
    uint64_t now_ps = 0ULL;
    std::array<uint64_t, N> rises{};
    std::array<bool, N> high{};
    Hook pre_edge;
    Hook post_edge;
    ClockDriveFn drive_clock;
    EvalFn eval_dut;
    TimeFn set_time_fn;

    explicit MultiClockEngine(
        const std::array<ClockSpec, N>& config = {},
        ClockDriveFn drive_clk = {},
        EvalFn eval = {},
        TimeFn set_time = {}
    )
        : clocks(config),
          drive_clock(std::move(drive_clk)),
          eval_dut(std::move(eval)),
          set_time_fn(std::move(set_time)) {
        reset_schedule(config);
    }

    void reset_schedule(const std::array<ClockSpec, N>& config) {
        clocks = config;
        now_ps = 0ULL;
        rises.fill(0ULL);
        high.fill(false);
        period_.fill(0ULL);
        for (std::size_t d = 0; d < N; ++d) {
            validate_clock_spec(clocks[d]);
            next_[d] = clocks[d].phase_ps;
        }
        if (set_time_fn) set_time_fn(now_ps);
    }

    void set_clock(unsigned dom, const ClockSpec& spec) {
        if (dom >= N) throw std::out_of_range("MultiClockEngine::set_clock: domain out of range");
        validate_clock_spec(spec);
        clocks[dom] = spec;
    }

    uint64_t next_edge_ps() const {
        return *std::min_element(next_.begin(), next_.end());
    }

    void step_next_edge() {
        const uint64_t target_ps = next_edge_ps();
        set_time(target_ps);

        std::array<bool, N> due{};
        for (std::size_t d = 0; d < N; ++d) {
            due[d] = (next_[d] == now_ps);
            if (due[d] && pre_edge) {
                pre_edge(static_cast<unsigned>(d), !high[d]);
            }
        }
        if (eval_dut) eval_dut();

        for (std::size_t d = 0; d < N; ++d) {
            if (!due[d]) continue;
            high[d] = !high[d];
            if (high[d]) {
                const ClockSpec& c = clocks[d];
                validate_clock_spec(c);
                // Alternating +/- jitter on consecutive rising edges gives bounded jitter with zero drift.
                period_[d] = (((rises[d] + d) % 2ULL) != 0ULL) ? (c.period_ps + c.jitter_ps) : (c.period_ps - c.jitter_ps);
                ++rises[d];
            }
            const uint64_t half_hi = period_[d] / 2ULL;
            next_[d] += high[d] ? half_hi : (period_[d] - half_hi);
            if (drive_clock) drive_clock(static_cast<unsigned>(d), high[d]);
        }
        if (eval_dut) eval_dut();

        for (std::size_t d = 0; d < N; ++d) {
            if (due[d] && post_edge) {
                post_edge(static_cast<unsigned>(d), high[d]);
            }
        }
    }

    void step_domain_cycles(unsigned dom, uint64_t n) {
        if (dom >= N) throw std::out_of_range("MultiClockEngine::step_domain_cycles: domain out of range");
        const uint64_t start = rises[dom];
        while (rises[dom] - start < n) {
            step_next_edge();
        }
    }

    void advance_ps(uint64_t dt) {
        const uint64_t stop = now_ps + dt;
        while (next_edge_ps() <= stop) {
            step_next_edge();
        }
        set_time(stop);
    }

private:
    std::array<uint64_t, N> next_{};
    std::array<uint64_t, N> period_{};

    void set_time(uint64_t t) {
        now_ps = t;
        if (set_time_fn) set_time_fn(t);
    }
};

}  // namespace async_tb
