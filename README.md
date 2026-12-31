# TTY28-PI: Teletype Model 28 ↔ Raspberry Pi 60 mA loop interface

A Raspberry Pi HAT-sized (65 × 56.5 mm) board that puts a Pi UART on a single 60 mA / 120 V DC neutral
current loop with a Model 28. It is half duplex at 75 baud with 5-bit ITA2/US-TTY Baudot. Optocouplers
isolate the loop from the Pi.

![schematic](docs/schematic.png)

| Top | Bottom (mirrored) |
|---|---|
| ![top](docs/pcb-top.png) | ![bottom](docs/pcb-bottom.png) |

## Files

| Path | What |
|---|---|
| `fab/tty28-gerbers.zip` | **Send this to the fab.** Gerbers (RS-274X) plus Excellon drill files (PTH and NPTH separate) |
| `fab/tty28-schematic.pdf` | Schematic |
| `fab/tty28-assembly-top.pdf` | Top copper and silkscreen, for assembly |
| `fab/tty28-bom.csv` | Bill of materials |
| `tty28.kicad_pro` / `.kicad_sch` / `.kicad_pcb` | KiCad 8 project. Open and edit normally |
| `tty28.kicad_dru` | Custom DRC rule: 6 mm minimum between loop-side and Pi-side copper |
| `scripts/` | Generators: `gen_sch.py`, `gen_pcb.py`, and `layout.py` (placement and routing) |
| `build.sh` | Regenerates schematic → netlist → PCB and runs ERC/DRC. **It overwrites the KiCad files**, so stop using it once you start hand-editing in KiCad |
| `software/tty28.py` | Pi-side Baudot bridge (pyserial) |
| `software/tty28_claude.py` | Chat with Claude on the teletype; `AISLE` plays Aisle in `dfrotz`, with Claude turning free-form or French typing into the game's commands. Setup notes are in the file's docstring |
| `software/tty28-claude.service` | systemd user service that runs `tty28_claude.py` from boot; a game in progress comes back after a reboot. Install steps are in the file |
| `software/tty28_nofifo.py` | Turns off the Pi 4 UART's receive FIFO so a typed key reaches the program at once (0.1 s, not 0.5 s). `tty28_claude.py` runs it through `sudo` when it opens the port |
| `software/tty28_test.py` | Debug: print a test message (or `--ryry`) on the teletype |
| `software/tty28_recv.py` | Debug: decode whatever the teletype sends and print it on the Pi terminal (`--raw` shows codes) |
| `software/gpiowatch.py` | Debug: sample GPIO levels via `/dev/gpiomem` and count transitions, to see whether RXD moves at all |

## Ordering the PCB

Upload `fab/tty28-gerbers.zip` to any 2-layer prototype service (JLCPCB, PCBWay, OSH Park, etc.) with these settings:

- **Board:** 2 layers, 1.6 mm FR-4, 1 oz copper.
- **Finish:** HASL or ENIG, any colour.
- **Size:** 65 × 56.5 mm.
- **Slots:** the two isolation slots under U1/U2 (1.6 mm wide) are drawn on the board-outline (Edge.Cuts) layer as internal cutouts. Most fabs mill these automatically. If the order form asks, it has "internal cutouts" but no plated slots.
- **Minimum features:** 0.3 mm track, 0.25 mm clearance, 0.7 mm smallest drill. Every fab's standard process handles these.

## Parts list (all through-hole)

| Ref | Part | Notes |
|---|---|---|
| U1 | **H11D1** (onsemi/Vishay) | 300 V phototransistor optocoupler, DIP-6. H11D2 also works. **Do not substitute a 4N35/4N25**: they are only rated 30–70 V |
| U2 | PC817 (Sharp/Lite-On, any CTR grade) | DIP-4. 4N35 is a fine substitute for U2 only, but its pinout differs from PC817, so check before swapping |
| Q1 | 2N3904 | TO-92, E-B-C. Flat side as shown on the silkscreen |
| Q2 | **MJE340** | 300 V NPN, TO-126 (TO-225). Pin 1 = E (square pad) |
| D1 | P6KE200CA | 200 V **bidirectional** TVS diode, DO-15. Either orientation |
| D2–D5 | 1N4007 | Band = K = square pad |
| F1 | 100 mA fast, TR5 radial (e.g. Littelfuse 372 series) | The footprint is the Littelfuse 560/460 TR5 socket, so the fuse can be replaced. You can also solder the TR5 fuse directly |
| J1 | 2×20 female header, 2.54 mm | Use a standard 8.5 mm HAT header (stacking or extra-tall if your Pi has a heatsink). Fit from the **bottom** and solder on top |
| J2 | Phoenix MKDS 1,5/2-5,08 (or any 5.08 mm 2-pin screw terminal rated ≥ 250 V) | Wire entry faces the board edge |
| R1 | 180 Ω ¼ W | U1 LED current ≈ 20 mA from 5 V |
| R2 | 2.2 kΩ ¼ W | |
| R3, R6 | 10 kΩ ¼ W | |
| R4 | 100 kΩ ¼ W | Q2 base–emitter bleed |
| R5 | 33 Ω ¼ W | Dissipates about 45 mW at 60 mA |
| — | 4× M2.5 **nylon** standoffs (11 mm) and screws | The Pi's mounting holes are grounded, and two of them sit under the loop side |

