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

    // A case that bails out early (setup failure / unreachable DUT precondition) never reaches the
    // checks it declared itself responsible for. Record the abort so those clauses cannot be
    // silently credited with `pass` just because no violation was logged for them.
    void abort_case(const std::string& why) {
        aborted_ = true;
        if (abort_why_.empty()) abort_why_ = why;
    }

    bool any() const { return !counts_.empty(); }
    bool aborted() const { return aborted_; }
    const std::string& abort_reason() const { return abort_why_; }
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
    bool aborted_ = false;
    std::string abort_why_;
};

struct CaseCtx {
    ErrorLog log;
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
// that collected violations while this case was running. A case that aborted early fails
// every declared feature it never got to verify.
inline bool write_case_json(
    const CaseEntry& c,
    const CaseCtx& ctx,
    const std::string& target,
    const std::string& path
) {
    std::set<std::string> feats(c.features.begin(), c.features.end());
    for (const auto& kv : ctx.log.counts()) feats.insert(kv.first);

    const bool aborted = ctx.log.aborted();
    const std::string abort_detail =
        "case aborted before completing its checks (" + ctx.log.abort_reason() +
        "); declared clause never verified";

    std::string notes;
    for (size_t k = 0; k < ctx.notes.size(); ++k) {
        notes += (k ? "; " : "") + ctx.notes[k];
    }

    std::ofstream o(path);
    o << "{\n  \"case\": \"" << json_escape(c.name) << "\",\n"
      << "  \"target\": \"" << json_escape(target) << "\",\n"
      << "  \"ok\": " << ((ctx.log.any() || aborted) ? "false" : "true") << ",\n"
      << "  \"points\": [\n";
    bool first = true;
    for (const auto& f : feats) {
        const bool violated = ctx.log.has(f);
        const bool bad = violated || aborted;
        const std::string detail =
            violated ? ctx.log.summary(f) : (aborted ? abort_detail : (notes.empty() ? "ok" : notes));
        o << (first ? "" : ",\n")
          << "    {\"id\": \"" << json_escape(target) << "." << json_escape(c.name) << "." << json_escape(f)
          << "\", \"feature\": \"" << json_escape(f)
          << "\", \"result\": \"" << (bad ? "fail" : "pass")
          << "\", \"detail\": \"" << json_escape(detail)
          << "\"}";
        first = false;
    }
    o << "\n  ]\n}\n";
    return static_cast<bool>(o);
}

}  // namespace async_tb
