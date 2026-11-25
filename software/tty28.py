#!/usr/bin/env python3
# Model 28 single-loop bridge: 75 baud, 5-bit ITA2/US-TTY, half duplex
import serial, sys, threading, tty, termios, argparse, collections

LTRS = "\x00E\nA SIU\rDRJNFCKTZLWHYPQOBG_MXV_"
FIGS = "\x003\n- \a87\r$4',!:(5\")2#6019?&_./;_"   # US-TTY; adjust for your type box
C_FIGS, C_LTRS, CR, LF, SP = 0x1B, 0x1F, 0x08, 0x02, 0x04
BOTH = {0x00, LF, SP, CR}

enc = {}
for i, ch in enumerate(FIGS):
    if ch != "_": enc[ch] = (i, None if i in BOTH else "F")
for i, ch in enumerate(LTRS):
    if ch != "_": enc[ch] = (i, None if i in BOTH else "L")

ap = argparse.ArgumentParser()
ap.add_argument("--port", default="/dev/ttyAMA0")
ap.add_argument("--usos", action="store_true", help="machine has unshift-on-space")
a = ap.parse_args()

ser = serial.Serial(a.port, 75, bytesize=serial.FIVEBITS,
                    parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_TWO)
lock = threading.RLock()
pending = collections.deque()   # codes we sent that will come back on the loop
shift, col = None, 0            # printer state, shared by keyboard and Pi (None = unknown)

def track(c):
    global shift, col
    if c == C_LTRS: shift = "L"
    elif c == C_FIGS: shift = "F"
    elif c == CR: col = 0
    elif c not in (0x00, LF):
        col += 1
        if a.usos and c == SP: shift = "L"

def send_codes(codes):
    with lock:
        for c in codes:
            track(c); pending.append(c)
        ser.write(bytes(codes))

def send(ch):
    with lock:
        if ch == "\n":
            send_codes([CR, LF, C_LTRS])        # LTRS doubles as carriage-return delay
            return
        ch = ch.upper()
        if ch not in enc: return
        if col >= 72: send("\n")
        code, need = enc[ch]
        out = [] if not need or need == shift else [C_FIGS if need == "F" else C_LTRS]
        send_codes(out + [code])

def rx():
    global shift
    while True:
        c = ser.read(1)[0] & 0x1F
        with lock:
            if pending:
                if c == pending[0]:
                    pending.popleft(); continue  # our own echo
                pending.clear(); shift = None    # keyboard broke in: resync next send
                sys.stdout.write("\n[collision]\n")
            if c in (C_LTRS, C_FIGS):
                track(c); continue
            ch = (FIGS if shift == "F" else LTRS)[c]
            track(c)
        if ch not in "\r\x00":
            sys.stdout.write(ch); sys.stdout.flush()

threading.Thread(target=rx, daemon=True).start()
send_codes([C_LTRS])
old = termios.tcgetattr(0); tty.setcbreak(0)
print("Model 28 single-loop bridge — Ctrl-] to quit")
try:
    while (k := sys.stdin.read(1)) != "\x1d":
        send("\n" if k in "\r\n" else k)
finally:
    termios.tcsetattr(0, termios.TCSADRAIN, old)
