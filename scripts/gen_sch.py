#!/usr/bin/env python3
"""Generate tty28.kicad_sch: Raspberry Pi <-> Teletype Model 28 60 mA loop interface."""
import re, uuid, os

SYM = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols/"
OUT = os.path.join(os.path.dirname(__file__), "..", "tty28.kicad_sch")
G = 2.54
ROOT = "6c1f4a52-28a1-4e0b-9a7e-1f2b3c4d5e60"
PROJECT = "tty28"


def U():
    return str(uuid.uuid4())


def block(text, name):
    i = text.index('(symbol "%s"' % name)
    d = 0
    for j in range(i, len(text)):
        if text[j] == "(":
            d += 1
        elif text[j] == ")":
            d -= 1
            if d == 0:
                return text[i : j + 1]


libcache = {}


def libsym(lib_id):
    lib, name = lib_id.split(":")
    if lib_id not in libcache:
        t = open(SYM + lib + ".kicad_sym").read()
        b = block(t, name)
        b = b.replace('(symbol "%s"' % name, '(symbol "%s"' % lib_id, 1)
        pins = {}
        for m in re.finditer(
            r'\(pin \w+ \w+\s*\(at ([-\d.]+) ([-\d.]+) (\d+)\).*?\(number "([^"]*)"', b, re.S
        ):
            pins[m.group(4)] = (float(m.group(1)), float(m.group(2)))
        libcache[lib_id] = (b, pins)
    return libcache[lib_id]


items = []
symbols = []  # (ref, lib_id, X, Y, rot, mirror)
pinpos = {}


