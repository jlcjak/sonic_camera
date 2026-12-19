# Timing constraints for SonicCam-64 (EP4CE10E22I7N)

create_clock -name osc_49m152 -period 20.345 [get_ports {osc_49m152}]
create_clock -name ft_clkout  -period 16.667 [get_ports {ft_clkout}]

set_clock_groups -asynchronous -group [get_clocks {osc_49m152}] -group [get_clocks {ft_clkout}]

# FT232HL Synchronous FT245 FIFO I/O timing (60 MHz, FT232H datasheet Table 4.5)
# TXE# valid max 7.15 ns after ft_clkout rising edge; hold min 0 ns
set_input_delay  -clock ft_clkout -max 7.5 [get_ports {ft_txe_n ft_rxf_n}]
set_input_delay  -clock ft_clkout -min 0.0 [get_ports {ft_txe_n ft_rxf_n}]

# WR# and D[7:0] setup min 7.15 ns before ft_clkout rising edge; hold min 0 ns
set_output_delay -clock ft_clkout -max 7.2 [get_ports {ft_wr_n ft_d[*]}]
set_output_delay -clock ft_clkout -min 0.0 [get_ports {ft_wr_n ft_d[*]}]

# Asynchronous slow / oversampled interfaces (synchronized internally)
set_false_path -from [get_ports {pdm_d[*] spi_cs_n spi_sck spi_mosi ext_trig}]
set_false_path -to   [get_ports {pdm_clk_out spi_miso ft_rd_n ft_oe_n ft_siwu_n}]
