# SKY130HD post-synthesis timing constraints for `async_2phase_handshake_bridge`.
set_units -time ns

set period_ns $::env(PPA_CLOCK_PERIOD_NS)
set uncertainty_ns $::env(PPA_CLOCK_UNCERTAINTY_NS)
set input_ns $::env(PPA_INPUT_DELAY_NS)
set output_ns $::env(PPA_OUTPUT_DELAY_NS)
set load_pf $::env(PPA_OUTPUT_LOAD_PF)

create_clock -name src_clk -period $period_ns [get_ports src_clk]
create_clock -name dst_clk -period $period_ns [get_ports dst_clk]
create_clock -name cfg_clk -period $period_ns [get_ports cfg_clk]

set_clock_groups -asynchronous -group {src_clk} -group {dst_clk} -group {cfg_clk}
set_clock_uncertainty -setup $uncertainty_ns [all_clocks]

proc _bits {base lo hi} {
    set r {}
    for {set b $lo} {$b <= $hi} {incr b} {
        lappend r "${base}\[$b\]"
    }
    return [get_ports $r]
}

# Clock domain `src_clk` I/O
set src_clk_in_ports [concat \
    [get_ports {fwd_in_valid fwd_in_last bwd_out_ready}] \
    [_bits fwd_in_data 0 31]]
set_input_delay $input_ns -clock src_clk $src_clk_in_ports
set src_clk_out_ports [concat \
    [get_ports {fwd_in_ready bwd_out_valid}] \
    [_bits bwd_out_data 0 31]]
set_output_delay $output_ns -clock src_clk $src_clk_out_ports

# Clock domain `dst_clk` I/O
set dst_clk_in_ports [concat \
    [get_ports {dst_ack rsp_req}] \
    [_bits rsp_data 0 31]]
set_input_delay $input_ns -clock dst_clk $dst_clk_in_ports
set dst_clk_out_ports [concat \
    [get_ports {dst_req dst_last rsp_ack}] \
    [_bits dst_data 0 31]]
set_output_delay $output_ns -clock dst_clk $dst_clk_out_ports

# Clock domain `cfg_clk` I/O
set cfg_clk_in_ports [get_ports {cfg_4phase_en cfg_stat_clr}]
set_input_delay $input_ns -clock cfg_clk $cfg_clk_in_ports
set cfg_clk_out_ports [concat \
    [get_ports {stat_busy stat_fwd_busy stat_bwd_busy}] \
    [_bits stat_fwd_beats 0 15] \
    [_bits stat_fwd_pkts 0 15] \
    [_bits stat_bwd_beats 0 15]]
set_output_delay $output_ns -clock cfg_clk $cfg_clk_out_ports

# Asynchronous resets across all clock domains
set_false_path -from [get_ports {src_rst_n dst_rst_n cfg_rst_n}]

set_driving_cell -lib_cell $::env(PPA_DRIVING_CELL) [all_inputs -no_clocks]
set_load $load_pf [all_outputs]
set_max_area 250000