def xf(px, py, rot, mirror):
    if mirror:
        px = -px
    for _ in range((rot // 90) % 4):
        px, py = -py, px
    return px, py


def fmt(v):
    return ("%.4f" % v).rstrip("0").rstrip(".")


def sym(ref, lib_id, X, Y, value, fp="", rot=0, mirror=False, refpos=None, valpos=None,
        power=False, hide_ref=False, hide_val=False, bom=True, ds="~"):
    X, Y = X * G, Y * G
    body, pins = libsym(lib_id)
    for n, (px, py) in pins.items():
        qx, qy = xf(px, py, rot, mirror)
        pinpos[(ref, n)] = (round(X + qx, 3), round(Y - qy, 3))

    fang = 90 if rot % 180 else 0

    def prop(name, val, pos, hide=False, just="left"):
        if pos is None:
            pos, hide = (X, Y), True
        x, y = pos
        j = "" if just is None else " (justify %s)" % just
        return '(property "%s" "%s" (at %s %s %d) (effects (font (size 1.27 1.27))%s%s))' % (
            name, val, fmt(x), fmt(y), fang, j, " (hide yes)" if hide else "")

    rp = None if refpos is None else (X + refpos[0] * G, Y + refpos[1] * G)
    vp = None if valpos is None else (X + valpos[0] * G, Y + valpos[1] * G)
    jr = refpos[2] if refpos and len(refpos) > 2 else "left"
    jv = valpos[2] if valpos and len(valpos) > 2 else "left"
    if rot == 90:
        sw = {"left": "right", "right": "left", None: None}
        jr, jv = sw[jr], sw[jv]
    s = '(symbol (lib_id "%s") (at %s %s %d)%s (unit 1) (exclude_from_sim no) (in_bom %s) (on_board yes) (dnp no) (uuid "%s")\n' % (
        lib_id, fmt(X), fmt(Y), rot, " (mirror y)" if mirror else "", "yes" if bom else "no", U())
    s += "  " + prop("Reference", ref, rp, hide_ref, jr) + "\n"
    s += "  " + prop("Value", value, vp, hide_val, jv) + "\n"
    s += "  " + prop("Footprint", fp, None) + "\n"
    s += "  " + prop("Datasheet", ds, None) + "\n"
    for n in pins:
        s += '  (pin "%s" (uuid "%s"))\n' % (n, U())
    s += '  (instances (project "%s" (path "/%s" (reference "%s") (unit 1))))\n)' % (PROJECT, ROOT, ref)
    items.append(s)
    return ref


def P(ref, n):
    return pinpos[(ref, n)]


def wire(*pts):
    pts = [p if isinstance(p, tuple) and isinstance(p[0], float) and p in pinpos.values() else p for p in pts]
    for a, b in zip(pts, pts[1:]):
        a = gp(a)
        b = gp(b)
        items.append('(wire (pts (xy %s %s) (xy %s %s)) (stroke (width 0) (type default)) (uuid "%s"))'
                     % (fmt(a[0]), fmt(a[1]), fmt(b[0]), fmt(b[1]), U()))


def gp(p):
    """Point is either ('pin', ref, n) / pin tuple already in mm, or grid coords."""
    if isinstance(p, str):
        ref, n = p.split(".")
        return P(ref, n)
    return (p[0] * G, p[1] * G)


def junction(*pts):
    for p in pts:
        p = gp(p)
        items.append('(junction (at %s %s) (diameter 0) (color 0 0 0 0) (uuid "%s"))' % (fmt(p[0]), fmt(p[1]), U()))


def nc(p):
    p = gp(p)
    items.append('(no_connect (at %s %s) (uuid "%s"))' % (fmt(p[0]), fmt(p[1]), U()))


def label(name, p, angle=0):
    p = gp(p)
    just = "left bottom" if angle == 0 else "right bottom"
    items.append('(label "%s" (at %s %s %d) (fields_autoplaced yes) (effects (font (size 1.27 1.27)) (justify %s)) (uuid "%s"))'
                 % (name, fmt(p[0]), fmt(p[1]), angle, just, U()))


def text(t, p, size=1.27, bold=False, angle=0, just="left"):
    p = gp(p)
    t = t.replace('"', '\\"').replace("\n", "\\n")
    items.append('(text "%s" (exclude_from_sim no) (at %s %s %d) (effects (font (size %s %s)%s) (justify %s)) (uuid "%s"))'
                 % (t, fmt(p[0]), fmt(p[1]), angle, size, size, " (bold yes)" if bold else "", "top" if just == "center" else just + " top", U()))


def dashline(a, b, width=0.4):
    a, b = gp(a), gp(b)
    items.append('(polyline (pts (xy %s %s) (xy %s %s)) (stroke (width %s) (type dash) (color 200 0 0 1)) (uuid "%s"))'
                 % (fmt(a[0]), fmt(a[1]), fmt(b[0]), fmt(b[1]), width, U()))


def rect(a, b, color="0 0 0 1"):
    a, b = gp(a), gp(b)
    items.append('(rectangle (start %s %s) (end %s %s) (stroke (width 0.25) (type dash) (color %s)) (fill (type none)) (uuid "%s"))'
                 % (fmt(a[0]), fmt(a[1]), fmt(b[0]), fmt(b[1]), color, U()))


pwr_n = [0]


def power(kind, p, side=None):
    pwr_n[0] += 1
    ref = "#PWR%02d" % pwr_n[0]
    x, y = gp(p)
    lib = "power:" + kind
    rot = 0
    valpos = {"GND": (0, 1.5, None), "+5V": (0, -1.4, None), "+3V3": (0, -1.4, None)}[kind]
    if side == "right":
        rot = 90 if kind == "GND" else 270
        valpos = (1.6 if kind == "GND" else 1.0, 0, "left")
    elif side == "left":
        rot = 270 if kind == "GND" else 90
        valpos = (-1.6 if kind == "GND" else -1.0, 0, "right")
    sym(ref, lib, x / G, y / G, kind, rot=rot, valpos=valpos, hide_ref=True, refpos=(0, 0), bom=False, ds="")


def pwrflag(p):
    pwr_n[0] += 1
    ref = "#FLG%02d" % pwr_n[0]
    x, y = gp(p)
    sym(ref, "power:PWR_FLAG", x / G, y / G, "PWR_FLAG", valpos=(0, -1.6, None), hide_ref=True, refpos=(0, 0), bom=False, ds="")


# ---------------------------------------------------------------- J1 Raspberry Pi header
J1X, J1Y = 16, 24
sym("J1", "Connector_Generic:Conn_02x20_Odd_Even", J1X, J1Y, "RPi GPIO",
    "Connector_PinSocket_2.54mm:PinSocket_2x20_P2.54mm_Vertical",
    refpos=(0.5, -10.6, None), valpos=(0.5, 11.2, None))
conn = {17: "+3V3", 2: "+5V", 4: "+5V", 6: "GND", 9: "GND", 14: "GND", 20: "GND",
        25: "GND", 30: "GND", 34: "GND", 39: "GND", 8: "TXD", 10: "RXD"}
for n in range(1, 41):
    if n not in conn:
        nc("J1.%d" % n)


def stub(n, length=2):
    x, y = P("J1", str(n))
    d = -length if n % 2 else length
    end = (x / G + d, y / G)
    wire("J1.%d" % n, end)
    return end


# power pins: sideways power symbols
e2, e4 = stub(2), stub(4)
wire(e4, e2)
power("+5V", e2, "right")
e17 = stub(17)
power("+3V3", e17, "left")
for n in (6, 9, 14, 20, 25, 30, 34, 39):
    power("GND", stub(n), "right" if n % 2 == 0 else "left")
# PWR_FLAGs (connector pins are passive)
for i, k in enumerate(("+5V", "+3V3")):
    x0 = 29 + 8 * i
    power(k, (x0, 50))
    wire((x0, 50), (x0 + 3, 50))
    pwrflag((x0 + 3, 50))
power("GND", (47, 49))
pwrflag((47, 49))
# TXD / RXD labels
e8 = stub(8, 6)
label("TXD", e8)
e10 = stub(10, 6)
label("RXD", e10)
text("pin 8  = GPIO14 (UART TXD)\npin 10 = GPIO15 (UART RXD)", (J1X - 6, J1Y + 13), size=1.0)

# ---------------------------------------------------------------- RX opto U2 (PC817), mirrored: LED on loop side
U1X = U2X = 60
U2Y = 12
sym("U2", "Isolator:PC817", U2X, U2Y, "PC817", "Package_DIP:DIP-4_W7.62mm", mirror=True,
    refpos=(-1.2, -3.6, "right"), valpos=(-1.2, 4.3, "right"))
wire("U2.4", (55, 11), (55, 9))
power("+3V3", (55, 9))
sym("R6", "Device:R", 48, 14.5, "10k", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal",
    refpos=(0.8, -0.4), valpos=(0.8, 0.6))
wire("U2.3", (48, 13), (45, 13), (41, 13))
junction((48, 13), (45, 13))
label("RXD", (41, 13), 180)
wire("R6.2", (48, 16.5))
power("GND", (48, 16.5))
sym("TP2", "Connector:TestPoint", 45, 13, "RXD", "TestPoint:TestPoint_THTPad_D1.5mm_Drill0.7mm",
    refpos=(0.6, -2.6), valpos=(0.6, -1.8), bom=False)

# ---------------------------------------------------------------- TX opto U1 (H11D1), LED on Pi side
U1Y = 24
sym("U1", "Isolator:4N25", U1X, U1Y, "H11D1", "Package_DIP:DIP-6_W7.62mm",
    refpos=(-1.2, -4.0, "right"), valpos=(-1.2, 4.4, "right"), ds="https://www.onsemi.com/pdf/datasheet/h11d1-d.pdf")
nc("U1.6")
sym("R1", "Device:R", 52, 19.5, "180", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal",
    refpos=(-0.8, -0.4, "right"), valpos=(-0.8, 0.6, "right"))
wire("R1.1", (52, 17))
power("+5V", (52, 17))
wire("R1.2", (52, 23), "U1.1")
sym("Q1", "Transistor_BJT:2N3904", 51, 27, "2N3904", "Package_TO_SOT_THT:TO-92_Inline",
    refpos=(2, -0.4), valpos=(2, 0.6))
wire("Q1.3", "U1.2")
wire("Q1.1", (52, 30.5))
power("GND", (52, 30.5))
sym("R2", "Device:R", 45.5, 27, "2.2k", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal",
    rot=90, refpos=(0, -1.6, None), valpos=(0, 1.6, None))
wire("R2.2", (48, 27))
wire((48, 27), "Q1.2")
junction((48, 27))
sym("R3", "Device:R", 48, 30, "10k", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal",
    refpos=(-0.8, -0.4, "right"), valpos=(-0.8, 0.6, "right"))
wire((48, 27), "R3.1")
wire("R3.2", (48, 33))
power("GND", (48, 33))
wire("R2.1", (42, 27), (38, 27))
junction((42, 27))
label("TXD", (38, 27), 180)
sym("TP1", "Connector:TestPoint", 42, 27, "TXD", "TestPoint:TestPoint_THTPad_D1.5mm_Drill0.7mm",
    refpos=(0.6, -2.6), valpos=(0.6, -1.8), bom=False)
sym("TP3", "Connector:TestPoint", 40, 33, "GND", "TestPoint:TestPoint_THTPad_D1.5mm_Drill0.7mm",
    refpos=(0.6, -2.6), valpos=(0.6, -1.8), bom=False)
power("GND", (40, 33))

# ---------------------------------------------------------------- Loop side
YP, YS, YN = 8, 15, 31
sym("R5", "Device:R", 66, 12, "33R", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal",
    refpos=(0.8, -0.4), valpos=(0.8, 0.6))
wire("U2.1", (63, YP))
wire("R5.1", (66, YP))
wire("U2.2", (63, YS))
wire("R5.2", (66, YS))
sym("Q2", "Device:Q_NPN_ECB", 68, 25, "MJE340", "Package_TO_SOT_THT:TO-126-3_Vertical",
    refpos=(2, -0.4), valpos=(2, 0.6), ds="https://www.onsemi.com/pdf/datasheet/mje340-d.pdf")
wire("U1.5", (64, 24), (64, YS))
wire("Q2.2", (69, YS))
wire("U1.4", "Q2.3")
sym("R4", "Device:R", 66, 27.5, "100k", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal",
    refpos=(-0.6, 0.3, "right"), valpos=(-0.6, 1.3, "right"))
wire("R4.1", (66, 25))
junction((66, 25))
wire("R4.2", (66, YN))
wire("Q2.1", (69, YN))
sym("D1", "Device:D_TVS", 75, 23, "P6KE200CA", "Diode_THT:D_DO-15_P10.16mm_Horizontal", rot=270,
    refpos=(1.6, -0.4), valpos=(1.6, 0.6))
wire("D1.1", (75, YS))
wire("D1.2", (75, YN))
wire((63, YS), (64, YS), (66, YS), (69, YS), (75, YS))
junction((64, YS), (66, YS), (69, YS))
LX1, LX2 = 82, 102
for ref, x, y in (("D2", LX1, 12), ("D3", LX1, 26), ("D4", LX2, 12), ("D5", LX2, 26)):
    sym(ref, "Diode:1N4001", x, y, "1N4007", "Diode_THT:D_DO-41_SOD81_P7.62mm_Horizontal", rot=270,
        refpos=(1.6, -0.4), valpos=(1.6, 0.6))
for top, bot, x in (("D2", "D3", LX1), ("D4", "D5", LX2)):
    wire(top + ".1", (x, YP))
    wire(bot + ".2", (x, YN))
wire("D2.2", (LX1, 19), "D3.1")
junction((LX1, 19))
wire("D4.2", (LX2, 21), "D5.1")
junction((LX2, 21))
sym("F1", "Device:Fuse", 87.5, 19, "100mA F", "Fuse:Fuseholder_TR5_Littelfuse_No560_No460", rot=90,
    refpos=(0, -1.4, None), valpos=(0, 1.4, None))
sym("J2", "Connector:Screw_Terminal_01x02", 95, 19, "LOOP", "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal",
    refpos=(0.2, -1.6), valpos=(1.8, 0.6))
wire((LX1, 19), "F1.1")
wire("F1.2", "J2.1")
wire("J2.2", (91, 20), (91, 21), (LX2, 21))
wire((63, YP), (66, YP), (LX1, YP), (LX2, YP))
junction((66, YP), (LX1, YP))
wire((66, YN), (69, YN), (75, YN), (LX1, YN), (LX2, YN))
junction((69, YN), (75, YN), (LX1, YN))
label("LOOP+", (70, YP))
label("SENSE", (70, YS))
label("LOOP-", (77, YN))
label("AC1", (83, 19))
label("AC2", (97, 21))

# ---------------------------------------------------------------- decorations
dashline((U1X, 5.5), (U1X, 44))
text("ISOLATION BARRIER", (U1X, 44.6), size=1.5, bold=True, just="center")
text(">= 6 mm creepage, routed slot under U1 and U2", (U1X, 45.6), size=1.1, just="center")
rect((5, 5.5), (59.5, 44), "0 90 200 1")
rect((60.5, 5.5), (110, 44), "200 0 0 1")
text("RASPBERRY PI SIDE  (SELV 3.3 V / 5 V)", (5.5, 6.0), size=1.8, bold=True)
text("TELETYPE LOOP SIDE  -  120 V DC, HAZARDOUS", (61.5, 6.0), size=1.8, bold=True)
text("Serial: /dev/ttyAMA0 (PL011), 75 baud,\n5 data bits, no parity, 2 stop bits,\nITA2 / US-TTY Baudot.\nTXD idle high = loop closed (mark).", (30, 37), size=1.1)
text("TX: TXD high (mark) -> Q1 on -> U1 LED on -> U1/Q2 Darlington closes the loop.\n"
     "RX: loop current through R5 || U2 LED; U2 emitter follower drives RXD high at mark (~30 mA threshold).\n"
     "D1 clamps the selector-magnet inductive kick below the 300 V rating of U1 and Q2.\n"
     "U1 pin 6 (base) not connected.  Interface drop ~3.6 V at 60 mA.", (61.5, 34), size=1.1)
text("To Model 28 loop,\neither polarity:\n120V+ > 2k rheostat\n> keyboard contacts\n> selector magnets\n> J2 ... J2 > 120V-\nSet 60 mA at mark.", (88.6, 22.6), size=1.0)
for i, (x, y) in enumerate(((7, 51), (12, 51), (17, 51), (22, 51))):
    sym("H%d" % (i + 1), "Mechanical:MountingHole", x, y, "M2.5", "MountingHole:MountingHole_2.7mm_M2.5",
        refpos=(1.5, -0.4), valpos=(1.5, 0.6), hide_val=True, bom=False)
text("H1-H4: Raspberry Pi HAT mounting pattern (58 x 49 mm). Use NYLON M2.5 standoffs and screws:\n"
     "the Pi's mounting holes are grounded and two of them sit in the loop-side area.", (5.5, 54.5), size=1.1)

# ---------------------------------------------------------------- write
libs = sorted({s.split('(lib_id "')[1].split('"')[0] for s in items if s.startswith("(symbol")})
out = ['(kicad_sch (version 20231120) (generator "eeschema") (generator_version "8.0")',
       '(uuid "%s")' % ROOT, '(paper "A4")',
       '(title_block (title "Teletype Model 28 <-> Raspberry Pi 60 mA Loop Interface") (date "2026-11-23") (rev "A")'
       ' (comment 1 "Single neutral loop, half duplex, 75 baud Baudot") (comment 2 "Opto-isolated: U1 H11D1 (TX), U2 PC817 (RX)"))',
       "(lib_symbols"]
for l in libs:
    out.append(libsym(l)[0])
out.append(")")
out += items
out.append('(sheet_instances (path "/" (page "1")))')
out.append(")")
open(OUT, "w").write("\n".join(out) + "\n")
print("wrote", OUT, len(items), "items")
