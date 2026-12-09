# SKY130HD post-synthesis timing constraints for `axi4_async_burst_bridge`.
set_units -time ns

set period_ns $::env(PPA_CLOCK_PERIOD_NS)
set uncertainty_ns $::env(PPA_CLOCK_UNCERTAINTY_NS)
set input_ns $::env(PPA_INPUT_DELAY_NS)
set output_ns $::env(PPA_OUTPUT_DELAY_NS)
set load_pf $::env(PPA_OUTPUT_LOAD_PF)

create_clock -name s_clk -period $period_ns [get_ports s_clk]
create_clock -name m_clk -period $period_ns [get_ports m_clk]
create_clock -name cfg_clk -period $period_ns [get_ports cfg_clk]

set_clock_groups -asynchronous -group {s_clk} -group {m_clk} -group {cfg_clk}
set_clock_uncertainty $uncertainty_ns [all_clocks]

proc _bits {base lo hi} {
    set r {}
    for {set b $lo} {$b <= $hi} {incr b} {
        lappend r "${base}\[$b\]"
    }
    return [get_ports $r]
}

# Clock domain `s_clk` I/O
set s_clk_in_ports [concat \
    [get_ports {s_awvalid s_wvalid s_wlast s_bready s_arvalid s_rready}] \
    [_bits s_awid 0 2] \
    [_bits s_awaddr 0 23] \
    [_bits s_awlen 0 3] \
    [_bits s_awsize 0 2] \
    [_bits s_awburst 0 1] \
    [_bits s_wdata 0 31] \
    [_bits s_wstrb 0 3] \
    [_bits s_arid 0 2] \
    [_bits s_araddr 0 23] \
    [_bits s_arlen 0 3] \
    [_bits s_arsize 0 2] \
    [_bits s_arburst 0 1]]
set_input_delay $input_ns -clock s_clk $s_clk_in_ports
set s_clk_out_ports [concat \
    [get_ports {s_awready s_wready s_bvalid s_arready s_rvalid s_rlast}] \
    [_bits s_bid 0 2] \
    [_bits s_bresp 0 1] \
    [_bits s_rid 0 2] \
    [_bits s_rdata 0 31] \
    [_bits s_rresp 0 1]]
set_output_delay $output_ns -clock s_clk $s_clk_out_ports

# Clock domain `m_clk` I/O
set m_clk_in_ports [concat \
    [get_ports {m_awready m_wready m_bvalid m_arready m_rvalid m_rlast}] \
    [_bits m_bid 0 2] \
    [_bits m_bresp 0 1] \
    [_bits m_rid 0 2] \
    [_bits m_rdata 0 31] \
    [_bits m_rresp 0 1]]
set_input_delay $input_ns -clock m_clk $m_clk_in_ports
set m_clk_out_ports [concat \
    [get_ports {m_awvalid m_wvalid m_wlast m_bready m_arvalid m_rready}] \
    [_bits m_awid 0 2] \
    [_bits m_awaddr 0 23] \
    [_bits m_awlen 0 3] \
    [_bits m_awsize 0 2] \
    [_bits m_awburst 0 1] \
    [_bits m_wdata 0 31] \
    [_bits m_wstrb 0 3] \
    [_bits m_arid 0 2] \
    [_bits m_araddr 0 23] \
    [_bits m_arlen 0 3] \
    [_bits m_arsize 0 2] \
    [_bits m_arburst 0 1]]
set_output_delay $output_ns -clock m_clk $m_clk_out_ports

# Clock domain `cfg_clk` I/O
set cfg_clk_in_ports [get_ports {cfg_quiesce_req cfg_stat_clr}]
set_input_delay $input_ns -clock cfg_clk $cfg_clk_in_ports
set cfg_clk_out_ports [concat \
    [get_ports {stat_quiesced stat_busy stat_wr_done_pulse stat_rd_done_pulse stat_err_resp_pulse}] \
    [_bits stat_wr_cnt 0 15] \
    [_bits stat_rd_cnt 0 15] \
    [_bits stat_err_cnt 0 15]]
set_output_delay $output_ns -clock cfg_clk $cfg_clk_out_ports

# Asynchronous resets across all clock domains
set_false_path -from [get_ports {s_rst_n m_rst_n cfg_rst_n}]

set_driving_cell -lib_cell $::env(PPA_DRIVING_CELL) [all_inputs -no_clocks]
set_load $load_pf [all_outputs]
set_max_area 250000
