#define QDI_STR_INNER(x) #x
#define QDI_HEADER_OF(p) QDI_STR_INNER(p.h)
#include QDI_HEADER_OF(VM_PREFIX)
#include "all_cases.hpp"

#include <cstring>
#include <iostream>
#include <string>

#ifndef QDI_DATA_W
#define QDI_DATA_W 8
#endif

#ifndef QDI_PORT_MASK
#define QDI_PORT_MASK 15
#endif

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    std::string case_name;
    std::string out_path;
    for (int i = 1; i < argc; ++i) {
        if (std::strcmp(argv[i], "--case") == 0 && i + 1 < argc) {
            case_name = argv[++i];
        } else if (std::strcmp(argv[i], "--out") == 0 && i + 1 < argc) {
            out_path = argv[++i];
        }
    }
    if (case_name.empty() || out_path.empty()) {
        std::cerr << "Usage: " << argv[0] << " --case <name> --out <json_path>\n";
        return 2;
    }

    using Dut = VM_PREFIX;
    qdi_tb::CaseReport rep(case_name);

#if (QDI_DATA_W == 8) && (QDI_PORT_MASK == 15)
    if (case_name == "case_01_reset_and_skewed_protocol") {
        qdi_tb::run_case_01_reset_and_skewed_protocol<Dut, 8>(rep);
    } else if (case_name == "case_02_slack_and_cutthrough") {
        qdi_tb::run_case_02_slack_and_cutthrough<Dut, 8>(rep);
    } else if (case_name == "case_03_header_ttl_and_passthrough") {
        qdi_tb::run_case_03_header_ttl_and_passthrough<Dut, 8>(rep);
    } else if (case_name == "case_04_wormhole_atomicity") {
        qdi_tb::run_case_04_wormhole_atomicity<Dut, 8>(rep);
    } else if (case_name == "case_05a_err_drain_default") {
        qdi_tb::run_case_05a_err_drain_default<Dut, 8>(rep);
    } else if (case_name == "case_06a_crc8_dw8") {
        qdi_tb::run_crc8_suite<Dut, 8>(rep, "SIMV-F05-CRC8-DW8", false);
    } else if (case_name == "case_07_isolation_permutation_ordering") {
        qdi_tb::run_case_07_isolation_permutation_ordering<Dut, 8>(rep);
    } else if (case_name == "case_08_fairness_and_bounded_wait") {
        qdi_tb::run_case_08_fairness_and_bounded_wait<Dut, 8>(rep);
    } else {
        std::cerr << "Unknown case for dw8_def: " << case_name << "\n";
        return 2;
    }
#elif (QDI_DATA_W == 16) && (QDI_PORT_MASK == 15)
    if (case_name == "case_06b_crc8_dw16") {
        qdi_tb::run_crc8_suite<Dut, 16>(rep, "SIMV-F05-CRC8-DW16", true);
    } else {
        std::cerr << "Unknown case for dw16_def: " << case_name << "\n";
        return 2;
    }
#elif (QDI_DATA_W == 16) && (QDI_PORT_MASK == 10)
    if (case_name == "case_05b_port_mask_1010_dw16") {
        qdi_tb::run_case_05b_port_mask_1010_dw16<Dut, 16>(rep);
    } else {
        std::cerr << "Unknown case for dw16_m1010: " << case_name << "\n";
        return 2;
    }
#elif (QDI_DATA_W == 8) && (QDI_PORT_MASK == 0)
    if (case_name == "case_05c_port_mask_0000") {
        qdi_tb::run_case_05c_port_mask_0000<Dut, 8>(rep);
    } else {
        std::cerr << "Unknown case for dw8_m0000: " << case_name << "\n";
        return 2;
    }
#else
#error "Unsupported QDI_DATA_W / QDI_PORT_MASK target macro combination"
#endif

    if (!rep.write_json(out_path)) {
        std::cerr << "Failed to write case report JSON to " << out_path << "\n";
        return 2;
    }
    return rep.ok() ? 0 : 1;
}
