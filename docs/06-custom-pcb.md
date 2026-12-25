# Phase 6: custom board

Designed in KiCad 10. Not built and not ordered.

## Goal

Replace the breadboard with one solid board: headers for the ESP32 DevKit, a header for the sensor cable, decoupling. I will
build it by hand on perfboard from the same schematic, because shipping and import costs outweigh one prototype.

## Schematic

![Schematic](../images/06-schematic.svg)

- The DevKit plugs into two 15-pin headers and can be taken out again.
- The sensor stays bolted to the machine on a short cable, so the board adds no vibration of its own.
- C1 and C2 sit next to the sensor header. The cable is the weak spot of the 3.3 V supply.
- INT2 is not used.

## Layout

![Render](../images/06-3d.png)

70 × 68 mm, two layers, through-hole parts only. SCK and INT1 run on the back, the other signals on the front, and ground
fills the rest of both sides. There is no copper under the ESP32's antenna.

The electrical rule check, the design rule check and the comparison of board and schematic report no problems. Project and
Gerbers are in [`hardware/pcb/`](../hardware/pcb/).

**Before building:** 30-pin DevKits are sold with different distances between the two pin rows. The layout assumes 25.4 mm.
Measure the board first, and check that the pin names match the print.

## Open question: power

Today the ESP32 runs from USB and the fan from a 12 V adapter. The board could take 12 V and make its own 5 V with the MC34063
converter from [watt-bench](https://github.com/aemresrbyk/watt-bench). I will decide when that converter has been measured.

## Still to do

Build it, flash the firmware, and compare the readings with the breadboard version.

[Main README](../README.md)
