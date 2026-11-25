#!/usr/bin/env python3
"""Generate tty28.kicad_pcb from tty28.net (exported from the schematic).

Run with KiCad's bundled Python:
  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 scripts/gen_pcb.py
"""
import os, re, sys, json
import pcbnew
from pcbnew import VECTOR2I, FromMM

HERE = os.path.dirname(os.path.abspath(__file__))
PRJ = os.path.dirname(HERE)
FPLIB = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints/"
OX, OY = 100.0, 50.0          # board top-left in KiCad coordinates
BW, BH = 65.0, 56.5           # Raspberry Pi HAT outline

sys.path.insert(0, HERE)
from layout import PLACE, TRACKS, VIAS, HV_NETS, SLOTS, ZONE_GND, SILK, KEEPOUTS, REFPOS


def P(x, y):
    return VECTOR2I(FromMM(OX + x), FromMM(OY + y))


# ------------------------------------------------------------------ netlist
net_txt = open(os.path.join(PRJ, "tty28.net")).read()
comps = {}
for m in re.finditer(r'\(comp \(ref "([^"]+)"\)\s*\(value "([^"]*)"\)\s*\(footprint "([^"]*)"\).*?\(tstamps "([^"]+)"\)\)', net_txt, re.S):
    comps[m.group(1)] = dict(value=m.group(2), fp=m.group(3), uuid=m.group(4))
padnet = {}
for m in re.finditer(r'\(net \(code "\d+"\) \(name "([^"]*)"\)(.*?)\)\s*(?=\(net |\)\s*\)\s*$)', net_txt, re.S):
    for r, p in re.findall(r'\(node \(ref "([^"]+)"\) \(pin "([^"]+)"\)', m.group(2)):
        padnet[(r, p)] = m.group(1)

board = pcbnew.BOARD()
ds = board.GetDesignSettings()
ds.SetBoardThickness(FromMM(1.6))
board.SetCopperLayerCount(2)

# net classes / clearances live in tty28.kicad_pro (HV class for loop nets)
nets = {}
for name in sorted(set(padnet.values())):
    ni = pcbnew.NETINFO_ITEM(board, name)
    board.Add(ni)
    nets[name] = ni
# ------------------------------------------------------------------ footprints
fps = {}
for ref, c in comps.items():
    lib, name = c["fp"].split(":")
    fp = pcbnew.FootprintLoad(FPLIB + lib + ".pretty", name)
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    fp.SetReference(ref)
    fp.SetValue(c["value"])
    fp.SetPath(pcbnew.KIID_PATH("/" + c["uuid"]))
    if ref not in PLACE:
        raise SystemExit("no placement for " + ref)
    pl = PLACE[ref]
    x, y, rot = pl[0], pl[1], pl[2]
    back = len(pl) > 3 and pl[3] == "B"
    board.Add(fp)
    fp.SetPosition(P(x, y))
    if back:
        fp.Flip(P(x, y), False)
    fp.SetOrientationDegrees(rot)
    for pad in fp.Pads():
        n = padnet.get((ref, pad.GetNumber()))
        if n:
            pad.SetNet(nets[n])
    fps[ref] = fp

# ------------------------------------------------------------------ outline (rounded rect, r=3)
def seg(a, b, layer=pcbnew.Edge_Cuts, w=0.1):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(P(*a)); s.SetEnd(P(*b))
    s.SetLayer(layer); s.SetWidth(FromMM(w))
    board.Add(s)


def arc3(start, mid, end, layer=pcbnew.Edge_Cuts, w=0.1):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_ARC)
    s.SetArcGeometry(P(*start), P(*mid), P(*end))
    s.SetLayer(layer); s.SetWidth(FromMM(w))
    board.Add(s)


R = 3.0
k = R * (1 - 0.70710678)
seg((R, 0), (BW - R, 0)); seg((BW, R), (BW, BH - R)); seg((BW - R, BH), (R, BH)); seg((0, BH - R), (0, R))
arc3((0, R), (k, k), (R, 0))
arc3((BW - R, 0), (BW - k, k), (BW, R))
arc3((BW, BH - R), (BW - k, BH - k), (BW - R, BH))
arc3((R, BH), (k, BH - k), (0, BH - R))

# isolation slots (milled, non-plated): stadium shapes on Edge.Cuts
for (x1, x2, y, w) in SLOTS:
    r = w / 2
    seg((x1, y - r), (x2, y - r)); seg((x1, y + r), (x2, y + r))
    arc3((x1, y - r), (x1 - r, y), (x1, y + r))
    arc3((x2, y - r), (x2 + r, y), (x2, y + r))

