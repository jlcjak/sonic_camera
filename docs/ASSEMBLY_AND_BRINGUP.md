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

### Step 2 — Wire & Mount the Coaxial M12 UVC Camera Module

Most off-the-shelf 32×32 mm M12 USB 2.0 UVC camera boards (such as the **Innomaker `U20CAM-1080p-S1`**, `0c45:6366` OV2710/Microdia module tested on our prototype) ship with a **5-pin 2.0 mm JST-PH** (or 4-pin 2.0 mm) header, whereas the SonicCam-64 mainboard **`J2`** uses a compact **4-pin 1.25 mm JST-GH** (`WAFER-GH1.25-4PWB`) header.

You have **two clean options** to connect the camera to `J2`:

#### Option A — Custom Adapter Cable (No Soldering)
Order or crimp a short (~5–8 cm) **5-pin JST-PH 2.0 mm → 4-pin JST-GH 1.25 mm** USB cable (or 4-pin JST-PH → 4-pin JST-GH depending on your camera module). Both boards use the **exact same `+5V, D−, D+, GND` pin sequence**, so the 4 wires map **1:1 straight across with no crossovers** (leave the camera's 5th `G`/shield pin unconnected, or tie it to Pin 4 `GND`). Twist the `D+` and `D−` pair lightly together for clean 480 Mbps High-Speed USB.

#### Option B — Direct Hardwiring (Desoldering Both Connectors)
If you don't have a matching adapter cable handy, you can desolder the white plastic headers from both the camera module and `J2` on the mainboard and solder 4 short wires directly pad-to-pad (this is how the verified prototype was assembled):

1. **Identify the Camera Module Pinout** *(verified on Innomaker `U20CAM-1080p-S1`; always double-check silkscreen on your module)*:
   - Look at the **lens side** of the camera PCB — the white silkscreen next to the 5 through-hole connector pins reads **`V  M  P  G  G`**:
     - **`V`** = `+5V` (VBUS — closest to the corner mounting hole & power inductor on the back)
     - **`M`** = `D−` (USB Data Minus)
     - **`P`** = `D+` (USB Data Plus)
     - **`G`** = `GND`
     - **`G`** = `GND` / Shield (optional — leave unconnected or bridge to the adjacent `G` pin)
   - Holding the **back (connector) side** with the 5-pin socket at the **top-right**, pins from **TOP → BOTTOM** are `V (+5V)`, `M (D−)`, `P (D+)`, `G (GND)`, `G (GND)`.

2. **Identify the SonicCam Mainboard `J2` Pinout**:
   - Hold the mainboard looking at the **electronics side (`F.Cu`)** with **USB-C (`J1`) at the BOTTOM** (`U1` FPGA is to the left of `J2`, and `U10` ESD IC is directly below `J2`).
   - Looking at the **4 signal pads along the bottom edge of `J2`**, going **LEFT → RIGHT**:

| `J2` Pad (LEFT → RIGHT, `J1` at bottom) | SonicCam `J2` Net | Connect to Camera Pin |
|---|---|---|
| **Leftmost** (Pin 4, closest to `U1` FPGA) | **`GND`** | **`G`** (4th pin from `V`) |
| **2nd from left** (Pin 3) | **`D+`** (`USB_J2_D+`) | **`P`** (3rd pin from `V`) |
| **2nd from right** (Pin 2) | **`D−`** (`USB_J2_D−`) | **`M`** (2nd pin from `V`) |
| **Rightmost** (Pin 1, closest to right PCB edge) | **`+5V`** | **`V`** (closest to corner hole & inductor) |

   - *(Reading `J2` **RIGHT → LEFT** is literally **`+5V, D−, D+, GND`**, matching **`V, M, P, G`** straight across with zero wire crossings!)*
   - **Easy GND pad tip:** `J2`'s two large metal side mounting tabs are also connected to **`GND`**, making the left mounting tab an easy, mechanically rugged GND solder point if Pin 4 is tight.
   - **USB 2.0 HS signal integrity:** Keep the 4 wires short (a few cm) and lightly **twist `D+` and `D−` together** so 480 Mbps MJPEG video enumerates reliably alongside the `FT232HL` audio stream.
   - **Mandatory 10-second multimeter check before first power-up:** Confirm `J2` leftmost pad (`GND`) beeps to `J1` USB-C metal shield, and verify **`+5V` (`V`) is NOT shorted to `GND`**.

3. **Mount & Focus the Camera:**
   - **With the full MJF/FDM housing (`mech/`):** Install **4× M2 × 10 mm** standoffs onto the rear (`F.Cu`) side of the PCB at `H9–H12` (28 × 28 mm square around the central Ø 15 mm lens cutout) using low-profile (≤ 1.3 mm) M2 × 4 mm screws from `B.Cu`, pass the M12 lens barrel forward through the Ø 15 mm cutout, and secure the camera board to the standoffs.
   - **With the slim FDM case (`mech/fdm_case/`):** Print `mech/fdm_case/cam_mount_print.stl` (or `cam_mount.step`) to hold the 32×32 mm camera board centered behind the Ø 15 mm lens bore, keeping the front acoustic PCB face completely open.
   - Plug USB-C into a host PC, open a webcam viewer (select **MJPEG** `1280×720` or `640×480`), and twist the M12 lens until objects at **1.0 m – 3.0 m** are sharp, then lock the focus ring.

### Step 3 — Mechanical Enclosure Assembly (Two Options)

#### Option A — Fast 3-Part Open-Front FDM Slim Case (`mech/fdm_case/`)
Designed to print in a single plate (~3.7 h, ~173 g PLA/PETG, no supports, no brass heat-set inserts):
- **Printed parts:** `mech/fdm_case/back.stl` (rear vented shell), `clip.stl` (removable PCB edge clamp), `grip.stl` (detachable centered handle), and `cam_mount_print.stl` (coaxial camera mount).
- **Hardware:** `6× M3 × 12 mm` socket-head screws + `6× DIN 934 M3` hex nuts (2× for the edge clamp, 4× to lock the twin-hook handle).
- **Assembly:**
  1. Slide 4× M3 hex nuts into the rear handle lock tracks and 2× M3 hex nuts into the outboard edge-clamp pockets.
  2. Seat the PCB (`B.Cu` front acoustic face left completely open — zero acoustic waveguide distortion!) under the fixed retention lips of `back`, then fasten `clip` with 2× M3×12 screws.
  3. Hook `grip` onto the rear receivers, slide sideways to engage the hooks, and lock in place with 4× M3×12 screws.

#### Option B — Full 3-Part MJF PA12 / FDM Enclosure (`mech/`)
1. **Install brass heat-set inserts** (225 °C PA12 / 205 °C PETG): 8× M3×5.7 mm in `rear_shell` perimeter standoffs (`H1–H8`), 4× M4×6 mm in the rear grip flange, and 1/4"-20 inserts in the tripod bosses.
2. **Inspect front (`B.Cu`) mic ports:** Confirm all 64 MEMS acoustic holes (`0.60 mm` NPTH) are clear of flux or dust (**never use ultrasonic bath cleaning or compressed air directly into MEMS ports!**).
3. **Assemble:** Drop the populated PCB into `front_baffle` (optionally with a 0.5 mm closed-cell foam gasket), lower `rear_shell` over the electronics, fasten the **8× M3 × 12 mm ISO 10642** countersunk screws in a star pattern (~0.4 N·m), and attach `pistol_grip` with **4× M4 × 12 mm** socket-head cap screws.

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

## 6. Firmware, FPGA Gateware & Live Software Bring-Up

All firmware, compiled FPGA gateware, host tools, and the standalone Android USB-OTG app are included in this repository and verified on assembled hardware.

### Step 1 — Flash `RP2040` Supervisor & FPGA Bitstream (`soniccam.rbf`)
The `RP2040` (`U11`) stores the compiled Cyclone IV E bitstream ([fpga/output_files/soniccam.rbf](../fpga/output_files/soniccam.rbf), `368 KB`) in its 16 MB QSPI flash (`U12`) and boots the FPGA automatically on every power-up via **8 MHz PIO Passive Serial (`MSEL[2:0] = 000`)** — no external JTAG programmer needed!

1. **Flash MicroPython:** On a blank board, `RP2040` enumerates automatically as a `RPI-RP2` USB drive (or hold `SW1` `BOOTSEL`, tap `SW2` `RESET`, release `SW1`). Copy the official RP2040 MicroPython `.uf2` (`RPI_PICO-*.uf2`) onto `RPI-RP2`.
2. **Upload supervisor & FPGA bitstream:**
   ```bash
   mpremote connect /dev/ttyACM0 fs cp fw/rp2040/main.py :main.py
   mpremote connect /dev/ttyACM0 fs cp fpga/output_files/soniccam.rbf :soniccam.rbf
   mpremote connect /dev/ttyACM0 exec "import main, json; print(json.dumps(main.load_fpga())); print(json.dumps(main.get_status()))"
   ```
   - Green LED (`D2`) lights solid when `CONF_DONE = true` and FPGA SPI magic `0x5C64` responds.
   - Verify `"alive_count": 64` (`0xFFFFFFFFFFFFFFFF`) and live `SHT40` temperature/humidity/speed of sound!
- **`RP2040` Pin Map (verified against schematic):**
  - **FPGA Passive Serial:** `GPIO2 = FPGA_DCLK`, `GPIO3 = FPGA_DATA0`, `GPIO4 = FPGA_nCONFIG`, `GPIO5 = FPGA_nSTATUS`, `GPIO6 = FPGA_CONF_DONE`
  - **FPGA Control SPI:** `GPIO8 = MISO`, `GPIO9 = CS_N`, `GPIO10 = SCK`, `GPIO11 = MOSI`
  - **FT232H & Clock Control:** `GPIO12 = FT_RESET_N` (active-LOW), `GPIO13 = CLK_BUF_EN` (active-HIGH)
  - **Environmental Sensor + Qwiic (`I2C0`):** `GPIO16 = SDA`, `GPIO17 = SCL` (`SHT40` at `0x44`)
  - **Status LEDs & Trigger:** `GPIO18 = D2 (Green)`, `GPIO19 = D3 (Red)`, `GPIO20 = EXT_TRIG`

### Step 2 — One-Time `FT232HL` EEPROM Setup (Sync FT245 FIFO Mode)
Program `U8` (`93LC56BT`) for **245 FIFO + D2XX** operation using the included zero-initialized programmer:

> **Important:** On this PCB, `FT232HL` pin `ACBUS7` (`PWRSAV#`) is unconnected. Byte `0x01` in the EEPROM **must be `0x00`** (`PWRSAV#` disabled), and unconfigured bytes **must be zeroed** (do **not** use `pyftdi`'s `FtdiEeprom.initialize()` directly on a blank `0xFF` EEPROM, as it leaves `0x01=0xFF` and `0x0A=0xFF`!). Use [host/program_ft232h_eeprom.py](../host/program_ft232h_eeprom.py), which writes a clean, byte-verified 256-byte image:

```bash
python host/program_ft232h_eeprom.py --program
mpremote connect /dev/ttyACM0 exec "import main; print(main.ft_reset())"
```
Confirm `lsusb -v -d 0403:6014` now enumerates as `SonicCam / SonicCam-64 Audio` with Bulk endpoints (`EP 0x81 IN`, `EP 0x02 OUT`).

### Step 3 — End-to-End Hardware Verification & Live Acoustic Camera (PC & Android)

1. **Linux USB permissions** (so non-root users can open `FT232HL` and `RP2040`):
   ```bash
   echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="0403", ATTR{idProduct}=="6014", MODE="0666", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/65-soniccam.rules
   echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="2e8a", MODE="0666", TAG+="uaccess"' | sudo tee -a /etc/udev/rules.d/65-soniccam.rules
   sudo udevadm control --reload-rules && sudo udevadm trigger
   ```
2. **Run automated bring-up check** (verifies `60,000 kHz` `FT_CLKOUT`, bit-exact `96 kS/s` synthetic link test at `12.7 MB/s`, 64-mic live RMS health, spectrum & DAS plots):
   ```bash
   python host/soniccam_bringup.py --port /dev/ttyACM0 --mode 0 --gain 2
   ```
3. **Run the live PC Functional Beamforming Web UI** (streams live `1280×720` UVC MJPEG + `~20 fps` eigen-cleaned Functional Beamforming with Noise Squelch + built-in Left/Right test-tone generator at `http://127.0.0.1:8765`):
   ```bash
   python host/soniccam_web.py --camera /dev/video0 --rp-port /dev/ttyACM0
   ```
4. **Standalone Android USB-OTG App (`android/`):**
   Build the installable Android APK (`arm64-v8a` + `armeabi-v7a`, native C11 Functional Beamforming + direct `usbdevfs` UVC MJPEG + H.264/AAC MP4 recording to Gallery) with `./android/build_apk.sh` and install `android/SonicCam64.apk` on your phone. Plug SonicCam-64 in via USB-C OTG and accept the USB/Camera prompts.

### Step 4 — Cyclone IV E Gateware Details (`fpga/`)
- Source: [fpga/soniccam_top.v](../fpga/soniccam_top.v), [fpga/soniccam.sdc](../fpga/soniccam.sdc), [fpga/gen_qsf.py](../fpga/gen_qsf.py) (compiled in Quartus Prime Lite 21.1.1 with **0 timing violations**, `7,316 / 10,320` LEs `71%`, `134,720 / 423,936` M9K bits `32%`).
- `49.152 MHz` oscillator → exact `3.072 MHz` 50%-duty `FPGA_PDM_CLK_OUT` → 64-ch DDR PDM capture (`MK1..MK64` Acoular order) → 4-lane TDM 3rd-order CIC (`mode 0`: `96 kS/s`, `mode 1`: `48 kS/s`, `mode 2`: synthetic test pattern) → 16 KB dual-clock M9K FIFO (`49.152 MHz` → `60 MHz` `FT_CLKOUT`) → registered Sync FT245 FIFO transmitter (`132`-byte frames `[0xAA, 0x55, seq_lo, seq_hi, ch0..ch63]`, `12.67 MB/s` at `96 kS/s`).
- Exact Acoular mic geometry: [soniccam64_acoular_micgeom.xml](./soniccam64_acoular_micgeom.xml).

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
