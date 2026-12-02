# sonic_camera

**An open-hardware, single-cable USB-C 64-channel ultrasonic acoustic camera.** Sixty-four ultrasonic MEMS microphones span a 146.2 mm Vogel spiral around a coaxial M12 optical camera. A Cyclone IV E FPGA (`EP4CE10`) captures the array synchronously. The first imaging target is the 36–42 kHz band at 96 kS/s per channel, with a **~$100 core BOM target** for parts, PCB and optics.

**[Assembly & bring-up guide](docs/ASSEMBLY_AND_BRINGUP.md)** · **[KiCad project](boards/main/)** · **[CAD & STEP enclosure](mech/)** · **[Manufacturing files](mfg/main/)** · **[Acoular mic geometry](docs/soniccam64_acoular_micgeom.xml)**

![SonicCam-64 exploded hardware and simulated 64-channel multi-source acoustic map](docs/renders/soniccam_showcase_clean.png)

*Left: Blender Cycles render of the 4-part exploded assembly. Right: simulated multi-source 64-channel Vogel-spiral beamforming overlay computed from [soniccam64_acoular_micgeom.xml](docs/soniccam64_acoular_micgeom.xml) over a compressor station photo by [Vasyatka1](https://commons.wikimedia.org/wiki/File:T%C4%93rvete_Biogas_plant_in_Kro%C5%86auce_(40).jpg) (Wikimedia Commons, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0)).*

> **Status.** The revised PCB is routed with zero DRC errors, zero open connections and zero schematic mismatches. Gerbers, drill files, BOM, top-side CPL, PDFs and the board STEP in `mfg/main/` are regenerated from this layout (`0` ERC, `0` DRC errors, `0` unconnected, `0` parity mismatches; 3 cosmetic silkscreen-overlap warnings). The Blender product renders show the earlier component placement; [soniccam_pcb_layout.png](docs/renders/soniccam_pcb_layout.png) shows the routed board. FPGA gateware, host capture software and hardware validation are pending. See the [feasibility and prototype checks](docs/ASSEMBLY_AND_BRINGUP.md#8-feasibility-and-prototype-checks).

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
mech/                         SolidCraft parametric CAD (.sc), exported STEP files & .fab.json specs
  ├── front_baffle.{sc,step}  Octagonal acoustic baffle with 64 chamfered Vogel horns & M12 bezel
  ├── rear_shell.{sc,step}    Rear enclosure shell with standoffs, cooling louvers, USB-C/Qwiic/button cutouts & tripod boss
  └── pistol_grip.{sc,step}   Detachable ergonomic grip with 1/4"-20 tripod insert & USB-C strain relief
mfg/main/                     Fabrication outputs (regenerate with mfg/main/export.sh)
  ├── soniccam_main_gerbers.zip
  ├── soniccam_main_bom.csv   43 unique lines / 275 total parts
  ├── soniccam_main_cpl.csv   Top-side 5-column pick-and-place coordinates
  ├── soniccam_main_schematic.pdf
  ├── soniccam_main_pcb_layout.pdf
  ├── soniccam_main.step      Full 3D populated board STEP
  ├── soniccam_main-{erc,drc}.rpt
  └── export.sh               kicad-cli script: ERC/DRC gate, Gerbers, drill, CPL, BOM, PDFs, STEP
docs/
  ├── ASSEMBLY_AND_BRINGUP.md Complete BOM breakdown, assembly steps, smoke test, RP2040/FPGA pin map & Acoular quickstart
  ├── soniccam64_acoular_micgeom.xml
  ├── array_psf_simulation.png
  └── renders/                Blender Cycles product renders, showcase image & routed-layout image
```

## Quick Build Overview

1. **PCB + Top PCBA:** Use `mfg/main/soniccam_main_gerbers.zip`, `mfg/main/soniccam_main_bom.csv` and `mfg/main/soniccam_main_cpl.csv` (4-layer 1.6 mm FR-4, matte-black soldermask, ENIG, single-sided top assembly).
2. **Print the enclosure:** Print `mech/front_baffle.step`, `mech/rear_shell.step`, and `mech/pistol_grip.step` in MJF PA12 (or PETG/ASA on an FDM printer).
3. **Assemble & bring up:** Follow [docs/ASSEMBLY_AND_BRINGUP.md](docs/ASSEMBLY_AND_BRINGUP.md) for brass heat-set inserts, coaxial 32×32 mm M12 UVC camera mounting, rail checks, `FT232HL` Sync FT245 EEPROM setup, `RP2040` Passive Serial loader pinout, and Python `acoular` beamforming using [docs/soniccam64_acoular_micgeom.xml](docs/soniccam64_acoular_micgeom.xml).

## Credits & Attribution

- Sample industrial compressor photo used as the background on the right half of `docs/renders/soniccam_showcase_clean.png`: [File:Tērvete Biogas plant in Kroņauce (40).jpg](https://commons.wikimedia.org/wiki/File:T%C4%93rvete_Biogas_plant_in_Kro%C5%86auce_(40).jpg) by **Vasyatka1**, licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0) (cropped, desaturated, and overlaid with a simulated 64-channel acoustic beamforming map).