# ------------------------------------------------------------------ tracks / vias
LAYERS = {"F": pcbnew.F_Cu, "B": pcbnew.B_Cu}
for net, layer, width, pts in TRACKS:
    for a, b in zip(pts, pts[1:]):
        t = pcbnew.PCB_TRACK(board)
        t.SetStart(P(*a)); t.SetEnd(P(*b))
        t.SetWidth(FromMM(width)); t.SetLayer(LAYERS[layer])
        t.SetNet(nets[net])
        board.Add(t)
for net, (x, y), d, drill in VIAS:
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(P(x, y)); v.SetDrill(FromMM(drill)); v.SetWidth(FromMM(d))
    v.SetNet(nets[net])
    board.Add(v)

# ------------------------------------------------------------------ zones
def zone(net, layer, poly, clearance=0.3, min_w=0.2):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    if net:
        z.SetNet(nets[net])
    ol = z.Outline()
    ol.NewOutline()
    for x, y in poly:
        ol.Append(FromMM(OX + x), FromMM(OY + y))
    z.SetLocalClearance(FromMM(clearance))
    z.SetMinThickness(FromMM(min_w))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetThermalReliefGap(FromMM(0.3))
    z.SetThermalReliefSpokeWidth(FromMM(0.4))
    board.Add(z)
    return z


for layer, poly in ZONE_GND:
    zone("GND", LAYERS[layer], poly)

for poly in KEEPOUTS:
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetDoNotAllowTracks(True); z.SetDoNotAllowVias(True); z.SetDoNotAllowCopperPour(True)
    z.SetDoNotAllowPads(False); z.SetDoNotAllowFootprints(False)
    ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); ls.AddLayer(pcbnew.B_Cu)
    z.SetLayerSet(ls)
    ol = z.Outline(); ol.NewOutline()
    for x, y in poly:
        ol.Append(FromMM(OX + x), FromMM(OY + y))
    board.Add(z)

# ------------------------------------------------------------------ silkscreen
for item in SILK:
    kind = item[0]
    if kind == "text":
        _, s, (x, y), size, layer, bold = item[:6]
        just = item[6] if len(item) > 6 else "c"
        t = pcbnew.PCB_TEXT(board)
        t.SetText(s); t.SetPosition(P(x, y))
        t.SetTextSize(VECTOR2I(FromMM(size), FromMM(size)))
        t.SetTextThickness(FromMM(size * (0.2 if bold else 0.15)))
        t.SetLayer(pcbnew.F_SilkS if layer == "F" else pcbnew.B_SilkS)
        if layer == "B":
            t.SetMirrored(True)
        if just == "l":
            t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT)
        board.Add(t)
    elif kind == "line":
        _, a, b, w, layer = item
        seg(a, b, pcbnew.F_SilkS if layer == "F" else pcbnew.B_SilkS, w)
    elif kind == "dash":
        _, (x1, y), x2, w = item
        x = x1
        while x < x2:
            seg((x, y), (min(x + 1.5, x2), y), pcbnew.F_SilkS, w)
            x += 2.5

# reference / value text cleanup: refs small, values on fab only
for ref, fp in fps.items():
    fp.Value().SetVisible(False)
    r = fp.Reference()
    r.SetTextSize(VECTOR2I(FromMM(1.0), FromMM(1.0)))
    r.SetTextThickness(FromMM(0.15))
    if ref.startswith("H"):
        r.SetVisible(False)
    if ref in REFPOS:
        if REFPOS[ref] is None:
            r.SetVisible(False)
        else:
            x, y, ang = REFPOS[ref]
            r.SetPosition(P(x, y))
            r.SetTextAngleDegrees(ang)
            r.SetKeepUpright(True)


out = os.path.join(PRJ, "tty28.kicad_pcb")
board.SetFileName(out)
pcbnew.SaveBoard(out, board)
# reload so the project's net classes / rules apply, then refill zones
board = pcbnew.LoadBoard(out)
pcbnew.ZONE_FILLER(board).Fill(board.Zones())
pcbnew.SaveBoard(out, board)
fps = {fp.GetReference(): fp for fp in board.GetFootprints()}

# dump pads for planning
dump = {}
for ref, fp in fps.items():
    for pad in fp.Pads():
        p = pad.GetPosition()
        dump["%s.%s" % (ref, pad.GetNumber())] = [round(pcbnew.ToMM(p.x) - OX, 2), round(pcbnew.ToMM(p.y) - OY, 2), pad.GetNetname()]
json.dump(dump, open(os.path.join(HERE, "pads.json"), "w"), indent=0)
boxes = {}
for ref, fp in fps.items():
    bb = fp.GetBoundingBox(False, False)
    boxes[ref] = [round(pcbnew.ToMM(bb.GetLeft()) - OX, 2), round(pcbnew.ToMM(bb.GetTop()) - OY, 2),
                  round(pcbnew.ToMM(bb.GetRight()) - OX, 2), round(pcbnew.ToMM(bb.GetBottom()) - OY, 2)]
json.dump(boxes, open(os.path.join(HERE, "boxes.json"), "w"), indent=0)
print("saved", out)
