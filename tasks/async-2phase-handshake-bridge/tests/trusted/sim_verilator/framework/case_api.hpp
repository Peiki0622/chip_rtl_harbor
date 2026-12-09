// Generic Verilator C++17 case registry, per-clause error log, and JSON result writer.
// Output JSON schema is 100% compatible with Harbor 1.4 verifier stage `sim_verilator`.
#pragma once

#include <cstdio>
#include <fstream>
#include <functional>
#include <map>
#include <set>
#include <string>
#include <utility>
#include <vector>

namespace async_tb {

class ErrorLog {
public:
    void add(const std::string& feature, const std::string& msg) {
        auto& v = msgs_[feature];
        ++counts_[feature];
        if (v.size() < 6) v.push_back(msg);
    }

    bool any() const { return !counts_.empty(); }
    bool has(const std::string& f) const { return counts_.count(f) != 0; }
    const std::map<std::string, size_t>& counts() const { return counts_; }

    std::string summary(const std::string& f) const {
        auto it = msgs_.find(f);
        if (it == msgs_.end()) return "";
        std::string s = std::to_string(counts_.at(f)) + " violation(s): ";
        for (size_t k = 0; k < it->second.size(); ++k) {
            s += (k ? " | " : "") + it->second[k];
        }
        return s;
    }

private:
    std::map<std::string, std::vector<std::string>> msgs_;
    std::map<std::string, size_t> counts_;
};

// Non-vacuity witness log: records that the antecedent of a clause's assertion was actually
// exercised by the DUT during this case (e.g. a beat was held under backpressure, dst_req
// toggled, an audit counter updated). Without such a witness the assertion can never fail.
class WitnessLog {
public:
    void mark(const std::string& feature) { ++counts_[feature]; }
    bool has(const std::string& f) const { return counts_.count(f) != 0; }
    const std::map<std::string, size_t>& counts() const { return counts_; }

private:
    std::map<std::string, size_t> counts_;
};

// Clauses whose assertions are conditional on DUT activity (reset quietness, hold-until-ack,
// local-edge-only updates). A point of such a clause is credited only when the case observed
// the property being exercised; an unexercised property is vacuous and is reported as a fail.
inline bool requires_witness(const std::string& f) {
    static const std::set<std::string> kSet{"T01", "T03", "T04", "T05", "T06", "T07"};
    return kSet.count(f) != 0;
}

struct CaseCtx {
    ErrorLog log;
    WitnessLog wit;
    std::vector<std::string> notes;  // pass-side details per declared feature

    void note(const std::string& s) {
        if (notes.size() < 12) notes.push_back(s);
    }
};

using CaseFn = std::function<void(CaseCtx&)>;

struct CaseEntry {
    std::string name;
    std::vector<std::string> features;  // clauses this case is primarily responsible for
    CaseFn fn;
};

inline std::vector<CaseEntry>& registry() {
    static std::vector<CaseEntry> r;
    return r;
}

struct Registrar {
    Registrar(const char* name, std::vector<std::string> feats, CaseFn fn) {
        registry().push_back({name, std::move(feats), std::move(fn)});
    }
};

#define ASYNC_CASE(fn_name, ...) \
    static void fn_name(::async_tb::CaseCtx& ctx); \
    static ::async_tb::Registrar fn_name##_reg(#fn_name, {__VA_ARGS__}, fn_name); \
    static void fn_name(::async_tb::CaseCtx& ctx)

inline std::string json_escape(const std::string& s) {
    std::string o;
    o.reserve(s.size() + 8);
    for (char c : s) {
        switch (c) {
            case '"': o += "\\\""; break;
            case '\\': o += "\\\\"; break;
            case '\n': o += "\\n"; break;
            case '\r': o += "\\r"; break;
            case '\t': o += "\\t"; break;
            default: {
                const unsigned char uc = static_cast<unsigned char>(c);
                if (uc < 0x20U) {
                    char b[8];
                    std::snprintf(b, sizeof b, "\\u%04x", static_cast<unsigned>(uc));
                    o += b;
                } else {
                    o += c;
                }
                break;
            }
        }
    }
    return o;
}

// Emit one point per declared feature plus one failing point for every other clause
// that collected violations while this case was running.
inline bool write_case_json(
    const CaseEntry& c,
    const CaseCtx& ctx,
    const std::string& target,
    const std::string& path
) {
    std::set<std::string> feats(c.features.begin(), c.features.end());
    for (const auto& kv : ctx.log.counts()) feats.insert(kv.first);

    std::string notes;
    for (size_t k = 0; k < ctx.notes.size(); ++k) {
        notes += (k ? "; " : "") + ctx.notes[k];
    }

    bool any_fail = false;
    for (const auto& f : feats) {
        if (ctx.log.has(f) || (requires_witness(f) && !ctx.wit.has(f))) {
            any_fail = true;
            break;
        }
    }

    std::ofstream o(path);
    o << "{\n  \"case\": \"" << json_escape(c.name) << "\",\n"
      << "  \"target\": \"" << json_escape(target) << "\",\n"
      << "  \"ok\": " << (any_fail ? "false" : "true") << ",\n"
      << "  \"points\": [\n";
    bool first = true;
    for (const auto& f : feats) {
        const bool bad = ctx.log.has(f);
        const bool vacuous = !bad && requires_witness(f) && !ctx.wit.has(f);
        const std::string detail = bad
            ? ctx.log.summary(f)
            : (vacuous ? "property not exercised (vacuous): no qualifying DUT activity observed for this clause"
                       : (notes.empty() ? "ok" : notes));
        o << (first ? "" : ",\n")
          << "    {\"id\": \"" << json_escape(target) << "." << json_escape(c.name) << "." << json_escape(f)
          << "\", \"feature\": \"" << json_escape(f)
          << "\", \"result\": \"" << ((bad || vacuous) ? "fail" : "pass")
          << "\", \"detail\": \"" << json_escape(detail)
          << "\"}";
        first = false;
    }
    o << "\n  ]\n}\n";
    return static_cast<bool>(o);
}

}  // namespace async_tb
