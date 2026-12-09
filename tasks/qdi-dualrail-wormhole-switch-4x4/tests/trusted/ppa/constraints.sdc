# Clockless QDI inter-stage SDC for `qdi_wormhole_switch_4x4` (DATA_W = 8, PORT_EN_MASK = 4'b1111)
set max_delay_ns $::env(PPA_MAX_DELAY_NS)
set in_delay_ns  $::env(PPA_INPUT_DELAY_NS)
set out_delay_ns $::env(PPA_OUTPUT_DELAY_NS)
set out_load_pf  $::env(PPA_OUTPUT_LOAD_PF)
set drv_cell     $::env(PPA_DRIVING_CELL)

create_clock -name vclk_async -period $max_delay_ns

set non_rst_inputs [all_inputs]
set idx [lsearch -exact $non_rst_inputs [get_ports rst_n]]
if {$idx >= 0} {
    set non_rst_inputs [lreplace $non_rst_inputs $idx $idx]
}

set_input_delay  $in_delay_ns  -clock vclk_async $non_rst_inputs
set_output_delay $out_delay_ns -clock vclk_async [all_outputs]
set_false_path -from [get_ports rst_n]
set_driving_cell -lib_cell $drv_cell [all_inputs]
set_load $out_load_pf [all_outputs]

# Break transparent latch D->Q and GATE/GATE_N->Q arcs so every stage-to-stage cone is timed cleanly
set latch_q_pins {}
set latch_end_pins {}
foreach inst [get_cells -quiet *] {
    set mname [get_property $inst ref_name]
    if {[string match "*dl*t*" $mname]} {
        set iname [get_full_name $inst]
        set_disable_timing $inst -from D -to Q
        lappend latch_q_pins [get_pins "$iname/Q"]
        lappend latch_end_pins $inst
        if {[llength [get_pins -quiet "$iname/GATE"]] > 0} {
            set_disable_timing $inst -from GATE -to Q
            lappend latch_end_pins [get_pins "$iname/GATE"]
        }
        if {[llength [get_pins -quiet "$iname/GATE_N"]] > 0} {
            set_disable_timing $inst -from GATE_N -to Q
            lappend latch_end_pins [get_pins "$iname/GATE_N"]
        }
    }
}

if {[llength $latch_q_pins] > 0} {
    set_max_delay $max_delay_ns -from [concat $non_rst_inputs $latch_q_pins] -to [concat [all_outputs] $latch_end_pins]
} else {
    set_max_delay $max_delay_ns -from $non_rst_inputs -to [all_outputs]
}
