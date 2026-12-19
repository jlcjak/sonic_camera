"""SonicCam-64 RP2040 Supervisor, PIO Passive Serial FPGA Loader & Telemetry CLI.

Verified pinout from mfg/main/review/netlist.xml (U11 RP2040):
  GPIO2  = FPGA_DCLK      GPIO8  = FPGA_SPI_MISO   GPIO16 = I2C0_SDA (SHT40 0x44)
  GPIO3  = FPGA_DATA0     GPIO9  = FPGA_SPI_CS     GPIO17 = I2C0_SCL (SHT40 0x44)
  GPIO4  = FPGA_nCONFIG   GPIO10 = FPGA_SPI_SCK    GPIO18 = LED_STAT_G (D2, active HIGH)
  GPIO5  = FPGA_nSTATUS   GPIO11 = FPGA_SPI_MOSI   GPIO19 = LED_STAT_R (D3, active HIGH)
  GPIO6  = FPGA_CONF_DONE GPIO12 = FT_RESET_N      GPIO20 = EXT_TRIG
                          GPIO13 = CLK_BUF_EN (CDCLVC1108 1G, active HIGH)
"""
import json
import math
import os
import select
import sys
import time
import rp2
from machine import I2C, Pin, SPI

# --- Pins ---
pin_nconfig   = Pin(4,  Pin.OUT, value=1)
pin_nstatus   = Pin(5,  Pin.IN,  Pin.PULL_UP)
pin_conf_done = Pin(6,  Pin.IN,  Pin.PULL_UP)

pin_spi_cs    = Pin(9,  Pin.OUT, value=1)
pin_ft_rst_n  = Pin(12, Pin.OUT, value=1)
pin_clk_en    = Pin(13, Pin.OUT, value=1)

led_g         = Pin(18, Pin.OUT, value=0)
led_r         = Pin(19, Pin.OUT, value=0)
pin_trig      = Pin(20, Pin.OUT, value=0)

spi = SPI(1, baudrate=4_000_000, polarity=0, phase=0, bits=8,
          sck=Pin(10), mosi=Pin(11), miso=Pin(8))
i2c = I2C(0, scl=Pin(17), sda=Pin(16), freq=400_000)

SHT40_ADDR = 0x44
RBF_PATH   = "/soniccam.rbf"


# --- RP2040 PIO Passive Serial Shifter (LSB-first DATA0 on GPIO3, DCLK on GPIO2) ---
@rp2.asm_pio(
    out_init=rp2.PIO.OUT_LOW,
    sideset_init=rp2.PIO.OUT_LOW,
    out_shiftdir=rp2.PIO.SHIFT_RIGHT,
    autopull=True,
    pull_thresh=32,
)
def ps_shift():
    out(pins, 1).side(0)   # Drive DATA0 (LSB first), DCLK = 0
    nop().side(1)          # Rising edge of DCLK latches DATA0 into Cyclone IV E


