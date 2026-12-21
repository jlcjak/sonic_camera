# SonicCam-64

Made with <a href="https://github.com/BackplaneWorks/Backplane"><img src="https://raw.githubusercontent.com/BackplaneWorks/Backplane/b25d653ed177773ffa354bd727b68f56671b9385/assets/icon/backplane-128.png" width="22" height="22" align="absmiddle" alt=""> <strong>Backplane</strong></a>

**An open-hardware, single-cable USB-C 64-channel ultrasonic acoustic camera — ~$100 core BOM, running live on Linux and Android.**

Sixty-four ultrasonic MEMS microphones arranged in a 146 mm Vogel spiral around a coaxial optical camera capture synchronous 96 kS/s audio through a Cyclone IV E FPGA (`EP4CE10`) and stream raw 64-channel PCM (`12.7 MB/s`) + live video over a single USB-C cable.

**[Assembly & Bring-Up Guide](docs/ASSEMBLY_AND_BRINGUP.md)** · **[Hardware Specs](#specifications)** · **[Software (PC & Android)](#software-pc--android)** · **[Manufacturing Files](mfg/main/)** · **[CAD Enclosures](mech/)**

---

## Live Hardware Demo

Recorded directly on an Android phone plugged into SonicCam-64 via USB-C OTG (real-time native C11 Functional Beamforming + coaxial 720p UVC camera + live 0–48 kHz spectrum):

![SonicCam-64 live 64-channel acoustic camera demo tracking a meowing cat on Android](docs/renders/soniccam_live_cat_demo.gif)

**[Watch / Download Full 720p Clip with Audio (`soniccam_live_cat_demo.mp4`, 11 s)](https://github.com/jlcjak/sonic_camera/raw/main/docs/renders/soniccam_live_cat_demo.mp4)**

### Built Hardware (Assembled Prototype in 3D-Printed FDM Case)

| Front — 64-Mic Matte-Black Acoustic Face & Coaxial M12 Lens | Rear — Slim 3-Part FDM Enclosure, Grip & Single USB-C Cable |
|---|---|
| ![Assembled SonicCam-64 front acoustic face and coaxial M12 lens](docs/renders/soniccam_assembled_front_real.jpg) | ![Assembled SonicCam-64 rear 3D-printed FDM enclosure and grip](docs/renders/soniccam_assembled_back_real.jpg) |

> **Verified on real hardware:** 64/64 microphones live (`0.92–0.99` low-frequency phase coherence), `12.71 MB/s` sustained 96 kS/s Sync FT245 FIFO streaming with `0` sequence gaps and `0` FIFO overruns, live `SHT40` speed-of-sound compensation, and simultaneous 720p UVC video over one USB-C cable.

---

## Why Build This?

Commercial 64-channel ultrasonic acoustic cameras (such as the Fluke ii900, HIKMICRO AI56, and Sorama CAM64) cost **$4,000 – $12,000+** and typically lock down raw microphone streams. SonicCam-64 puts the same core 64-MEMS ultrasonic array physics on a single-sided 4-layer PCB with ~$62 in electronic parts (~$100 core BOM with PCB & camera), and gives you **full uncompressed 64-channel `96 kS/s` data access** plus ready-to-run PC and Android apps.

---

## Specifications

| Feature | Specification |
|---|---|
| **Microphone Array** | 64× Knowles `SPH0641LM4H-1` bottom-port ultrasonic PDM MEMS mics in a 146.2 mm Vogel spiral |
| **Bandwidth & Sample Rate** | ~0.1 – 48 kHz (`3.072 MHz` PDM clock → `96 kS/s` or `48 kS/s` synchronous 64-ch PCM) |
| **Angular Resolution** | ~12° @ 10 kHz · ~6° @ 20 kHz · **~3.0° × 3.7° @ 40 kHz** (compressed-air/vacuum leak sweet spot) |
| **FPGA** | Intel/Altera Cyclone IV E `EP4CE10E22I7N` (64-ch DDR PDM capture, 4-lane TDM 3rd-order CIC, 16 KB async FIFO) |
| **Supervisor & Calibration** | `RP2040` (auto-loads FPGA bitstream over 8 MHz PIO Passive Serial on boot) + `SHT40` live temp/RH speed-of-sound sensor |
| **Single-Cable USB-C** | Onboard `FE1.1S` USB 2.0 HS hub combining `FT232HL` (60 MHz Sync FT245 FIFO), `RP2040` CDC, and coaxial M12 UVC camera (`J2`) |
| **PCB** | 168 mm octagonal 4-layer FR-4, 1.6 mm, matte-black soldermask, ENIG, single-sided top assembly, solid `In1.Cu` GND plane |
| **Core BOM Cost** | **$61.65** PCBA components (275 parts) · **~$97–$103** core sensor head (PCB + parts + UVC cam + fasteners, amortized @ qty 5) |

---

## How to Build One

Full step-by-step details, pinout tables, and bring-up commands are in **[docs/ASSEMBLY_AND_BRINGUP.md](docs/ASSEMBLY_AND_BRINGUP.md)**.

1. **Order the PCB + Top PCBA:** Upload [soniccam_main_gerbers.zip](mfg/main/soniccam_main_gerbers.zip), [soniccam_main_bom.csv](mfg/main/soniccam_main_bom.csv), and [soniccam_main_cpl.csv](mfg/main/soniccam_main_cpl.csv) (`0` ERC errors, `0` DRC errors, `0` unconnected pads).
2. **Connect the Coaxial UVC Camera (`J2`):** Use a 32×32 mm M12 USB 2.0 camera (tested with Innomaker `U20CAM-1080p-S1`, `V M P G G` pinout). Connect to `J2` (`+5V, D-, D+, GND`) using either:
   - a **custom 5-pin JST-PH 2.0 mm → 4-pin JST-GH 1.25 mm cable** (1:1 straight across, zero crossovers), **or**
   - **direct hardwiring** by desoldering both headers and soldering 4 short wires (`D+/D-` lightly twisted). See the exact pinout table in [Step 2 of the Assembly Guide](docs/ASSEMBLY_AND_BRINGUP.md#step-2--wire--mount-the-coaxial-m12-uvc-camera-module).
3. **3D-Print an Enclosure:**
   - **Fast FDM Slim Case** ([mech/fdm_case/](mech/fdm_case/)): open-front 3-part case + camera mount (`back`, `clip`, `grip`, `cam_mount`), prints on one plate with `6× M3×12` screws + `6× M3` hex nuts (no heat-set inserts).
   - **Full Enclosed Housing** ([mech/](mech/)): 3-part MJF PA12 / FDM shell (`front_baffle`, `rear_shell`, `pistol_grip`) with 64 chamfered acoustic horns and brass heat-set inserts.
4. **Flash Firmware & EEPROM:**
   - Copy MicroPython `.uf2` to `RP2040` (`RPI-RP2`), then upload `fw/rp2040/main.py` and `fpga/output_files/soniccam.rbf`. The FPGA boots automatically on every power-up.
   - Program the `FT232HL` EEPROM once with `python host/program_ft232h_eeprom.py --program` (sets 245 FIFO mode with `PWRSAV#` cleanly disabled).

---

## Software (PC & Android)

- **PC Live Web App (`host/soniccam_web.py`):** Runs `~20 fps` eigen-cleaned **Functional Beamforming** (`DAS / Sharp ν=6 / Laser ν=10`) with dual-stage **Noise Squelch** (clean silent-room video), live 0–48 kHz spectrum, coaxial UVC video overlay, and built-in Left/Right test audio in your browser at `http://127.0.0.1:8765`.
- **Android USB-OTG App (`android/`):** Standalone app (built via `./android/build_apk.sh`) that talks directly to `RP2040`, `FT232HL`, and the UVC camera (`usbdevfs` isochronous MJPEG — no root required), runs native C11 Functional Beamforming in real time, supports Portrait & Landscape + tap-to-hide UI, and records synced **H.264 MP4 + optional phone-mic AAC audio** straight to your phone's Gallery.
- **Hardware Bring-Up & Raw Capture (`host/soniccam_bringup.py`):** Automated 64-mic health check, synthetic 96 kS/s link test, and Acoular-compatible beamforming using [docs/soniccam64_acoular_micgeom.xml](docs/soniccam64_acoular_micgeom.xml).

---

## Measurements, PCB Layout & 3D Renders

| Live 64-Mic Bring-Up Diagnostics (96 kS/s) | Routed 4-Layer PCB Layout |
|---|---|
| ![Live 64-mic RMS, 0-48 kHz spectrum & beamforming diagnostics](docs/renders/bringup_live_diagnostics.png) | ![Routed 4-layer PCB: F.Cu signals and In2.Cu power islands](docs/renders/soniccam_pcb_layout.png) |

| Full MJF Enclosure Concept (Front Hero Render) | Populated 64-Mic PCB Render |
|---|---|
| ![Assembled SonicCam-64 front hero render](docs/renders/soniccam_enclosure_front_hero.png) | ![Populated 64-mic matte-black ENIG PCB hero render](docs/renders/soniccam_pcb_hero.png) |

| Front Acoustic Baffle Side Render | Simulated 64-Mic Vogel Spiral PSF |
|---|---|
| ![Front acoustic baffle side of 64-mic PCB](docs/renders/soniccam_pcb_baffle_side.png) | ![64-mic Vogel spiral Point Spread Function simulation](docs/array_psf_simulation.png) |

![SonicCam-64 exploded hardware and simulated 64-channel multi-source acoustic map](docs/renders/soniccam_showcase_clean.png)

*Product renders above show the earlier component placement and full MJF enclosure concept; the real photos at the top and [soniccam_pcb_layout.png](docs/renders/soniccam_pcb_layout.png) show the shipped Rev 1 PCB and slim FDM case.*

---

## Repository Layout

```text
boards/main/       KiCad 10 project, 4-sheet schematic, 4-layer PCB, symbols & footprints
mfg/main/          Fabrication outputs: Gerbers, BOM (275 parts), CPL, PDFs, STEP, ERC/DRC & export.sh
fpga/              Cyclone IV E Verilog gateware, SDC constraints, pin generator & compiled soniccam.rbf
fw/rp2040/         MicroPython PIO Passive Serial FPGA loader, SPI control & SHT40 telemetry
host/              FT232HL EEPROM programmer, bring-up diagnostics, OpenCV viewer & live Functional BF web UI
android/           Standalone Android USB-OTG app (native C11 DSP + direct UVC MJPEG + MP4/AAC recorder)
mech/              Full 3-part MJF/FDM housing (.sc/.step) and fast open-front FDM slim case (mech/fdm_case/)
docs/              Assembly & bring-up guide, Acoular mic geometry XML, PSF plots, photos & live demo
```

## Credits & Attribution

- Sample industrial compressor photo used as the background on the right half of `docs/renders/soniccam_showcase_clean.png`: [File:Tērvete Biogas plant in Kroņauce (40).jpg](https://commons.wikimedia.org/wiki/File:T%C4%93rvete_Biogas_plant_in_Kro%C5%86auce_(40).jpg) by **Vasyatka1**, licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0) (cropped, desaturated, and overlaid with a simulated 64-channel acoustic beamforming map).
