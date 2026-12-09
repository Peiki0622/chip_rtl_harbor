# Deterministic post-synthesis SKY130HD area, multi-clock STA, and vectorless power script.
set_thread_count $::env(PPA_THREADS)

read_liberty $::env(SKY130_HD_LIBERTY)
read_lef     $::env(SKY130_HD_TLEF)
read_lef     $::env(SKY130_HD_CLEF)
read_verilog $::env(PPA_NETLIST_V)
link_design  $::env(PPA_TOP)

source $::env(PPA_SDC)

# Pre-placement slew / capacitance / fanout buffering & gate sizing (no floorplan/PnR)
repair_design

set block [ord::get_db_block]
set dbu [$block getDbUnitsPerMicron]
set area 0.0
set count 0
foreach inst [$block getInsts] {
    set master [$inst getMaster]
    set type [$master getType]
    if {$type ni {CORE_SPACER CORE_WELLTAP} && ![string match "ENDCAP*" $type]} {
        set cell_area [expr {double([$master getWidth]) * [$master getHeight] / $dbu / $dbu}]
        set area [expr {$area + $cell_area}]
        incr count
    }
}
set f [open "$::env(PPA_WORK)/area.json" w]
puts $f "{\"area_um2\": $area, \"logical_instances\": $count}"
close $f

check_setup -verbose > "$::env(PPA_WORK)/constraints-check.rpt"
puts "PPA_CLOCK_PERIOD [get_property [get_clocks src_clk] period]"
report_worst_slack -max -digits 8
report_worst_slack -min -digits 8
puts "PPA_DRV slew [sta::max_slew_violation_count] capacitance [sta::max_capacitance_violation_count] fanout [sta::max_fanout_violation_count]"

set_power_activity -global -activity $::env(PPA_SIGNAL_ACTIVITY) -duty $::env(PPA_SIGNAL_DUTY) -clock src_clk
set_power_activity -input_ports [get_ports {src_rst_n dst_rst_n cfg_rst_n}] -activity 0.0 -duty 1.0 -clock src_clk
puts "PPA_POWER_METHOD vectorless_fixed_activity"
report_power -digits 10
exit