def load_fpga(path=RBF_PATH):
    """Configure Cyclone IV E EP4CE10E22I7N via Passive Serial (MSEL=000)."""
    t0 = time.ticks_ms()
    try:
        st = os.stat(path)
        size = st[6]
    except OSError:
        led_g.value(0)
        led_r.value(1)
        return {"ok": False, "error": "rbf_missing", "path": path}

    # Ensure DCLK/DATA0 start low
    Pin(2, Pin.OUT, value=0)
    Pin(3, Pin.OUT, value=0)

    # Pulse nCONFIG low >= 50 us (Cyclone IV spec: t_CFG >= 2 us)
    pin_nconfig.value(0)
    time.sleep_us(100)
    t_wait = time.ticks_ms()
    while pin_nstatus.value() != 0:
        if time.ticks_diff(time.ticks_ms(), t_wait) > 200:
            pin_nconfig.value(1)
            led_g.value(0)
            led_r.value(1)
            return {"ok": False, "error": "nstatus_stuck_high"}

    pin_nconfig.value(1)
    t_wait = time.ticks_ms()
    while pin_nstatus.value() == 0:
        if time.ticks_diff(time.ticks_ms(), t_wait) > 200:
            led_g.value(0)
            led_r.value(1)
            return {"ok": False, "error": "nstatus_stuck_low"}
    time.sleep_us(50)  # t_CF2CK >= 2 us

    # Run PIO at 16 MHz -> 8 MHz DCLK (~368 KB in ~0.37 s)
    sm = rp2.StateMachine(0, ps_shift, freq=16_000_000,
                          out_base=Pin(3), sideset_base=Pin(2))
    sm.active(1)

    buf = bytearray(4096)
    mv = memoryview(buf)
    sent = 0
    with open(path, "rb") as f:
        while True:
            n = f.readinto(buf)
            if not n:
                break
            rem = n & 3
            if rem:
                for i in range(4 - rem):
                    buf[n + i] = 0xFF
                n += 4 - rem
            for i in range(0, n, 4):
                word = buf[i] | (buf[i+1] << 8) | (buf[i+2] << 16) | (buf[i+3] << 24)
                sm.put(word)
            sent += n
            if pin_nstatus.value() == 0:
                sm.active(0)
                led_g.value(0)
                led_r.value(1)
                return {"ok": False, "error": "nstatus_dropped_mid_config", "sent": sent}

    # Extra initialization clocks (Cyclone IV requires >= 10 DCLK cycles after CONF_DONE)
    for _ in range(8):
        sm.put(0xFFFFFFFF)
    time.sleep_us(50)
    sm.active(0)
    Pin(2, Pin.OUT, value=0)

    elapsed = time.ticks_diff(time.ticks_ms(), t0)
    done = bool(pin_conf_done.value())
    nstat = bool(pin_nstatus.value())
    time.sleep_ms(5)
    magic = fpga_read(0x00) if done else 0

    ok = done and nstat and (magic == 0x5C64)
    led_g.value(1 if ok else 0)
    led_r.value(0 if ok else 1)
    return {
        "ok": ok,
        "bytes": size,
        "ms": elapsed,
        "conf_done": done,
        "nstatus": nstat,
        "magic": f"0x{magic:04X}",
    }


def fpga_xfer(is_write, addr, wdata=0):
    tx = bytes([
        ((1 if is_write else 0) << 7) | (addr & 0x7F),
        (wdata >> 8) & 0xFF,
        wdata & 0xFF,
    ])
    rx = bytearray(3)
    pin_spi_cs.value(0)
    spi.write_readinto(tx, rx)
    pin_spi_cs.value(1)
    return (rx[1] << 8) | rx[2]


def fpga_read(addr):
    return fpga_xfer(False, addr, 0)


def fpga_write(addr, val):
    fpga_xfer(True, addr, val)
    return fpga_read(addr)


def _crc8(data):
    crc = 0xFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31) & 0xFF if (crc & 0x80) else (crc << 1) & 0xFF
    return crc


