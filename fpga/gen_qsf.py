#!/usr/bin/env python3
"""Generate soniccam.qpf and soniccam.qsf directly from mfg/main/review/netlist.xml."""
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NETLIST = ROOT / "mfg/main/review/netlist.xml"
OUT = Path(__file__).resolve().parent

tree = ET.parse(NETLIST)
u1_pins = {}
for net in tree.findall(".//nets/net"):
    nname = net.attrib["name"]
    for node in net.findall("node"):
        if node.attrib["ref"] == "U1":
            u1_pins[nname] = f"PIN_{node.attrib['pin']}"

SIGNAL_MAP = {
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/OSC_49M152":       "osc_49m152",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FPGA_PDM_CLK_OUT": "pdm_clk_out",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FT_CLKOUT_60M":    "ft_clkout",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FT_RXF_N":         "ft_rxf_n",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FT_TXE_N":         "ft_txe_n",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FT_RD_N":          "ft_rd_n",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FT_WR_N":          "ft_wr_n",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FT_OE_N":          "ft_oe_n",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FT_SIWU_N":        "ft_siwu_n",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FPGA_SPI_CS":      "spi_cs_n",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FPGA_SPI_SCK":     "spi_sck",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FPGA_SPI_MOSI":    "spi_mosi",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/FPGA_SPI_MISO":    "spi_miso",
    "/Cyclone IV E FPGA & Low-Skew Clock Tree/EXT_TRIG":         "ext_trig",
}
for i in range(8):
    SIGNAL_MAP[f"/Cyclone IV E FPGA & Low-Skew Clock Tree/FT_D{i}"] = f"ft_d[{i}]"
for i in range(32):
    SIGNAL_MAP[f"/PDM_D{i}"] = f"pdm_d[{i}]"

pin_lines = []
for net_name, port in sorted(SIGNAL_MAP.items(), key=lambda x: x[1]):
    assert net_name in u1_pins, f"Missing net in netlist.xml: {net_name}"
    pin = u1_pins[net_name]
    pin_lines.append(f'set_location_assignment {pin} -to "{port}"')
    pin_lines.append(f'set_instance_assignment -name IO_STANDARD "3.3-V LVCMOS" -to "{port}"')

qpf = """QUARTUS_VERSION = "21.1"
PROJECT_REVISION = "soniccam"
"""

qsf = f"""set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE EP4CE10E22I7
set_global_assignment -name TOP_LEVEL_ENTITY soniccam_top
set_global_assignment -name VERILOG_FILE soniccam_top.v
set_global_assignment -name SDC_FILE soniccam.sdc
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name GENERATE_RBF_FILE ON
set_global_assignment -name CYCLONEII_RESERVE_NCEO_AFTER_CONFIGURATION "USE AS REGULAR IO"
set_global_assignment -name RESERVE_DATA0_AFTER_CONFIGURATION "USE AS REGULAR IO"
set_global_assignment -name RESERVE_DATA1_AFTER_CONFIGURATION "USE AS REGULAR IO"
set_global_assignment -name RESERVE_DATA7_THROUGH_DATA2_AFTER_CONFIGURATION "USE AS REGULAR IO"
set_global_assignment -name RESERVE_FLASH_NCE_AFTER_CONFIGURATION "USE AS REGULAR IO"
set_global_assignment -name RESERVE_DCLK_AFTER_CONFIGURATION "USE AS REGULAR IO"
set_global_assignment -name ENABLE_DEVICE_WIDE_OE OFF
set_global_assignment -name ENABLE_DEVICE_WIDE_RESET OFF
set_global_assignment -name ENABLE_INIT_DONE_OUTPUT OFF
set_global_assignment -name USE_CONFIGURATION_DEVICE OFF
set_global_assignment -name RESERVE_ALL_UNUSED_PINS_WEAK_PULLUP "AS INPUT TRI-STATED WITH WEAK PULL-UP"
set_global_assignment -name ENABLE_OCT_DONE OFF
set_global_assignment -name ON_CHIP_BITSTREAM_DECOMPRESSION OFF

# Fast I/O registers for 60 MHz FT232HL Synchronous FT245 FIFO
set_instance_assignment -name FAST_OUTPUT_REGISTER ON -to "ft_d[*]"
set_instance_assignment -name FAST_OUTPUT_REGISTER ON -to "ft_wr_n"
set_instance_assignment -name FAST_INPUT_REGISTER  ON -to "ft_txe_n"

# Pin assignments auto-generated from mfg/main/review/netlist.xml ({len(SIGNAL_MAP)} pins)
""" + "\n".join(pin_lines) + "\n"

(OUT / "soniccam.qpf").write_text(qpf)
(OUT / "soniccam.qsf").write_text(qsf)
print(f"Generated soniccam.qpf and soniccam.qsf with {len(SIGNAL_MAP)} verified pins from netlist.xml.")
