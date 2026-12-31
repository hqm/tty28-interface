#!/usr/bin/env python3
"""Turn off the receive FIFO of the Pi 4's PL011 (UART0, /dev/ttyAMA0). Run as root.

With the FIFO on, the UART hands a lone character to Linux only after the line
has been quiet for 32 bit times: 0.43 s at 75 baud. tty28_claude.py answers a
CR from the keyboard with a LF, and that LF has to reach the printer before the
next key does, so it runs this (through sudo) once the port is open. Measured on
the loop: a character is heard 530 ms after it is sent with the FIFO on, 103 ms
(its own length) with it off.

The kernel driver turns the FIFO back on whenever the port's settings are set,
so this must run after the port is opened and set up, and again each time.
"""
import mmap
import pathlib
import struct
import sys

BASE = 0xFE201000       # UART0 on a Pi 4 (BCM2711)
LCRH = 0x2C             # line control register
FEN = 0x10              # its FIFO enable bit


def main():
    if f"{BASE:08x}.serial" not in pathlib.Path("/proc/iomem").read_text():
        sys.exit(f"no PL011 at {BASE:#x}: not a Pi 4, nothing done")
    with open("/dev/mem", "r+b", buffering=0) as mem:
        with mmap.mmap(mem.fileno(), 4096, offset=BASE) as reg:
            was = struct.unpack_from("<I", reg, LCRH)[0]
            struct.pack_into("<I", reg, LCRH, was & ~FEN)
            now = struct.unpack_from("<I", reg, LCRH)[0]
    print(f"PL011 LCRH {was:#04x} -> {now:#04x}")


if __name__ == "__main__":
    main()
