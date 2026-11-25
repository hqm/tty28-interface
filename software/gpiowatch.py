#!/usr/bin/env python3
"""Watch Raspberry Pi GPIO pin levels and count transitions, for debugging the loop interface.

Reads the GPIO level register directly through /dev/gpiomem (no root needed for
users in the gpio group), so it samples millions of times per second and works
on pins that are muxed to the UART (GPIO14 TXD / GPIO15 RXD).

Usage:
  gpiowatch.py 15 30            # watch RXD for 30 s
  gpiowatch.py 14,15 60         # watch TXD and RXD
  gpiowatch.py $(seq -s, 0 27) 180   # watch every header GPIO

Tip: change the pull on a pin before watching, e.g. `sudo pinctrl set 15 pn`
(none), `pd` (down) or `pu` (up). A pin that stays high even with `pd` is being
actively driven. Restore with `sudo pinctrl set 15 pu`.
"""
import mmap
import os
import struct
import sys
import time

GPLEV0 = 0x34  # BCM2711/BCM2835 GPIO level register for pins 0-31

pins = [int(p) for p in sys.argv[1].split(',')] if len(sys.argv) > 1 else [15]
dur = float(sys.argv[2]) if len(sys.argv) > 2 else 30

fd = os.open('/dev/gpiomem', os.O_RDONLY | os.O_SYNC)
m = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ)
lo = {p: 0 for p in pins}
edges = {p: 0 for p in pins}
last = {}
n = 0
print(f'watching GPIO {",".join(map(str, pins))} for {dur:g} s', file=sys.stderr)
t0 = time.time()
while time.time() - t0 < dur:
    v = struct.unpack_from('<I', m, GPLEV0)[0]
    for p in pins:
        b = (v >> p) & 1
        if not b:
            lo[p] += 1
        if p in last and last[p] != b:
            edges[p] += 1
        last[p] = b
    n += 1
for p in pins:
    print(f'GPIO{p}: samples={n} low={lo[p]} ({100 * lo[p] / n:.2f}%) edges={edges[p]}')