## Wiring to the Model 28

```
120V+ ── 2k rheostat ── keyboard contacts ── selector magnets ── J2 ── J2 ── 120V−
```

- J2 accepts either polarity, because the diode bridge D2–D5 sorts it out.
- Set the rheostat for 60 mA with the loop closed (TXD idle = mark = loop closed).
- The selector magnets must be strapped for 60 mA.
- The interface drops about 3.6 V at 60 mA.
- With the Pi off, the loop is open and the printer will "run open". Wire a LOCAL toggle switch straight across J2's two screws if you want to use the machine without the Pi.

## Pi setup

```
# /boot/firmware/config.txt
enable_uart=1
dtoverlay=disable-bt      # Pi 3/4/Zero W. On a Pi 5 use: dtparam=uart0=on
```

Disable the serial console (raspi-config → Interface → Serial: login shell **no**, hardware **yes**), then:

```bash
pip install pyserial
python3 software/tty28.py            # add --usos if your machine has unshift-on-space
```

## Safety

- **The loop side carries 120 V DC with inductive spikes up to about 200 V.** Disconnect the loop supply before touching the board.
- **Isolation:** the only parts that cross between the Pi side and the loop side are U1 and U2. Each is rated 5 kV and has a milled slot under it. Everywhere else, Pi-side and loop-side copper are at least 6 mm apart, which `tty28.kicad_dru` enforces in DRC.
- **Enclosure:** use nylon mounting hardware and put the assembly in an enclosure.

## Bring-up

1. **Pi side first.** Fit everything, but leave the loop disconnected and F1 out.
   - With GPIO14 high, U1's LED should draw about 20 mA, so you'll read about 3.7 V across R1. With GPIO14 low, you should read 0 V.
   - Measure RXD (TP2) at 0 V, since no loop current is flowing.
2. **Low-voltage loop test.** Use a 12 V bench supply with 180 Ω in series as a stand-in for the loop.
   - With TXD idle, the loop should carry about 60 mA and RXD should read 3.3 V.
   - Run `software/tty28.py`, type, and check the loop toggles.
3. **Real loop.** Fit F1, connect the real 120 V loop and set 60 mA. Send `RYRYRY…` and centre the printer's range finder.

## Debugging scripts

Copy `software/` to the Pi and run these over `ssh -t`:

```bash
./tty28_test.py                 # quick brown fox, digits, date, FIGS punctuation
./tty28_test.py --ryry          # RYRY line for range-finder / bias checks
./tty28_recv.py --raw           # type on the keyboard; shows e.g. [1F LTRS][14 H]
./gpiowatch.py 15 60            # count RXD transitions while you type
sudo cat /proc/tty/driver/ttyAMA   # tx/rx byte counters, plus fe:/brk: if framing errors occur
```

What the results mean:

- **`rx:0` and no `fe:` or `brk:` counters:** the UART saw no edges at all.
- **`gpiowatch.py` shows `edges=0` while typing:** the RX opto output isn't switching.
- **The pin still reads high with `sudo pinctrl set 15 pd`:** the pin is being actively driven, so the fault is upstream, not the Pi's pull resistor.

## Design notes

- **TX:** TXD high (mark) turns Q1 on, which lights U1's LED. U1 and Q2 then form a Darlington that closes the loop. The H11D1 (≥ 20 % CTR) gives about 4 mA of base drive. With hFE ≥ 30 that is about 120 mA of capability, double the 60 mA needed.
- **RX:** loop current flows through R5 in parallel with U2's LED. U2 is wired as an emitter follower, so RXD reads high at mark. The threshold is about 30 mA.
- **Clamp:** D1 clamps the selector-magnet kick at about 200 V, below the 300 V rating of U1 and Q2. The loop supply must stay under 171 V with no load.
- **Remaining DRC items:** 5 silkscreen-only warnings. The DIP outlines cross the slots, and J1's back-side outline is clipped by its own pads. The fab trims silkscreen automatically.
