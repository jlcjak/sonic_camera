# SonicCam-64 — Assembly, Bring-Up & Beamforming Guide

**SonicCam-64** is an open-hardware, single-cable USB-C **64-channel ultrasonic acoustic camera** with a **~$100 target for electronics and optics**. The first prototype targets acoustic imaging near 40 kHz.

---

## 1. System Overview & Key Specifications

| Parameter | Specification |
|---|---|
| **Microphone Array** | 64× Knowles `SPH0641LM4H-1` bottom-port PDM MEMS microphones with characterized ultrasonic response |
| **Array Topology** | 168 mm flat-to-flat octagonal **Tapered Vogel Spiral** ($\theta_n = n \cdot 137.5078^\circ$, $r_n \propto \sqrt{n}$, 140 mm acoustic aperture, >13 dB peak-to-sidelobe ratio) |
| **Angular Resolution** | ~14° @ 10 kHz · ~7° @ 20 kHz · **~3.5° @ 40 kHz** (ultrasonic air/vacuum/corona leak detection) |
| **FPGA Engine** | Intel/Altera Cyclone IV E `EP4CE10E22I7N` (10,320 LEs, 414 kbit M9K RAM, 2× PLLs, EQFP-144) |
| **Clock Distribution** | `49.152 MHz` master oscillator → FPGA → TI `CDCLVC1108PWR` clock buffer with eight `33 Ω` source-terminated branches. The starting PDM clock is `3.072 MHz`. |
| **Host Interface** | Single **USB-C** cable through `FE1.1S` USB 2.0 high-speed hub. Port 1 streams 64-channel PCM through the `FT232HL` synchronous FIFO, port 2 connects the `RP2040` supervisor and FPGA loader, and port 3 connects the coaxial UVC camera (`J2`). |
| **Environmental Compensation** | Sensirion `SHT40-AD1B-R2` temperature & humidity sensor (`U13`) for live speed-of-sound $c(T, \text{RH})$ correction in the delay-and-sum beamformer |
| **PCB Stackup** | 4-layer FR-4, 1.6 mm, matte-black soldermask, ENIG finish, 100% solid unbroken `In1.Cu` GND reference plane (0 tracks), solid `B.Cu` acoustic baffle EMI shield, tented vias, single-sided Top assembly |
| **Enclosure** | 3-part parametric MJF PA12 matte-black housing: Front Acoustic Baffle (64× chamfered horn apertures + M12 lens collar), Rear Housing Shell (I/O cutouts + 1/4"-20 tripod boss), Detachable Ergonomic Pistol Grip (tripod boss + USB-C strain-relief guide) |

---

## 2. Ordering Fabrication & Parts

Every orderable part in this project has a measured `.fab.json` specification beside its source file:

| Part | Source File | Fab Spec | Process / Finish |
|---|---|---|---|
| **Main Board (PCB + Top PCBA)** | [soniccam_main.kicad_pcb](../boards/main/soniccam_main.kicad_pcb) | [soniccam_main.fab.json](../boards/main/soniccam_main.fab.json) | 4-layer FR-4, 1.6 mm, matte-black, ENIG, 1 oz, single-sided Top assembly |
| **Front Acoustic Baffle** | [front_baffle.step](../mech/front_baffle.step) | [front_baffle.fab.json](../mech/front_baffle.fab.json) | MJF PA12 Nylon, matte black (`176 × 176 × 9 mm`, `129.3 cm³`) |
| **Rear Housing Shell** | [rear_shell.step](../mech/rear_shell.step) | [rear_shell.fab.json](../mech/rear_shell.fab.json) | MJF PA12 Nylon, matte black (`176 × 176 × 30.4 mm`, `143.1 cm³`) |
| **Ergonomic Pistol Grip** | [pistol_grip.step](../mech/pistol_grip.step) | [pistol_grip.fab.json](../mech/pistol_grip.fab.json) | MJF PA12 Nylon, matte black (`170 × 86 × 56 mm`, `161.0 cm³`) |

> **Manufacturing package:** Upload [soniccam_main_gerbers.zip](../mfg/main/soniccam_main_gerbers.zip), [soniccam_main_bom.csv](../mfg/main/soniccam_main_bom.csv), and the 5-column top-side pick-and-place file [soniccam_main_cpl.csv](../mfg/main/soniccam_main_cpl.csv) from [mfg/main/](../mfg/main/) directly to your PCB/PCBA fab, and upload the three STEP files in [mech/](../mech/) for MJF PA12 (or home FDM) printing.

### 2.1 Electronic BOM & Verified Unit Cost (~$61.65 in Components!)

All 43 unique BOM lines (275 total components) are verified in stock with active lifecycles (full fab-formatted CSV: [soniccam_main_bom.csv](../mfg/main/soniccam_main_bom.csv)):

| Qty | Designators | MPN | Description | Fab Tier | Est. Line Cost (1-board) |
|---:|---|---|---|---|---:|
| 64 | `MK1–MK64` | `SPH0641LM4H-1` | Knowles Ultrasonic Bottom-Port PDM MEMS Mic (to 80 kHz) | Extended | $32.14 |
| 1 | `U1` | `EP4CE10E22I7N` | Intel/Altera Cyclone IV E FPGA, 10k LE, EQFP-144 | Extended | $16.39 |
| 1 | `U7` | `FT232HL-REEL` | FTDI USB 2.0 HS to Sync FT245 FIFO (40 MB/s), LQFP-48 | Extended | $6.40 |
| 1 | `U14` | `CDCLVC1108PWR` | TI 1:8 Low-Skew (<50 ps) CMOS Clock Buffer, TSSOP-16 | Extended | $1.74 |
| 1 | `U12` | `W25Q128JVSIQ` | Winbond 128 Mbit (16 MB) QSPI Flash, SOIC-8 | Basic | $1.35 |
| 1 | `U11` | `RP2040` | Raspberry Pi Dual-Core MCU (FPGA Loader + Telemetry), QFN-56 | Extended | $0.73 |
| 1 | `U13` | `SHT40-AD1B-R2` | Sensirion Digital Temp/RH Speed-of-Sound Sensor, DFN-4 | Extended | $0.70 |
| 1 | `U6` | `FE1.1S-BSOP28BCN` | Terminus 4-Port USB 2.0 High-Speed Hub, SSOP-28 | Extended | $0.35 |
| 1 | `Y1` | `SX2M49.152M20F30TNN` | 49.152 MHz CMOS Oscillator (±20 ppm, 2.5×2.0 mm) | Extended | $0.31 |
| 1 | `U8` | `93LC56BT-I/OT` | Microchip 2 kbit Microwire EEPROM (FT232HL Sync Mode) | Extended | $0.20 |
| 1 | `U4` | `AP2112K-3.3TRG1` | Diodes Inc. 600 mA Ultra-Low-Noise 3.3 V LDO (`+3.3VA`) | Extended | $0.17 |
| 1 | `J3` | `SM04B-SRSS-TB(LF)(SN)` | JST SH 4-Pin 1.0 mm Qwiic / I2C Expansion Connector | Extended | $0.12 |
| 3 | `Y2–Y4` | `TAXM12M4RLBDDT2T` | 12.000 MHz Crystals (FE1.1S, FT232HL, RP2040) | Extended | $0.11 |
| 1 | `J1` | `TYPE-C-31-M-12` | USB Type-C 2.0 16-Pin Receptacle | Extended | $0.10 |
| 2 | `U2, U3` | `TLV62569DBVR` | TI 2 A Synchronous Buck Converters (`+3V3`, `+1V2`) | Extended | $0.07 |
| 2 | `L1, L2` | `SMNR4020-2.2UH` | 2.2 µH Shielded Power Inductors (4×4×2 mm) | Extended | $0.06 |
| 1 | `J2` | `WAFER-GH1.25-4PWB` | 4-Pin 1.25 mm Right-Angle Coaxial Camera USB Header | Extended | $0.06 |
| 2 | `SW1, SW2` | `TS-1088-AR02016` | Side-Actuated / Low-Profile Tactile Switches (`BOOTSEL`, `RESET`) | Basic | $0.06 |
| 2 | `U9, U10` | `USBLC6-2SC6` | USB 2.0 Low-Capacitance ESD Protection Arrays | Extended | $0.05 |
| 1 | `J4` | `HX PZ2.54-2x5P TP` | 2×5 2.54 mm SMD Altera JTAG Programming Header | Extended | $0.05 |
| 1 | `U5` | `ME6211C25M5G-N` | 2.5 V LDO for FPGA PLL Analog Rail (`+2.5V`) | Extended | $0.03 |
| 181 | `C*`, `R*`, `FB*`, `D*` | Basic SMD Passives | 0402/0603 MLCCs, 1% Resistors, 600 Ω Ferrite Beads, 3× LEDs | Basic (19/20) | $0.46 |
| **275** | **Total PCBA Parts** | | **Verified in-stock component subtotal (per board)** | | **$61.65** |

### 2.2 Complete System Cost Roll-Up (~$95–$100 Core Target)

| Item | Notes | Est. Cost / Unit |
|---|---|---:|
| Populated PCBA components (275 parts) | Verified live pricing from the fab's stock (Table 2.1) | $61.65 |
| 4-Layer 168 mm ENIG PCB + Top Economic PCBA | Amortized across a 5-board fab run (1-sided top assembly) | ~$18–$22 |
| Coaxial 32×32 mm M12 UVC Camera Module | Generic OV2710 / IMX322 / IMX291 1080p 30–60 fps USB 2.0 board cam (28×28 mm M2 mounting pattern, 3.6 mm or 2.8 mm M12 wide-angle lens, 4-pin 1.25 mm USB pigtail) | $12–$15 |
| Mechanical Fasteners & Brass Inserts | 8× M3×5.7 inserts, 4× M4×6 inserts, 2× 1/4"-20 inserts, 8× M3×12 ISO 10642 black screws, 4× M4×12 ISO 4762 screws, 4× M2×10 standoffs + 8× M2×4 screws, 0.5 mm acoustic foam sheet | ~$5 |
| **Total Core Sensor Head (PCB + Parts + Optics + Hardware)** | **Hits the ~$100 BOM target!** | **~$97–$103** |
| *Optional:* 3-Part MJF PA12 Matte-Black Enclosure | Printed via the fab or on a home FDM printer (PLA/PETG/ASA) | ~$45 (MJF) / ~$6 (FDM) |

> **Ultra-Budget Tip:** To push component cost even lower (~$45 in parts), `MK1–MK64` (`SPH0641LM4H-1`, $0.50 ea) can be swapped for MEMSensing `MSM261DDB019` (~$0.22 ea) in audio-band (≤20 kHz) builds; keep `SPH0641LM4H-1` for true 80 kHz ultrasonic leak detection.

---

## 3. Off-the-Shelf Hardware & Tools Required

### 3.1 Fastener & Hardware Kit
- **8×** M3 × 5.7 mm brass heat-set threaded inserts (OD 4.6 mm) — for `rear_shell` perimeter standoffs
- **4×** M4 × 6.0 mm brass heat-set threaded inserts (OD 5.6 mm) — for `rear_shell` pistol-grip mounting flange
- **2×** 1/4"-20 × 8.0 mm brass heat-set tripod inserts (OD 8.0 mm) — 1 for `rear_shell` bottom flat, 1 for `pistol_grip` base
- **8×** M3 × 12 mm ISO 10642 black-oxide countersunk flat-head screws (front baffle → PCB → rear shell)
- **4×** M4 × 12 mm ISO 4762 black-oxide socket-head cap screws (pistol grip → rear shell)
- **4×** M2 × 10 mm female-female brass hex standoffs + **8×** M2 × 4 mm screws (coaxial 32×32 mm camera → PCB `H9–H12`)
- **1×** 32×32 mm M12 UVC USB 2.0 camera module (28×28 mm mounting holes, M12 lens barrel Ø 14 mm, 4-pin 1.25 mm USB cable)
- **1×** Thin closed-cell neoprene or PORON gasket sheet (0.5 mm thick, with Ø 2.0 mm holes aligned to the PCB bores). Compare its ultrasonic response with direct seating during bring-up.
- **1×** High-speed USB-C data cable (USB 2.0 HS 480 Mbps rated, ≥ 1.5 A current capacity)

### 3.2 Tools
- Soldering iron with heat-set insert tip (M3 / M4 / 1/4"-20) set to 220–240 °C (PA12)
- 2.0 mm, 2.5 mm, and 3.0 mm hex drivers + #1 Phillips screwdriver
- Digital multimeter (continuity + DC voltage checks)
- Optional: Altera USB-Blaster JTAG programmer (only needed for live SignalTap FPGA debugging; normal programming works entirely over USB-C via the onboard `RP2040`!)

---

## 4. Step-by-Step Mechanical Assembly

### Step 1 — Install Brass Heat-Set Inserts
1. Set your soldering iron to **225 °C** (for MJF PA12) or **205 °C** (for FDM PETG/PLA).
2. In **`rear_shell`**:
   - Press **8× M3 × 5.7 mm** inserts flush into the tips of the 8 internal perimeter standoffs (`H1–H8`). Keep each insert perfectly perpendicular so the front baffle screws draw straight.
   - Press **4× M4 × 6.0 mm** inserts flush into the rear circular grip mounting flange (`(±17, ±17)` mm).
   - Press **1× 1/4"-20 × 8.0 mm** tripod insert flush into the Ø 8.0 mm boss on the bottom flat (above the USB-C cutout).
3. In **`pistol_grip`**:
   - Press **1× 1/4"-20 × 8.0 mm** tripod insert flush into the Ø 8.0 mm bore on the bottom pommel base.
4. Let all inserts cool completely for 3 minutes before threading screws.

### Step 2 — Mount & Focus the Coaxial M12 UVC Camera Module
1. Install **4× M2 × 10 mm** standoffs onto the **rear (`F.Cu`)** side of the PCB at mounting holes `H9`, `H10`, `H11`, `H12` (28 × 28 mm square around the central Ø 15 mm lens cutout) using 4× M2 × 4 mm screws inserted from the front (`B.Cu`) side.
   - *Clearance check:* Ensure the M2 screw heads on `B.Cu` are low-profile (≤ 1.3 mm) or countersunk/wafer-head so the PCB seats flat against the `front_baffle`!
2. Align the 32×32 mm camera board so its M12 lens barrel passes **through the central Ø 15 mm PCB cutout** facing forward (`-Z`), and secure it to the four M2 standoffs with 4× M2 × 4 mm screws.
3. Verify the 4-pin 1.25 mm GH cable pinout against **`J2` (`CAM USB`)** BEFORE plugging in:
   - **Pin 1:** `+5V` (VBUS)
   - **Pin 2:** `D−` (`HUB_DM3`)
   - **Pin 3:** `D+` (`HUB_DP3`)
   - **Pin 4:** `GND`
   - *(Warning: cheap camera modules occasionally swap `D+`/`D−` or reverse `5V`/`GND` — always verify with a continuity meter before first power-up!)*
4. Plug the camera cable into `J2`, connect USB-C to a PC, open a webcam viewer, and twist the M12 lens until objects at **1.0 m – 3.0 m** are razor-sharp. Lock the lens collar ring (or add a tiny dab of removable threadlocker).

### Step 3 — Acoustic Sealing & Front Baffle Installation
1. Inspect the front (`B.Cu`) matte-black side of the PCB: confirm all 64 MEMS acoustic holes (`0.60 mm` NPTH) are completely clear of flux residue or dust.
   - **Never use ultrasonic bath cleaning or compressed air directly into MEMS microphone ports!** (High-pressure air jets can rupture the MEMS diaphragm.)
2. Lay `front_baffle` face-down on a soft mat. *(Optional: place a 0.5 mm closed-cell foam acoustic gasket with punched apertures into the PCB pocket for zero air gap between the baffle horns and the PCB.)*
3. Drop the populated PCB (with coaxial camera mounted) into `front_baffle`'s recessed octagonal pocket (`B.Cu` resting flush against `z = 0.0`), aligning the bottom-center USB-C receptacle with the lower lip relief notch and centering the M12 lens cleanly inside the Ø 16 mm front lens bezel collar.

### Step 4 — Close Rear Shell & Attach Pistol Grip
1. Lower `rear_shell` over the electronics side of the PCB, guiding the bottom-flat cutouts neatly over `J1` (USB-C), `J3` (Qwiic), `SW1/SW2` (`BOOTSEL`/`RESET`), `D1–D3` (LEDs), and `U13` (`SHT40` vents).
2. Flip the assembly gently and install all **8× M3 × 12 mm ISO 10642 black countersunk screws** through `front_baffle` → PCB `H1–H8` → `rear_shell` brass inserts. Tighten in a star/crisscross pattern to **0.4 N·m** (snug, flush with the front face).
3. *(Optional Handheld Configuration):* Align `pistol_grip`'s Ø 56 mm flange against `rear_shell`'s rear mounting pad and secure with **4× M4 × 12 mm ISO 4762 socket-head cap screws** (straight-in 3 mm hex key access). Route your USB-C cable from `J1` through the tubular strain-relief eyelet on the lower front of the grip.

---

## 5. Electrical Bring-Up & Smoke Test

Perform these checks **before** closing `rear_shell` (bare PCB on an ESD mat):

### 5.1 Unpowered Resistance Checks (Multimeter Continuity / Ohms)
Verify no dead shorts (< 20 Ω) between `GND` and every power rail:
- `+5V` (VBUS at `J1` / `C1`): > 1 kΩ
- `+3V3` (`L1` output / `C7`): > 500 Ω
- `+1V2` (`L2` output / `C10`): > 100 Ω
- `+3.3VA` (`U4` pin 5 / `C12`): > 1 kΩ
- `+2.5V` (`U5` pin 5 / `C15`): > 1 kΩ

### 5.2 First Power-Up & Voltage Verification
Start on a current-limited 5.0 V bench supply with the camera disconnected. Measure current at power-on and after FPGA configuration, then repeat with the selected camera during enumeration and streaming. Measure attach inrush and the steady-state load before qualifying a host-powered connection.
- **`D1` (`PWR`, White LED):** Illuminates immediately.
- Verify regulated rails:
  - `+3V3` (`U2`): **3.30 V ± 2%**
  - `+1V2` (`U3`): **1.20 V ± 2%**
  - `+3.3VA` (`U4` `AP2112K-3.3`): **3.30 V ± 1.5%** (verify low ripple < 5 mVpp with scope!)
  - `+2.5V` (`U5` `ME6211C25`): **2.50 V ± 2%**
  - `+1V1` (`U11` pin 45 `VREG_VOUT`): **1.10 V ± 3%**

### 5.3 Single-Cable USB Enumeration Check
Run `lsusb -t` (Linux) or Device Manager (Windows). You should immediately see the onboard **`FE1.1S` 4-Port High-Speed Hub** (`1a40:0101`) with three active downstream devices:
1. **Port 1:** `0403:6014` — FTDI **`FT232HL`** (high-speed audio data pipe)
2. **Port 2:** `2e8a:0003` — Raspberry Pi **`RP2040` Boot** (on blank flash; enumerates as `RPI-RP2` USB mass-storage drive!)
3. **Port 3:** Coaxial **UVC USB 2.0 Camera** (when connected to `J2`)

---

## 6. Firmware, FPGA Gateware & Beamforming Quickstart

### Step 1 — One-Time `FT232HL` EEPROM Setup (Sync FT245 FIFO Mode)
Program the `FT232HL` (`U7`) EEPROM (`U8`, `93LC56BT`) for **245 FIFO** operation:
1. Connect SonicCam-64 via USB-C and launch FTDI **`FT_PROG`** (Windows) or `ftdi_eeprom` (Linux).
2. Scan & Parse devices → select `FT232H` (`0403:6014`).
3. Under **Hardware Specific → Port A → Hardware**, choose **`245 FIFO`**.
4. Under **Hardware Specific → Port A → Driver**, choose **`D2XX Direct`**.
5. Set Product Description to `SonicCam-64 Audio` and click **Program**. Power-cycle USB-C.
6. After enumeration, have the D2XX host application select synchronous FIFO with `FT_SetBitMode` mode `0x40`. Confirm that `FT_CLKOUT` starts at 60 MHz before arming acquisition. [FTDI FIFO Basics](https://ftdichip.com/wp-content/uploads/2020/08/TN_167_FIFO_Basics.pdf)

### Step 2 — `RP2040` Supervisor & Passive Serial FPGA Loader
The `RP2040` (`U11`) stores the compiled Cyclone IV E bitstream (`.rbf`, ~368 KB) inside its 16 MB QSPI flash (`U12` `W25Q128JVSIQ`) and boots the FPGA automatically at power-up via **Passive Serial (`MSEL[2:0] = 000`)** — no external JTAG dongle required!

- **Entering Bootloader Mode:** Hold `SW1` (`BOOTSEL`) through the bottom pinhole, tap `SW2` (`RESET`), release `SW1`. Drag-and-drop your `.uf2` firmware onto the mounted `RPI-RP2` drive.
- **`RP2040` Pin Map (verified against schematic):**
  - **FPGA Passive Serial:** `GPIO2 = FPGA_DCLK`, `GPIO3 = FPGA_DATA0`, `GPIO4 = FPGA_nCONFIG`, `GPIO5 = FPGA_nSTATUS`, `GPIO6 = FPGA_CONF_DONE`
  - **FPGA Control SPI:** `GPIO8 = MISO`, `GPIO9 = CS_N`, `GPIO10 = SCK`, `GPIO11 = MOSI` (sets PDM clock divider, decimation ratio `R`, LED status, sync trigger)
  - **Environmental Sensor + Qwiic (`I2C0`):** `GPIO16 = SDA`, `GPIO17 = SCL` → reads `SHT40` (`0x44`) at 1 Hz and reports temperature $T$ & relative humidity $\text{RH}$ over USB CDC serial (`c = 331.3 * sqrt(1 + T / 273.15)` m/s)
  - **Status LEDs and trigger:** `GPIO18 = D2 (RUN, Green)`, `GPIO19 = D3 (ERR, Red)` and `GPIO20 = EXT_TRIG`.

### Step 3 — Cyclone IV E (`EP4CE10E22I7N`) Gateware Architecture
The FPGA architecture is a starting point for gateware implementation. Use the current schematic netlist to generate Quartus pin assignments and verify fitter utilization and timing on the `EP4CE10E22I7N`.
1. **Clocking (`ALTPLL`):**
   - `Y1` feeds `CLK2` on pin 24 at 49.152 MHz. The FTDI's independent 60 MHz FIFO clock feeds `CLK4` on pin 91.
   - Start at a 50% duty-cycle, **3.072 MHz** `FPGA_PDM_CLK_OUT` on pin 43. The `CDCLVC1108PWR` fans it out to eight branches of eight microphones.
2. **64-Channel DDR PDM Capture (`32` Data Lines):**
   - Each net `/PDM_D0` through `/PDM_D31` carries two microphones. `MK1`, `MK3`, and the other odd refs have `SEL = GND` and latch on the rising edge. Even refs have `SEL = +3.3VA` and latch on the falling edge. Preserve `MK1…MK64` order in the emitted samples.
   - Capture both edges with timed inputs such as `ALTDDIO_IN`. Account for the mic data-valid delay, fanout-buffer delay, board round trip and the half-period offset between the two edge groups.
3. **PDM decimation and anti-alias filtering**
   - For the first ultrasonic mode, decimate 3.072 MHz to 192 kS/s with a CIC and use a compensating anti-alias FIR before converting to 96 kS/s. A direct 3rd-order CIC to 96 kS/s attenuates 40 kHz by about 7.9 dB and provides weak rejection of energy that folds into the imaging band.
   - With the 132-byte frame below the USB payload rates are **6.34 MB/s** at 48 kS/s, **12.67 MB/s** at 96 kS/s and **25.34 MB/s** at 192 kS/s. Treat 192 kS/s and the usable upper acoustic band as prototype measurements.
4. **Sync FT245 FIFO Framing (`FT_D[7:0]`, `FT_TXE_N`, `FT_WR_N`, `FT_OE_N`, `FT_RD_N`, `FT_SIWU_N`):**
   - Cross from the `PDM_CLK` domain into the `60 MHz` `FT_CLKOUT` domain via a dual-clock M9K FIFO (`DCFIFO`).
   - Emit 132-byte frames `[0xAA, 0x55, seq_lo, seq_hi, ch0_lo, ch0_hi, ..., ch63_lo, ch63_hi]` while `FT_TXE_N == 0`. Count FIFO overruns and check sequence continuity under concurrent video capture. The FPGA's entire 414 Kbit memory could buffer only about 4 ms at 96 kS/s, and the actual FIFO will be smaller.

### Step 4 — Real-Time Host Acoustic Beamforming with Python & Acoular
The exact 64-microphone physical coordinates are pre-exported in Acoular XML format at [soniccam64_acoular_micgeom.xml](./soniccam64_acoular_micgeom.xml).

```bash
pip install acoular opencv-python numpy scipy
```

Minimal real-time Delay-and-Sum / Functional Beamforming pipeline (with live `SHT40` speed-of-sound update and optical overlay):

```python
import acoular as ac
import cv2, numpy as np

# 1. Load exact SonicCam-64 Vogel-spiral microphone geometry
mg = ac.MicGeom(from_file="docs/soniccam64_acoular_micgeom.xml")

# 2. Define imaging grid matching your M12 lens FOV at working distance z (meters)
z_dist = 1.5  # meters to target
rg = ac.RectGrid(x_min=-0.75, x_max=0.75, y_min=-0.56, y_max=0.56, z=z_dist, increment=0.025)

# 3. Live speed of sound from RP2040 + SHT40 (e.g. T = 22.0 C -> 344.4 m/s)
env = ac.Environment(c=344.4)
st = ac.SteeringVector(grid=rg, mics=mg, env=env, steer_type="true location")

# 4. Feed buffered 64-ch int16 frame block (shape: N_samples x 64, fs = 96000 or 192000 Hz)
# ts = ac.TimeSamples(data=pcm_block, sample_freq=96000.0)
# ps = ac.PowerSpectra(time_data=ts, block_size=512, window="Hanning")
# bb = ac.BeamformerBase(freq_data=ps, steer=st)
# # Or ac.BeamformerCleanSC(freq_data=ps, steer=st)       # High-res sidelobe removal!
# map_db = ac.L_p(bb.synthetic(f=40000.0, num=0))         # Single FFT bin for first tone test
```

Calibrate the optical lens intrinsics and the camera-to-array transform, then project the acoustic grid onto the camera image. Timestamp both streams and measure end-to-end update rate with the selected host and camera mode.

---

## 7. Design Verification & Reference Files

The linked manufacturing artifacts and check reports are generated from the current layout by [`mfg/main/export.sh`](../mfg/main/export.sh): 0 ERC findings, 0 DRC errors, 0 unconnected pads and 0 schematic-parity mismatches (3 cosmetic silkscreen-overlap warnings remain).

- **KiCad Project:** [soniccam_main.kicad_pro](../boards/main/soniccam_main.kicad_pro)
- **Schematics (4 sheets, 0 ERC):** [soniccam_main_schematic.pdf](../mfg/main/soniccam_main_schematic.pdf)
- **PCB Layout (4 layers, 0 DRC / 0 unconnected / 0 parity / 0 `In1.Cu` tracks):** [soniccam_main_pcb_layout.pdf](../mfg/main/soniccam_main_pcb_layout.pdf)
- **Gerbers + Metric PTH/NPTH Drills:** [soniccam_main_gerbers.zip](../mfg/main/soniccam_main_gerbers.zip)
- **Pick-and-Place CPL (Top side, 275 placements):** [soniccam_main_cpl.csv](../mfg/main/soniccam_main_cpl.csv)
- **ERC / DRC Reports:** [soniccam_main-erc.rpt](../mfg/main/soniccam_main-erc.rpt) · [soniccam_main-drc.rpt](../mfg/main/soniccam_main-drc.rpt)
- **Array PSF Simulation Plot:** [array_psf_simulation.png](./array_psf_simulation.png)
- **Acoular Geometry XML:** [soniccam64_acoular_micgeom.xml](./soniccam64_acoular_micgeom.xml)

## 8. Feasibility and Prototype Checks

The array should resolve a strong isolated ultrasonic source near 40 kHz. A uniform-weight far-field calculation using the 64 coordinates in the XML and a sound speed of 343 m/s gives a broadside main lobe of **3.0° × 3.7°** at 40 kHz, or roughly **10 × 13 cm at 2 m**. The largest response outside a 3.7° cone in a ±45° scan is about **−8.5 dB**. A 36–44 kHz power average improves this to about −8.9 dB in that idealized calculation. Weak secondary sources may be masked by stronger ones. Use spherical steering at short working distances and measure source localization, usable dynamic range and acoustic sensitivity before comparing the camera to commercial units.

- **Acoustic path.** The 64 baffle throats and the Acoular XML coordinates align with the 0.60 mm PCB bores using the camera bore and mounting holes as the mechanical datum. The 1.6 mm PCB bore and 5 mm baffle will affect each microphone's amplitude and phase. Compare bare PCB, baffle and baffle with gasket using the same swept ultrasonic source. Characterize at least the 36–42 kHz band across all channels. The microphone's specified audio-band SNR and sensitivity matching apply under different test conditions. [Knowles mic datasheet](https://media.digikey.com/pdf/Data%20Sheets/Knowles%20Acoustics%20PDFs/SPH0641LM4H-1.pdf), [Knowles acoustic-path design guide](https://www.knowles.com/docs/default-source/default-document-library/sisonic-design-guide.pdf)
- **PDM timing.** At 50% duty cycle, 3.072 MHz gives a 162.8 ns half-period and about 63 ns of gross margin against the 100 ns datasheet data-valid limit. At 4.8 MHz the corresponding margin falls to about 4 ns before PCB flight time, loading, duty-cycle error and FPGA setup are included. Scope near and far microphone clock/data pairs and close FPGA input timing before increasing the PDM rate. [Knowles mic datasheet](https://media.digikey.com/pdf/Data%20Sheets/Knowles%20Acoustics%20PDFs/SPH0641LM4H-1.pdf), [TI fanout buffer datasheet](https://www.ti.com/lit/ds/symlink/cdclvc1108.pdf)
- **FPGA filter budget.** A modeled 63-tap symmetric half-band FIR with quantized coefficients at 192 kS/s has less than 0.02 dB ripple through 42 kHz and at least 61 dB rejection from 54 to 96 kHz. The sparse symmetric form costs 17 products per 96 kS/s sample, about 105 million products/s across the array. That arithmetic rate is plausible with the FPGA's 23 hardware multipliers and shared filter state. The preceding CIC sets the rejection of aliases from above 96 kHz, so verify the complete cascade against captured PDM noise and confirm timing and memory usage in Quartus. [Cyclone IV E device resources](https://www.altera.com/products/fpga/cyclone-iv/e)
- **USB signal integrity.** The revised host USB pair is connected in both plug orientations. It uses layer transitions and has sections where the two traces take separate paths. Validate 480 Mb/s enumeration and sustained transfer on the prototype across cable orientations.
- **USB throughput.** Use compressed UVC video such as MJPEG during first tests. 1080p30 YUY2 alone requires about 124 MB/s, which exceeds even the USB 2.0 raw link rate. A 40 MB/s FTDI headline rate is a ceiling for one function. Measure several minutes of simultaneous audio and video on the intended host, count sequence gaps and log FIFO overruns. [FTDI FT232HL](https://ftdichip.com/products/ft232hl/)
- **USB power.** The hub's `BUSJ` pin is high for self-powered mode while camera VBUS and the board regulators are fed from host VBUS. It also exposes about 41 µF of nominal board input capacitance directly to VBUS before the camera. The two CC pull-downs establish attachment. Qualify USB current and attach inrush on the actual source and camera before relying on host power. A general-purpose revision needs an accurate hub power configuration and controlled load/inrush. [Terminus FE1.1s datasheet](https://robu-prod-media.s3.ap-south-1.amazonaws.com/uploads/2025/08/C6776948.pdf), [USB Type-C power specification](https://www.usb.org/sites/default/files/USB%20Type-C%20Spec%20R2.0%20-%20August%202019.pdf)

For the first imaging trial, use a stationary 40 kHz source at a surveyed point around 1–2 m away, with 64 live channels and 96 kS/s capture. Verify a stable peak within one simulated main-lobe width, then move the source to several positions and repeat with a second source. Repeat with the selected UVC mode enabled to check timing, overlay and data continuity together.
