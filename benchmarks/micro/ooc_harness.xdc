# Minimal 4-pin harness XDC using verified XC7Z010CLG400-1 pins from emio-uart/openxc7/top.xdc.
# Used strictly for reproducible P&R benchmarking (not standalone SD boot).
set_property PACKAGE_PIN U14 [get_ports clk]
set_property PACKAGE_PIN W14 [get_ports rst]
set_property PACKAGE_PIN W13 [get_ports en]
set_property PACKAGE_PIN H17 [get_ports obs]
set_property IOSTANDARD LVCMOS33 [get_ports clk]
set_property IOSTANDARD LVCMOS33 [get_ports rst]
set_property IOSTANDARD LVCMOS33 [get_ports en]
set_property IOSTANDARD LVCMOS33 [get_ports obs]
