# sonic_camera

**An open-hardware, single-cable USB-C 64-channel ultrasonic acoustic camera.** Sixty-four ultrasonic MEMS microphones arranged in a 148.6 mm tapered Vogel spiral around a coaxial M12 optical camera, captured synchronously by a Cyclone IV E FPGA (`EP4CE10`) and streamed over a single USB-C cable at up to 192 kS/s per channel — targeting a **~$100 core BOM** (parts + PCB + optics) instead of $5k–$15k commercial acoustic imagers.

**[Assembly & bring-up guide](docs/ASSEMBLY_AND_BRINGUP.md)** · **[KiCad project](boards/main/)** · **[CAD & STEP enclosure](mech/)** · **[Manufacturing files](mfg/main/)** · **[Acoular mic geometry](docs/soniccam64_acoular_micgeom.xml)**

![SonicCam-64 exploded hardware and simulated 64-channel multi-source acoustic map](docs/renders/soniccam_showcase_clean.png)

*Left: Blender Cycles render of the 4-part exploded assembly. Right: simulated multi-source 64-channel Vogel-spiral beamforming overlay computed from [soniccam64_acoular_micgeom.xml](docs/soniccam64_acoular_micgeom.xml) over a compressor station photo by [Vasyatka1](https://commons.wikimedia.org/wiki/File:T%C4%93rvete_Biogas_plant_in_Kro%C5%86auce_(40).jpg) (Wikimedia Commons, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0)).*

> **Status:** KiCad 4-layer PCB, SolidCraft parametric enclosure (STEP + `.sc`), Acoular array geometry, and fabrication exports (Gerbers, BOM, top-side CPL, PDFs) are complete and verified (`0` ERC, `0` DRC, `0` unconnected nets, `0` schematic parity mismatches, `0` tracks on `In1.Cu` GND plane). First prototype fabrication, FPGA gateware, and hardware bring-up are not yet built/tested.

## Specifications

| | |
|---|---|
| **Microphone array** | 64× Knowles `SPH0641LM4H-1` bottom-port ultrasonic PDM MEMS mics (100 Hz – 80 kHz, 64.3 dB SNR, ±1 dB matching) |
| **Array geometry** | 168 mm octagonal tapered Vogel spiral ($\theta_n = n \cdot 137.5078^\circ$, $r_n \propto \sqrt{n}$, 148.6 mm outer aperture) |
| **Angular resolution** | ~14° @ 10 kHz · ~7° @ 20 kHz · **~3.0° FWHM @ 40 kHz** (narrowband & 36–44 kHz wideband) |
| **FPGA** | Intel/Altera Cyclone IV E `EP4CE10E22I7N` (10,320 LEs, 414 kbit M9K, EQFP-144) — 64-ch DDR PDM capture + 3rd-order CIC decimation |
| **Clocking** | `49.152 MHz` oscillator → FPGA PLL (`3.072 MHz` / `4.8 MHz`) → TI `CDCLVC1108PWR` 1:8 low-skew (<50 ps) buffer, 8 mics per `33 Ω`-terminated branch |
| **Single-cable USB-C** | `FE1.1S` Rev B 4-port USB 2.0 HS hub: `FT232HL` Sync FT245 FIFO (up to 40 MB/s raw 64-ch audio) + `RP2040` FPGA Passive Serial loader & telemetry + coaxial 32×32 mm M12 UVC optical camera |
| **Speed-of-sound comp.** | Sensirion `SHT40-AD1B-R2` live temperature & humidity sensor (`I2C0`) for real-time $c(T, \text{RH})$ beamformer compensation |
| **PCB** | 4-layer FR-4, 1.6 mm, matte-black soldermask, ENIG finish, single-sided top assembly, solid unbroken `In1.Cu` GND reference + solid `B.Cu` acoustic baffle shield |
| **Enclosure** | 3-part parametric MJF PA12 matte-black housing (also FDM-printable): front acoustic baffle (64× chamfered horns + M12 bezel), rear shell (I/O cutouts + 1/4"-20 tripod boss), detachable ergonomic pistol grip |
| **BOM cost** | **$61.65** verified in-stock PCBA parts (275 components) · **~$97–$103** core sensor head (PCB + parts + M12 UVC cam + fasteners, amortized @ qty 5) · optional enclosure ~$45 MJF / ~$6 FDM |

## Hardware Renders & Array PSF

| | |
|---|---|
| ![Assembled SonicCam-64 front hero render](docs/renders/soniccam_enclosure_front_hero.png) | ![Populated 64-mic matte-black ENIG PCB hero render](docs/renders/soniccam_pcb_hero.png) |
| ![Front acoustic baffle side of 64-mic PCB](docs/renders/soniccam_pcb_baffle_side.png) | ![64-mic Vogel spiral Point Spread Function simulation](docs/array_psf_simulation.png) |

## Repository Layout

```text
boards/main/                  KiCad 10 project, 4-sheet schematic, 4-layer PCB, custom symbols/footprints & .fab.json
mech/                         SolidCraft parametric CAD (.sc), exported STEP files & .fab.json specs
  ├── front_baffle.{sc,step}  Octagonal acoustic baffle with 64 chamfered Vogel horns & M12 bezel
  ├── rear_shell.{sc,step}    Rear enclosure shell with standoffs, cooling louvers, USB-C/Qwiic/button cutouts & tripod boss
  └── pistol_grip.{sc,step}   Detachable ergonomic grip with 1/4"-20 tripod insert & USB-C strain relief
mfg/main/                     Ready-to-order fabrication outputs
  ├── soniccam_main_gerbers.zip
  ├── soniccam_main_bom.csv   43 unique lines / 275 total parts
  ├── soniccam_main_cpl.csv   Top-side 5-column pick-and-place coordinates
  ├── soniccam_main_schematic.pdf
  ├── soniccam_main_pcb_layout.pdf
  ├── soniccam_main.step      Full 3D populated board STEP
  └── soniccam_main-{erc,drc}.rpt
docs/
  ├── ASSEMBLY_AND_BRINGUP.md Complete BOM breakdown, assembly steps, smoke test, RP2040/FPGA pin map & Acoular quickstart
  ├── soniccam64_acoular_micgeom.xml
  ├── array_psf_simulation.png
  └── renders/                Blender Cycles product renders & showcase image
```

## Quick Build Overview

1. **Order PCB + Top PCBA:** Upload `mfg/main/soniccam_main_gerbers.zip`, `mfg/main/soniccam_main_bom.csv`, and `mfg/main/soniccam_main_cpl.csv` (4-layer 1.6 mm FR-4, matte-black soldermask, ENIG, single-sided Top assembly).
2. **Print the enclosure:** Print `mech/front_baffle.step`, `mech/rear_shell.step`, and `mech/pistol_grip.step` in MJF PA12 (or PETG/ASA on an FDM printer).
3. **Assemble & bring up:** Follow [docs/ASSEMBLY_AND_BRINGUP.md](docs/ASSEMBLY_AND_BRINGUP.md) for brass heat-set inserts, coaxial 32×32 mm M12 UVC camera mounting, rail checks, `FT232HL` Sync FT245 EEPROM setup, `RP2040` Passive Serial loader pinout, and Python `acoular` beamforming using [docs/soniccam64_acoular_micgeom.xml](docs/soniccam64_acoular_micgeom.xml).

## Credits & Attribution

- Sample industrial compressor photo used as the background on the right half of `docs/renders/soniccam_showcase_clean.png`: [File:Tērvete Biogas plant in Kroņauce (40).jpg](https://commons.wikimedia.org/wiki/File:T%C4%93rvete_Biogas_plant_in_Kro%C5%86auce_(40).jpg) by **Vasyatka1**, licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0) (cropped, desaturated, and overlaid with a simulated 64-channel acoustic beamforming map).
