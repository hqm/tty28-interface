#!/usr/bin/env python3
"""Print a test message on the Model 28 teletype.

Model 28 = 5-bit ITA2/US-TTY Baudot, 75 baud (100 wpm), 1 start + 5 data + stop.
Runs on the Pi; uses the PL011 UART (/dev/ttyAMA0 → /dev/serial0) on GPIO14 (pin 8).

Usage:
  tty28_test.py                       # standard test message
  tty28_test.py "HELLO WORLD"         # custom text
  tty28_test.py --ryry                # RYRYRY... line (classic bias/timing test)
  tty28_test.py --dev /dev/ttyAMA0 --baud 75 --stop 2
"""
import argparse
import sys
import time

import serial

LTRS, FIGS = 0x1F, 0x1B
CR, LF, SP, BEL = 0x08, 0x02, 0x04, 0x05

# US-TTY ITA2 code values (bit 1 = first data bit sent, LSB first on the wire)
LETTERS = {
    'A': 0x03, 'B': 0x19, 'C': 0x0E, 'D': 0x09, 'E': 0x01, 'F': 0x0D,
    'G': 0x1A, 'H': 0x14, 'I': 0x06, 'J': 0x0B, 'K': 0x0F, 'L': 0x12,
    'M': 0x1C, 'N': 0x0C, 'O': 0x18, 'P': 0x16, 'Q': 0x17, 'R': 0x0A,
    'S': 0x05, 'T': 0x10, 'U': 0x07, 'V': 0x1E, 'W': 0x13, 'X': 0x1D,
    'Y': 0x15, 'Z': 0x11,
}
FIGURES = {
    '-': 0x03, '?': 0x19, ':': 0x0E, '$': 0x09, '3': 0x01, '!': 0x0D,
    '&': 0x1A, '#': 0x14, '8': 0x06, "'": 0x0B, '(': 0x0F, ')': 0x12,
    '.': 0x1C, ',': 0x0C, '9': 0x18, '0': 0x16, '1': 0x17, '4': 0x0A,
    '5': 0x10, '7': 0x07, ';': 0x1E, '2': 0x13, '/': 0x1D, '6': 0x15,
    '"': 0x11, '\a': BEL,
}


def encode(text, width=72):
    """ASCII -> list of Baudot codes, with LTRS/FIGS shifts and auto CR/LF wrap."""
    out = [LTRS, LTRS]          # sync and force a known shift state
    shift = LTRS
    col = 0

    def newline():
        nonlocal col
        out.extend([CR, CR, LF, LTRS])   # extra CR gives the carriage time to return
        col = 0

    for ch in text.upper():
        if ch == '\n':
            newline()
            shift = LTRS
            continue
        if ch == '\r':
            continue
        if col >= width:
            newline()
            shift = LTRS
        if ch == ' ':
            out.append(SP)
        elif ch in LETTERS:
            if shift != LTRS:
                out.append(LTRS)
                shift = LTRS
            out.append(LETTERS[ch])
        elif ch in FIGURES:
            if shift != FIGS:
                out.append(FIGS)
                shift = FIGS
            out.append(FIGURES[ch])
        else:
            if shift != FIGS:
                out.append(FIGS)
                shift = FIGS
            out.append(FIGURES['?'])  # unprintable -> '?'
        if ch != '\a':
            col += 1
    newline()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('text', nargs='?')
    ap.add_argument('--dev', default='/dev/serial0')
    ap.add_argument('--baud', type=int, default=75)
    ap.add_argument('--stop', type=float, default=2, choices=[1, 1.5, 2])
    ap.add_argument('--ryry', action='store_true', help='print a line of RYRY')
    ap.add_argument('--width', type=int, default=72)
    args = ap.parse_args()

    if args.ryry:
        text = 'RY' * 34 + '\n'
    elif args.text:
        text = args.text + '\n'
    else:
        text = ('\nTHE QUICK BROWN FOX JUMPS OVER THE LAZY DOG 0123456789\n'
                'MODEL 28 TEST FROM RASPBERRY PI 4 AT ' + time.strftime('%Y-%m-%d %H:%M') + '\n'
                'FIGS: - ? : $ ! & # \' ( ) . , ; / "\n')

    codes = encode(text, args.width)
    stopbits = {1: serial.STOPBITS_ONE, 1.5: serial.STOPBITS_ONE_POINT_FIVE,
                2: serial.STOPBITS_TWO}[args.stop]
    with serial.Serial(args.dev, args.baud, bytesize=serial.FIVEBITS,
                       parity=serial.PARITY_NONE, stopbits=stopbits,
                       xonxoff=False, rtscts=False) as port:
        secs = len(codes) * (1 + 5 + args.stop) / args.baud
        print(f'{args.dev} {args.baud} baud 5N{args.stop}: sending {len(codes)} chars '
              f'(~{secs:.0f}s)', file=sys.stderr)
        port.write(bytes(codes))
        port.flush()  # blocks until the UART has drained


if __name__ == '__main__':
    main()
