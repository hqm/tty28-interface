#!/usr/bin/env python3
"""Planning preview: pads (colored by net), ratsnest, tracks, courtyards -> SVG."""
import json, os, sys, itertools
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import layout
pads = json.load(open(os.path.join(HERE, "pads.json")))
boxes = json.load(open(os.path.join(HERE, "boxes.json")))
S = 12
W, H = 65, 56.5
out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="-2 -2 %s %s"><rect x="-2" y="-2" width="100%%" height="100%%" fill="white"/>' % ((W + 4) * S, (H + 4) * S, W + 4, H + 4)]
out.append('<rect x="0" y="0" width="%s" height="%s" rx="3" fill="#0b3d16" />' % (W, H))
for x in range(0, 66, 5):
    out.append('<line x1="%d" y1="0" x2="%d" y2="%s" stroke="#1f5a2a" stroke-width="0.05"/>' % (x, x, H))
for y in range(0, 57, 5):
    out.append('<line x1="0" y1="%d" x2="%s" y2="%d" stroke="#1f5a2a" stroke-width="0.05"/>' % (y, W, y))
for ref, (l, t, r, b) in boxes.items():
    out.append('<rect x="%s" y="%s" width="%s" height="%s" fill="none" stroke="#e0e060" stroke-width="0.08"/>' % (l, t, r - l, b - t))
    out.append('<text x="%s" y="%s" font-size="1.1" fill="#ffff90">%s</text>' % (l + 0.2, t + 1.1, ref))
cols = {}
palette = ["#ff6060", "#60a0ff", "#ffa040", "#c060ff", "#40e0e0", "#ff60c0", "#a0ff60", "#ffffff", "#ffd700", "#ff8080", "#80ffd0", "#d0a0ff", "#ffb0b0", "#b0ffb0", "#90c0ff"]
nets = sorted({v[2] for v in pads.values() if v[2]})
for i, n in enumerate(nets):
    cols[n] = palette[i % len(palette)]
for net, layer, w, pts in layout.TRACKS:
    c = "#d04040" if layer == "F" else "#4060d0"
    out.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="%s" stroke-linecap="round" stroke-linejoin="round" opacity="0.9"/>' % (" ".join("%s,%s" % p for p in pts), c, w))
for net, (x, y), d, dr in layout.VIAS:
    out.append('<circle cx="%s" cy="%s" r="%s" fill="#c0c0c0"/>' % (x, y, d / 2))
# ratsnest: minimum spanning tree per net over pads
for n in nets:
    pts = [(v[0], v[1]) for v in pads.values() if v[2] == n]
    if n == "GND":
        continue
    done = [pts[0]]
    rest = pts[1:]
    while rest:
        a, b = min(((a, b) for a in done for b in rest), key=lambda ab: (ab[0][0] - ab[1][0]) ** 2 + (ab[0][1] - ab[1][1]) ** 2)
        out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="0.12" stroke-dasharray="0.4,0.3"/>' % (a[0], a[1], b[0], b[1], cols[n]))
        done.append(b); rest.remove(b)
for k, (x, y, n) in pads.items():
    c = cols.get(n, "#888")
    out.append('<circle cx="%s" cy="%s" r="0.75" fill="%s"/>' % (x, y, c))
    out.append('<text x="%s" y="%s" font-size="0.55" fill="black" text-anchor="middle">%s</text>' % (x, y + 0.2, k.split(".")[1]))
    out.append('<text x="%s" y="%s" font-size="0.6" fill="%s" text-anchor="middle">%s</text>' % (x, y + 1.5, c, n.lstrip("/").replace("Net-(", "").replace(")", "")[:8]))
out.append("</svg>")
open(os.path.join(HERE, "..", "build", "preview.svg"), "w").write("\n".join(out))
