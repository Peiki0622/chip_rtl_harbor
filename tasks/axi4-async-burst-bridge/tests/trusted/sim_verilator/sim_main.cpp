// Generic entry point shared by every Verilated parameter target.
// Target parameters are passed at build time via -DP_* macros matching -G overrides.
#include "case_api.hpp"

#include <verilated.h>

#include <cstdio>
#include <cstring>
#include <string>

#ifndef TARGET_NAME
#ifdef PCS_TARGET
#define TARGET_NAME PCS_TARGET
#else
#define TARGET_NAME "default"
#endif
#endif

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    std::string name, out;
    for (int k = 1; k < argc; ++k) {
        if (!std::strcmp(argv[k], "--case") && k + 1 < argc) {
            name = argv[++k];
        } else if (!std::strcmp(argv[k], "--out") && k + 1 < argc) {
            out = argv[++k];
        } else if (!std::strcmp(argv[k], "--list")) {
            for (const auto& c : async_tb::registry()) {
                std::printf("%s\n", c.name.c_str());
            }
            return 0;
        }
    }
    for (const auto& c : async_tb::registry()) {
        if (c.name != name) continue;
        async_tb::CaseCtx ctx;
        c.fn(ctx);
        if (out.empty()) out = name + ".json";
        if (!async_tb::write_case_json(c, ctx, TARGET_NAME, out)) return 3;
        const bool failed = ctx.log.any() || ctx.log.aborted();
        std::printf("%s: %s\n", name.c_str(), failed ? "FAIL" : "PASS");
        for (const auto& kv : ctx.log.counts()) {
            std::printf("  %s: %s\n", kv.first.c_str(), ctx.log.summary(kv.first).c_str());
        }
        if (ctx.log.aborted()) {
            std::printf("  aborted: %s\n", ctx.log.abort_reason().c_str());
        }
        return failed ? 1 : 0;
    }
    std::fprintf(stderr, "unknown case '%s'\n", name.c_str());
    return 2;
}