def read_sht40():
    try:
        i2c.writeto(SHT40_ADDR, b"\xFD")  # High-precision T+RH measurement
        time.sleep_ms(10)
        raw = i2c.readfrom(SHT40_ADDR, 6)
        if _crc8(raw[0:2]) != raw[2] or _crc8(raw[3:5]) != raw[5]:
            return {"ok": False, "error": "crc_mismatch"}
        t_raw = (raw[0] << 8) | raw[1]
        rh_raw = (raw[3] << 8) | raw[4]
        temp_c = -45.0 + 175.0 * (t_raw / 65535.0)
        rh_pct = max(0.0, min(100.0, -6.0 + 125.0 * (rh_raw / 65535.0)))
        # Approximate speed of sound in moist air (m/s)
        c_ms = 331.3 * math.sqrt(1.0 + temp_c / 273.15) + 0.0124 * rh_pct
        return {"ok": True, "temp_c": round(temp_c, 2), "rh_pct": round(rh_pct, 2), "c_ms": round(c_ms, 2)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def ft_reset():
    pin_ft_rst_n.value(0)
    time.sleep_ms(50)
    pin_ft_rst_n.value(1)
    return {"ok": True, "action": "ft232h_reset_pulsed"}


def get_mic_mask():
    m0 = fpga_read(0x08)
    m1 = fpga_read(0x09)
    m2 = fpga_read(0x0A)
    m3 = fpga_read(0x0B)
    mask = m0 | (m1 << 16) | (m2 << 32) | (m3 << 48)
    alive = [i + 1 for i in range(64) if (mask >> i) & 1]
    dead  = [i + 1 for i in range(64) if not ((mask >> i) & 1)]
    return {"alive_count": len(alive), "dead_mics": dead, "mask_hex": f"0x{mask:016X}"}


def get_status():
    done = bool(pin_conf_done.value())
    nstat = bool(pin_nstatus.value())
    st = {
        "conf_done": done,
        "nstatus": nstat,
        "clk_buf_en": bool(pin_clk_en.value()),
        "i2c_devs": [hex(a) for a in i2c.scan()],
        "sht40": read_sht40(),
    }
    if done:
        magic = fpga_read(0x00)
        st["fpga"] = {
            "magic": f"0x{magic:04X}",
            "ctrl": f"0x{fpga_read(0x01):04X}",
            "status": f"0x{fpga_read(0x02):04X}",
            "frame_cnt": fpga_read(0x03),
            "overrun_cnt": fpga_read(0x04),
            "ft_clk_khz": fpga_read(0x05),
            "mics": get_mic_mask(),
        }
    return st


def handle_cmd(line):
    parts = line.strip().split()
    if not parts:
        return None
    cmd = parts[0].lower()
    if cmd == "status":
        return get_status()
    if cmd == "sht40":
        return read_sht40()
    if cmd == "fpga_load":
        return load_fpga(parts[1] if len(parts) > 1 else RBF_PATH)
    if cmd == "fpga_read" and len(parts) >= 2:
        a = int(parts[1], 0)
        return {"addr": hex(a), "val": f"0x{fpga_read(a):04X}", "dec": fpga_read(a)}
    if cmd == "fpga_write" and len(parts) >= 3:
        a = int(parts[1], 0)
        v = int(parts[2], 0)
        rb = fpga_write(a, v)
        return {"addr": hex(a), "written": f"0x{v:04X}", "readback": f"0x{rb:04X}"}
    if cmd == "stream_start":
        mode = int(parts[1], 0) if len(parts) > 1 else 0
        gain = int(parts[2], 0) if len(parts) > 2 else 2
        # Clear counters first, then enable streaming
        fpga_write(0x01, ((gain & 7) << 4) | (1 << 3) | ((mode & 3) << 1) | 0)
        val = ((gain & 7) << 4) | ((mode & 3) << 1) | 1
        rb = fpga_write(0x01, val)
        return {"ok": True, "ctrl": f"0x{rb:04X}", "mode": mode, "gain_shift": gain}
    if cmd == "stream_stop":
        cur = fpga_read(0x01)
        rb = fpga_write(0x01, cur & ~1)
        return {"ok": True, "ctrl": f"0x{rb:04X}"}
    if cmd == "mics":
        return get_mic_mask()
    if cmd == "ft_reset":
        return ft_reset()
    if cmd == "clk_en" and len(parts) >= 2:
        pin_clk_en.value(1 if int(parts[1]) else 0)
        return {"clk_buf_en": bool(pin_clk_en.value())}
    if cmd == "led" and len(parts) >= 3:
        led_g.value(1 if int(parts[1]) else 0)
        led_r.value(1 if int(parts[2]) else 0)
        return {"g": led_g.value(), "r": led_r.value()}
    return {"ok": False, "error": "unknown_cmd", "cmd": cmd}


# --- Power-up boot sequence ---
pin_ft_rst_n.value(1)
pin_clk_en.value(1)
boot_res = load_fpga(RBF_PATH)
if not boot_res.get("ok"):
    # Blink green/red briefly so user sees RP2040 is alive even before RBF upload
    for _ in range(2):
        led_g.value(1); led_r.value(0); time.sleep_ms(120)
        led_g.value(0); led_r.value(1); time.sleep_ms(120)
    led_g.value(0); led_r.value(1)


def run_cli():
    """Line-based JSON CLI over USB CDC (call run_cli() or leave REPL open)."""
    poller = select.poll()
    poller.register(sys.stdin, select.POLLIN)
    print(json.dumps({"event": "soniccam_ready", "boot": boot_res}))
    while True:
        if poller.poll(250):
            line = sys.stdin.readline()
            if not line:
                continue
            if line.strip() == "repl":
                print(json.dumps({"event": "entering_repl"}))
                break
            try:
                res = handle_cmd(line)
                if res is not None:
                    print(json.dumps(res))
            except Exception as e:
                print(json.dumps({"ok": False, "error": str(e)}))
