# sonic_camera

**An open-hardware, single-cable USB-C 64-channel ultrasonic acoustic camera.** Sixty-four ultrasonic MEMS microphones span a 146.2 mm Vogel spiral around a coaxial M12 optical camera. A Cyclone IV E FPGA (`EP4CE10`) captures the array synchronously. The first imaging target is the 36–42 kHz band at 96 kS/s per channel, with a **~$100 core BOM target** for parts, PCB and optics.

**[Assembly & bring-up guide](docs/ASSEMBLY_AND_BRINGUP.md)** · **[KiCad project](boards/main/)** · **[CAD & STEP enclosure](mech/)** · **[Manufacturing files](mfg/main/)** · **[Acoular mic geometry](docs/soniccam64_acoular_micgeom.xml)**

![SonicCam-64 exploded hardware and simulated 64-channel multi-source acoustic map](docs/renders/soniccam_showcase_clean.png)

*Left: Blender Cycles render of the 4-part exploded assembly. Right: simulated multi-source 64-channel Vogel-spiral beamforming overlay computed from [soniccam64_acoular_micgeom.xml](docs/soniccam64_acoular_micgeom.xml) over a compressor station photo by [Vasyatka1](https://commons.wikimedia.org/wiki/File:T%C4%93rvete_Biogas_plant_in_Kro%C5%86auce_(40).jpg) (Wikimedia Commons, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0)).*

> **Status — Hardware Verified!** Assembled Rev 1 PCBs have been brought up end-to-end: Cyclone IV E gateware ([fpga/](fpga/)), RP2040 Passive Serial loader ([fw/rp2040/](fw/rp2040/)), host Functional Beamforming web app ([host/soniccam_web.py](host/soniccam_web.py)), and standalone Android USB-OTG app ([android/](android/)) are all working on real hardware (**64/64 mics live**, `12.71 MB/s` sustained 96 kS/s Sync FT245 FIFO with `0` sequence gaps/overruns, `0.92–0.99` low-frequency phase coherence across all 64 channels, and simultaneous `1280×720` coaxial UVC video + acoustic overlay on both Linux and Android). See the full [Assembly & Bring-Up Guide](docs/ASSEMBLY_AND_BRINGUP.md).

## Specifications

| | |
|---|---|
| **Microphone array** | 64× Knowles `SPH0641LM4H-1` bottom-port PDM MEMS mics with characterized free-field response into ultrasound |
| **Array geometry** | 168 mm octagonal PCB with a 146.2 mm maximum microphone separation |
| **Ideal angular resolution** | Broadside half-power widths of 12.0° × 14.7° at 10 kHz, 6.0° × 7.4° at 20 kHz and **3.0° × 3.7° at 40 kHz** |
| **FPGA** | Intel/Altera Cyclone IV E `EP4CE10E22I7N` (10,320 LEs, 414 kbit M9K, EQFP-144) — 64-ch DDR PDM capture + 3rd-order CIC decimation |
| **Clocking** | `49.152 MHz` oscillator → FPGA → TI `CDCLVC1108PWR` fanout, eight mics per `33 Ω`-terminated branch. Bring-up target is `3.072 MHz` PDM. |
| **Single-cable USB-C** | `FE1.1S` Rev B USB 2.0 high-speed hub, `FT232HL` synchronous FIFO, `RP2040` Passive Serial loader and telemetry, and a coaxial UVC optical camera. Framed 96 kS/s audio requires 12.67 MB/s. |
| **Speed-of-sound comp.** | Sensirion `SHT40-AD1B-R2` live temperature & humidity sensor (`I2C0`) for real-time $c(T, \text{RH})$ beamformer compensation |
| **PCB** | 4-layer FR-4, 1.6 mm, matte-black soldermask, ENIG finish, single-sided top assembly, solid unbroken `In1.Cu` GND reference + solid `B.Cu` acoustic baffle shield |
| **Enclosure** | 3-part parametric MJF PA12 matte-black housing (also FDM-printable): front acoustic baffle (64× chamfered horns + M12 bezel), rear shell (I/O cutouts + 1/4"-20 tripod boss), detachable ergonomic pistol grip |
| **BOM cost** | **$61.65** verified in-stock PCBA parts (275 components) · **~$97–$103** core sensor head (PCB + parts + M12 UVC cam + fasteners, amortized @ qty 5) · optional enclosure ~$45 MJF / ~$6 FDM |

## Hardware Renders & Array PSF

| | |
|---|---|
| ![Assembled SonicCam-64 front hero render](docs/renders/soniccam_enclosure_front_hero.png) | ![Populated 64-mic matte-black ENIG PCB hero render](docs/renders/soniccam_pcb_hero.png) |
| ![Front acoustic baffle side of 64-mic PCB](docs/renders/soniccam_pcb_baffle_side.png) | ![64-mic Vogel spiral Point Spread Function simulation](docs/array_psf_simulation.png) |
| ![Routed 4-layer PCB: F.Cu signals and In2.Cu power islands](docs/renders/soniccam_pcb_layout.png) | |

*Product renders show the earlier component placement; the layout image above shows the current routed board (F.Cu, In2.Cu, mask and silkscreen).*

## Repository Layout

```text
boards/main/                  KiCad 10 project, 4-sheet schematic, 4-layer PCB, custom symbols/footprints & .fab.json
fpga/                         Cyclone IV E (EP4CE10) Verilog gateware, SDC constraints, pin generator & compiled .rbf
fw/rp2040/                    MicroPython PIO Passive Serial FPGA loader, SPI control & SHT40 telemetry
host/                         FT232HL EEPROM programmer, bring-up diagnostics, OpenCV viewer & live Functional BF web UI
android/                      Standalone Android USB-OTG app (native C11 Functional BF + direct usbdevfs UVC + MP4 recorder)
mech/                         SolidCraft parametric CAD (.sc) & STEP/STL enclosures (MJF 3-part + slim FDM case)
mfg/main/                     Fabrication outputs (Gerbers, BOM, CPL, PDFs, STEP, ERC/DRC reports & export.sh)
docs/
  ├── ASSEMBLY_AND_BRINGUP.md Complete BOM, camera wiring (cable or hardwire), mechanical assembly, flashing & bring-up guide
  ├── soniccam64_acoular_micgeom.xml
  ├── array_psf_simulation.png
  └── renders/                Product renders, routed PCB layout & live 64-mic hardware diagnostic plots
```

## Quick Build Overview

1. **PCB + Top PCBA:** Upload `mfg/main/soniccam_main_gerbers.zip`, `mfg/main/soniccam_main_bom.csv` and `mfg/main/soniccam_main_cpl.csv` (4-layer 1.6 mm FR-4, matte-black soldermask, ENIG, single-sided top assembly).
2. **Wire & mount the coaxial UVC camera:** Use a 32×32 mm M12 USB 2.0 UVC camera (e.g. Innomaker `U20CAM-1080p-S1`) connected to `J2` via either a custom **JST-PH 2.0 mm ↔ JST-GH 1.25 mm** 4-wire cable (`+5V, D-, D+, GND` 1:1 straight through) or by desoldering both headers and soldering 4 short wires directly (full pinout & landmarks in [docs/ASSEMBLY_AND_BRINGUP.md](docs/ASSEMBLY_AND_BRINGUP.md#step-2--wire--mount-the-coaxial-m12-uvc-camera-module)).
3. **Print an enclosure:** Either print the full 3-part MJF/FDM housing (`mech/front_baffle.step`, `rear_shell.step`, `pistol_grip.step`) or the fast open-front FDM slim case (`mech/fdm_case/` — uses 6× M3×12 screws + 6× M3 hex nuts, no heat-set inserts).
4. **Flash & run:** Follow [docs/ASSEMBLY_AND_BRINGUP.md](docs/ASSEMBLY_AND_BRINGUP.md#6-firmware-fpga-gateware--live-software-bring-up) to flash MicroPython + `fw/rp2040/main.py` + `fpga/output_files/soniccam.rbf`, program the `FT232HL` EEPROM with `host/program_ft232h_eeprom.py --program`, and launch either `host/soniccam_web.py` (PC browser) or the standalone Android USB-OTG app (`android/`).

## Credits & Attribution

- Sample industrial compressor photo used as the background on the right half of `docs/renders/soniccam_showcase_clean.png`: [File:Tērvete Biogas plant in Kroņauce (40).jpg](https://commons.wikimedia.org/wiki/File:T%C4%93rvete_Biogas_plant_in_Kro%C5%86auce_(40).jpg) by **Vasyatka1**, licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0) (cropped, desaturated, and overlaid with a simulated 64-channel acoustic beamforming map).
