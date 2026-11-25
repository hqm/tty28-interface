#!/usr/bin/env python3
"""Print whatever the Model 28 sends (keyboard / tape reader) on the Pi terminal.

Reads 5-bit ITA2/US-TTY Baudot at 75 baud from the PL011 UART (GPIO15 RXD, pin 10),
tracks LTRS/FIGS shift, and writes decoded ASCII to stdout. Ctrl-C to quit.

Usage:
  tty28_recv.py            # decoded text
  tty28_recv.py --raw      # also show each raw code in hex, e.g. [1F LTRS] [14 H]
  tty28_recv.py --echo     # also echo each received code back to the printer
"""
import argparse
import sys

import serial

LTRS, FIGS = 0x1F, 0x1B
NUL, CR, LF, SP, BEL = 0x00, 0x08, 0x02, 0x04, 0x05

# index = Baudot code
LETTERS = "\0E\nA SIU\rDRJNFCKTZLWHYPQOBG\0MXV\0"
FIGURES = "\x003\n- \a87\r$4',!:(5\")2#6019?&\0./;\0"

NAMES = {NUL: 'NUL', CR: 'CR', LF: 'LF', SP: 'SP', LTRS: 'LTRS', FIGS: 'FIGS'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dev', default='/dev/serial0')
    ap.add_argument('--baud', type=int, default=75)
    ap.add_argument('--stop', type=float, default=2, choices=[1, 1.5, 2])
    ap.add_argument('--raw', action='store_true', help='show raw codes in hex')
    ap.add_argument('--echo', action='store_true', help='echo codes back to the printer')
    args = ap.parse_args()

    stopbits = {1: serial.STOPBITS_ONE, 1.5: serial.STOPBITS_ONE_POINT_FIVE,
                2: serial.STOPBITS_TWO}[args.stop]
    shift = LTRS
    out = sys.stdout
    with serial.Serial(args.dev, args.baud, bytesize=serial.FIVEBITS,
                       parity=serial.PARITY_NONE, stopbits=stopbits,
                       xonxoff=False, rtscts=False, timeout=None) as port:
        port.reset_input_buffer()
        print(f'listening on {args.dev} {args.baud} baud 5N{args.stop} (Ctrl-C to quit)',
              file=sys.stderr)
        try:
            while True:
                b = port.read(1)
                if not b:
                    continue
                code = b[0] & 0x1F
                if args.echo:
                    port.write(bytes([code]))
                if code in (LTRS, FIGS):
                    shift = code
                    ch = ''
                elif code == SP:
                    ch = ' '
                    # US-TTY "unshift on space" is a machine option; uncomment if yours does it:
                    # shift = LTRS
                elif code == CR:
                    ch = ''          # LF does the line break on the screen
                elif code == LF:
                    ch = '\n'
                else:
                    ch = (LETTERS if shift == LTRS else FIGURES)[code]
                    if ch == '\a':
                        ch = '<BEL>'
                    elif ch == '\0':
                        ch = ''
                if args.raw:
                    name = NAMES.get(code) or repr(ch).strip("'")
                    out.write(f'[{code:02X} {name}]')
                    if code == LF:
                        out.write('\n')
                else:
                    out.write(ch)
                out.flush()
        except KeyboardInterrupt:
            print(file=sys.stderr)


if __name__ == '__main__':
    main()
