#!/usr/bin/env python3
"""Program FT232HL (U7) + 93LC56BT EEPROM (U8) with a clean, zero-initialized
FT232H Synchronous 245 FIFO EEPROM image (per FTDI AN_121 / libftdi spec).

IMPORTANT: pyftdi's FtdiEeprom.initialize() leaves unconfigured bytes at 0xFF
when starting from a blank EEPROM, which sets invalid bmAttributes, isochronous
mode, and invalid chip-type bytes! This script explicitly zeroes the 256-byte
buffer before populating ONLY the exact FT232H 245 FIFO fields and checksum.
"""
import argparse
import struct
import time
from pyftdi.eeprom import FtdiEeprom
from pyftdi.ftdi import Ftdi


def build_ft232h_245fifo_eeprom(
    vendor_id=0x0403,
    product_id=0x6014,
    manufacturer="SonicCam",
    product="SonicCam-64 Audio",
    serial="SC640001",
    max_power_ma=250,
):
    """Build exact 256-byte FT232H + 93LC56 (0x56) EEPROM image for 245 FIFO mode."""
    buf = bytearray(256)

    # 0x00: Channel A config: bits[3:0]=0x1 (245 FIFO), bit4=0 (D2XX driver), bit7=0
    buf[0x00] = 0x01
    # 0x01: Misc config = 0x00 (bit7=0 DISABLES ACBUS7 PWRSAV# low-power suspend!)
    buf[0x01] = 0x00
    # 0x02..0x03: Vendor ID (LE)
    struct.pack_into("<H", buf, 0x02, vendor_id)
    # 0x04..0x05: Product ID (LE)
    struct.pack_into("<H", buf, 0x04, product_id)
    # 0x06..0x07: Release number (FT232H = 0x0900)
    struct.pack_into("<H", buf, 0x06, 0x0900)
    # 0x08: USB bmAttributes = 0x80 (bus-powered, no remote wakeup)
    buf[0x08] = 0x80
    # 0x09: MaxPower in 2 mA units (250 mA -> 125 = 0x7D)
    buf[0x09] = max(1, min(250, max_power_ma // 2))
    # 0x0A: PnP / serial / suspend: bit3=1 (use serial number), bit2=0 (no suspend pulldown)
    buf[0x0A] = 0x08
    # 0x0B: Isochronous flags = 0x00 (BULK endpoints!)
    buf[0x0B] = 0x00
    # 0x0C: Group 0 (AL/AH) drive = 0x00 (4 mA, normal slew, no schmitt) -> 0x02 for 8 mA fast slew
    buf[0x0C] = 0x01  # 8 mA drive, fast slew (clean 60 MHz CLKOUT & data edges!)
    # 0x0D: Group 1 (BL/BH) drive = 0x01 (8 mA drive, fast slew)
    buf[0x0D] = 0x01

    # Strings start at 0xA0 (standard FT232H string area)
    pos = 0xA0
    for ptr_off, text in ((0x0E, manufacturer), (0x10, product), (0x12, serial)):
        enc = text.encode("utf-16-le")
        slen = len(enc) + 2
        buf[ptr_off] = pos
        buf[ptr_off + 1] = slen
        buf[pos] = slen
        buf[pos + 1] = 0x03  # USB STRING descriptor
        buf[pos + 2 : pos + slen] = enc
        pos += slen

    # 0x18..0x1C: CBUS0..CBUS9 functions = 0x00 (TRISTATE / default for 245 FIFO)
    for a in range(0x18, 0x1D):
        buf[a] = 0x00

    # 0x1E: EEPROM type (0x56 = 93LC56 / 256 bytes)
    buf[0x1E] = 0x56

    # Compute FT232H 16-bit checksum over bytes 0x00..0xFD (stored at 0xFE..0xFF)
    # Standard FTDI algorithm: checksum=0xAAAA; for each LE word: checksum ^= w; checksum = rol16(checksum, 1)
    crc = 0xAAAA
    for off in range(0, 0xFE, 2):
        w = buf[off] | (buf[off + 1] << 8)
        crc ^= w
        crc = ((crc << 1) | (crc >> 15)) & 0xFFFF
    struct.pack_into("<H", buf, 0xFE, crc)
    return bytes(buf)


def dump_hex(data: bytes):
    for off in range(0, 0x30, 16):
        print(f"  0x{off:02x}: " + " ".join(f"{b:02x}" for b in data[off : off + 16]))
    print(f"  0xfe: {data[0xfe]:02x} {data[0xff]:02x}")


def main():
    ap = argparse.ArgumentParser(description="Read or program SonicCam-64 FT232HL EEPROM for 245 FIFO mode")
    ap.add_argument("--url", default="ftdi://0x0403:0x6014/1", help="PyFtdi device URL")
    ap.add_argument("--program", action="store_true", help="Write clean 245 FIFO image to 93LC56BT EEPROM")
    ap.add_argument("--erase", action="store_true", help="Erase EEPROM to 0xFF (factory default UART)")
    ap.add_argument("--verify-only", action="store_true", help="Only read & dump current EEPROM")
    ap.add_argument("--dry-run", action="store_true", help="Print the generated EEPROM image without touching USB")
    args = ap.parse_args()

    img = build_ft232h_245fifo_eeprom()
    if args.dry_run:
        print("=== Dry-Run Clean FT232H 245 FIFO EEPROM Image ===")
        dump_hex(img)
        return

    ftdi = Ftdi()
    ftdi.open_from_url(args.url)
    try:
        cur = ftdi.read_eeprom(0, 256)
        print("=== Current FT232HL EEPROM ===")
        dump_hex(cur)

        if args.erase:
            print("\n=== Erasing 93LC56BT EEPROM ===")
            ftdi.erase_eeprom()
            print("  Erased!")
        elif args.program and not args.verify_only:
            print("\n=== Writing Clean FT232H 245 FIFO Image (256 B) ===")
            dump_hex(img)
            ftdi.overwrite_eeprom(img, dry_run=False)
            rb = ftdi.read_eeprom(0, 256)
            if rb != img:
                raise RuntimeError("EEPROM readback mismatch!")
            print("  EEPROM written & byte-for-byte verified (256/256 bytes match)!")
    finally:
        ftdi.close()


if __name__ == "__main__":
    main()
