#!/usr/bin/env python3
"""Generate the phoenix-desktop / kiwi-network wallpaper set.

Every design is built from code: the kiwi-network logo comes from the
kiwi-icons kit (kiwi_icon.py, same geometry and OKLCH colors as the app
icons), everything else is plain geometry. Change a number, re-run, done.

  python3 generator/gen.py                    # all wallpapers, 3840x2160
  python3 generator/gen.py --size 5120x2880   # any resolution / aspect ratio
  python3 generator/gen.py --only ripple      # one design family
  python3 generator/gen.py --svg-only         # skip PNG rendering
  python3 generator/gen.py --apps             # per-app wallpapers (kiwi fox, updater, ...) into apps/
  python3 generator/gen.py --app kiwi-vault=vault   # same for any icon from the kit

Needs: python3, numpy, scipy, Pillow, rsvg-convert (librsvg2-tools / librsvg2-bin).
"""
from __future__ import annotations

import argparse
import math
import os
import random
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import Delaunay

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kiwi_icon as k  # noqa: E402

ROOT = os.path.dirname(HERE)
NETWORK_HUE = 295


def ok(L, C, h):
    return k.oklch_to_hex(L, C, h % 360)


def lerp(a, b, t):
    return a + (b - a) * t


def hue_lerp(a, b, t):
    d = ((b - a + 180) % 360) - 180
    return (a + d * t) % 360


def ramp(stops, t):
    """stops: list of (L, C, h); t in 0..1 -> hex."""
    t = min(1.0, max(0.0, t))
    n = len(stops) - 1
    i = min(int(t * n), n - 1)
    f = t * n - i
    (L1, C1, h1), (L2, C2, h2) = stops[i], stops[i + 1]
    return lerp(L1, L2, f), lerp(C1, C2, f), hue_lerp(h1, h2, f)


# ---------------------------------------------------------------- svg helpers
class Canvas:
    def __init__(self, w, h, bg):
        self.w, self.h = w, h
        self.u = h / 2160.0              # design unit: 1 at 4K height
        self.defs, self.body = [], []
        self.bg = bg
        self._id = 0

    def uid(self, p="g"):
        self._id += 1
        return f"{p}{self._id}"

    def add(self, s):
        self.body.append(s)

    def radial(self, stops, cx, cy, r):
        i = self.uid("rg")
        st = "".join(f'<stop offset="{o}" stop-color="{c}" stop-opacity="{a}"/>' for o, c, a in stops)
        self.defs.append(f'<radialGradient id="{i}" gradientUnits="userSpaceOnUse" cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}">{st}</radialGradient>')
        return f"url(#{i})"

    def linear(self, stops, x1, y1, x2, y2):
        i = self.uid("lg")
        st = "".join(f'<stop offset="{o}" stop-color="{c}" stop-opacity="{a}"/>' for o, c, a in stops)
        self.defs.append(f'<linearGradient id="{i}" gradientUnits="userSpaceOnUse" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}">{st}</linearGradient>')
        return f"url(#{i})"

    def svg(self):
        bg = f'<rect width="{self.w}" height="{self.h}" fill="{self.bg}"/>' if self.bg else ""
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}"><defs>{"".join(self.defs)}</defs>{bg}{"".join(self.body)}</svg>\n')


def logo(cx, cy, size, style="classic", hue=NETWORK_HUE, tone=1.0, accent=None, glyph="network"):
    svg = k.render(glyph, style=style, hue=hue, tone=tone, accent=accent, size=None)
    body = svg[svg.index("</title>") + 8: svg.rindex("</svg>")]
    return (f'<svg x="{cx - size / 2:.1f}" y="{cy - size / 2:.1f}" width="{size:.1f}" height="{size:.1f}" '
            f'viewBox="0 0 128 128">{body}</svg>')


def glow(c, cx, cy, r, color, alpha):
    fill = c.radial([(0, color, alpha), (0.45, color, alpha * 0.35), (1, color, 0)], cx, cy, r)
    c.add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}"/>')


def pts(points):
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in points)


def network_mark(cx, cy, r, stroke, sw, node_fill, node_stroke=None, node_r=None, op=1.0):
    """The kiwi network mark on its own: a triangle with a node on each corner."""
    v = [(cx + r * math.sin(math.radians(a)), cy - r * math.cos(math.radians(a))) for a in (0, 120, 240)]
    nr = node_r or r * 0.2
    ns = f' stroke="{node_stroke}" stroke-width="{sw:.1f}"' if node_stroke else ""
    return (f'<g opacity="{op}"><polygon points="{pts(v)}" fill="none" stroke="{stroke}" stroke-width="{sw:.1f}" stroke-linejoin="round"/>'
            + "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{nr:.1f}" fill="{node_fill}"{ns}/>' for x, y in v) + "</g>")


# ---------------------------------------------------------------- firebird geometry
def _dir(theta):  # theta in degrees from straight up, clockwise
    t = math.radians(theta)
    return math.sin(t), -math.cos(t)


def _feather(theta, r0, L, w, bend):
    """Leaf-shaped feather: centerline is a quadratic curve, returns (outline, spine, tip)."""
    bx, by = _dir(theta)
    B = (bx * r0, by * r0)
    cx_, cy_ = _dir(theta + bend * 0.4)
    C = (cx_ * (r0 + L * 0.55), cy_ * (r0 + L * 0.55))
    tx, ty = _dir(theta - bend)
    T = (tx * (r0 + L), ty * (r0 + L))
    n = 18
    spine, left, right = [], [], []
    for i in range(n + 1):
        s = i / n
        x = (1 - s) ** 2 * B[0] + 2 * (1 - s) * s * C[0] + s * s * T[0]
        y = (1 - s) ** 2 * B[1] + 2 * (1 - s) * s * C[1] + s * s * T[1]
        dx = 2 * (1 - s) * (C[0] - B[0]) + 2 * s * (T[0] - C[0])
        dy = 2 * (1 - s) * (C[1] - B[1]) + 2 * s * (T[1] - C[1])
        ln = math.hypot(dx, dy) or 1
        nx, ny = -dy / ln, dx / ln
        half = w * (math.sin(math.pi * s) ** 0.75) * (1 - 0.3 * s) / 2
        spine.append((x, y))
        left.append((x + nx * half, y + ny * half))
        right.append((x - nx * half, y - ny * half))
    return left + right[::-1], spine, T


def firebird(scale, cx, cy):
    """Stylised firebird: two raised wings, flame tail and crest around a round body.
    Returns list of dicts {outline, spine, tip, group} in canvas pixels."""
    r0 = 0.62
    raw = []
    n = 7
    for side in (1, -1):
        wing = []
        for i in range(n):
            f = i / (n - 1)
            theta = 28 + f * 78
            L = 1.0 + 1.6 * math.exp(-((f - 0.2) / 0.45) ** 2)
            w = 0.30 + 0.12 * (1 - f)
            wing.append((theta, r0, L, w, 10, "wing", side))
        raw += wing
        for theta, L, bend in ((158, 1.55, -8), (140, 1.05, -10)):
            raw.append((theta, r0, L, 0.24, bend, "tail", side))
        raw.append((16, r0, 0.62, 0.17, 6, "crest", side))
    raw.append((180, r0, 2.05, 0.28, 0, "tail", 1))
    raw.append((0, r0, 0.82, 0.2, 0, "crest", 1))
    out = []
    for theta, r, L, w, bend, group, side in raw:
        o, s, t = _feather(theta, r, L, w, bend)
        f = lambda p: (cx + side * p[0] * scale, cy + p[1] * scale)  # noqa: E731
        out.append({"outline": [f(p) for p in o], "spine": [f(p) for p in s], "tip": f(t), "group": group})
    return out


FIRE = [(0.90, 0.12, 88), (0.80, 0.16, 62), (0.68, 0.18, 35), (0.58, 0.17, 5), (0.50, 0.16, 320), (0.46, 0.14, 295)]
FIRE_LINE_DARK = [(0.93, 0.09, 88), (0.87, 0.13, 65), (0.80, 0.15, 38), (0.75, 0.15, 8), (0.73, 0.14, 330), (0.76, 0.12, 298)]
FIRE_LIGHT = [(0.80, 0.15, 80), (0.70, 0.17, 55), (0.60, 0.18, 32), (0.52, 0.17, 5), (0.46, 0.16, 325), (0.42, 0.14, 295)]


# ---------------------------------------------------------------- designs
def d_lowpoly(W, H, dark, seed=7):
    rnd = random.Random(seed)
    c = Canvas(W, H, None)
    u = c.u
    bx, by, S = W * 0.5, H * 0.53, 250 * u
    bird = firebird(S, bx, by)

    # point cloud: jittered grid + points along the feather outlines
    step = 120 * u
    P = []
    for gy in np.arange(-step, H + step * 1.5, step):
        for gx in np.arange(-step, W + step * 1.5, step):
            P.append((gx + rnd.uniform(-0.42, 0.42) * step, gy + rnd.uniform(-0.42, 0.42) * step))
    for f in bird:
        o = f["outline"]
        for i in range(0, len(o), 3):
            P.append(o[i])
        for i in range(3, len(f["spine"]) - 2, 5):
            P.append(f["spine"][i])
    for a in range(0, 360, 20):  # ring around the body
        P.append((bx + math.cos(math.radians(a)) * 0.66 * S, by + math.sin(math.radians(a)) * 0.66 * S))
    P = np.array(P)
    tri = Delaunay(P)

    # feather mask at 1/4 resolution
    q = 4
    mask = Image.new("L", (W // q + 1, H // q + 1), 0)
    md = ImageDraw.Draw(mask)
    for f in bird:
        md.polygon([(x / q, y / q) for x, y in f["outline"]], fill=255)
    md.ellipse([(bx - 0.62 * S) / q, (by - 0.62 * S) / q, (bx + 0.62 * S) / q, (by + 0.62 * S) / q], fill=255)
    mk = np.asarray(mask)
    reach = 3.3 * S

    polys = []
    for simplex in tri.simplices:
        tp = P[simplex]
        mx, my = tp.mean(axis=0)
        if mx < -step or my < -step or mx > W + step or my > H + step:
            continue
        inside = mk[int(min(max(my / q, 0), mk.shape[0] - 1)), int(min(max(mx / q, 0), mk.shape[1] - 1))] > 127
        d = math.hypot(mx - bx, my - by)
        j = rnd.uniform(-1, 1)
        if inside:
            L, C, h = ramp(FIRE if dark else FIRE_LIGHT, (d - 0.5 * S) / (reach - 0.5 * S))
            L += j * 0.035
        else:
            t = my / H
            g = max(0.0, 1 - d / (0.55 * H))
            if dark:
                L, C, h = lerp(0.215, 0.125, t) + 0.075 * g ** 1.6, lerp(0.055, 0.03, t) + 0.03 * g, hue_lerp(298, 285, t)
                h = hue_lerp(h, 330, g * 0.6)
                L += j * 0.02
            else:
                L, C, h = lerp(0.975, 0.915, t) - 0.01 * g, lerp(0.012, 0.03, t) + 0.02 * g, hue_lerp(300, 290, t)
                h = hue_lerp(h, 55, g * 0.8)
                L += j * 0.010
        col = ok(L, C, h)
        polys.append(f'<polygon points="{pts(tp)}" fill="{col}" stroke="{col}" stroke-width="1.2" stroke-linejoin="round"/>')
    c.add("".join(polys))
    glow(c, bx, by, 1.0 * S, ok(0.9, 0.1, 80) if dark else ok(1, 0, 0), 0.35 if dark else 0.6)
    ink = ok(0.30, 0.10, 35) if dark else ok(0.34, 0.11, 30)
    c.add(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="{0.47 * S:.1f}" fill="none" stroke="{ink}" stroke-opacity="0.35" stroke-width="{5 * u:.1f}"/>')
    c.add(network_mark(bx, by + 0.03 * S, 0.3 * S, ink, 9 * u, ink, node_r=0.1 * S))
    return c.svg()


def d_line(W, H, dark, seed=11):
    rnd = random.Random(seed)
    bg = ok(0.155, 0.035, 292) if dark else ok(0.972, 0.008, 80)
    c = Canvas(W, H, bg)
    u = c.u
    bx, by, S = W * 0.5, H * 0.53, 265 * u
    bird = firebird(S, bx, by)
    # vignette
    c.add(f'<rect width="{W}" height="{H}" fill="{c.radial([(0, ok(0.24, 0.07, 305) if dark else ok(1, 0, 0), 0.9), (1, bg, 0)], bx, by, 0.75 * H)}"/>')
    # background constellation
    nodes = []
    for _ in range(int(170 * (W * H) / (3840 * 2160))):
        x, y = rnd.uniform(0, W), rnd.uniform(0, H)
        if math.hypot(x - bx, y - by) < 3.4 * S:
            continue
        nodes.append((x, y))
    nodes = np.array(nodes)
    ink = ok(0.75, 0.06, 295) if dark else ok(0.45, 0.06, 295)
    if len(nodes) > 3:
        tri = Delaunay(nodes)
        edges = set()
        for s in tri.simplices:
            for a, b in ((s[0], s[1]), (s[1], s[2]), (s[0], s[2])):
                edges.add((min(a, b), max(a, b)))
        lines = []
        for a, b in edges:
            if np.hypot(*(nodes[a] - nodes[b])) < 300 * u:
                lines.append(f'M{nodes[a][0]:.1f} {nodes[a][1]:.1f}L{nodes[b][0]:.1f} {nodes[b][1]:.1f}')
        c.add(f'<path d="{"".join(lines)}" stroke="{ink}" stroke-opacity="{0.16 if dark else 0.14}" stroke-width="{1.6 * u:.2f}" fill="none"/>')
        c.add("".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{rnd.uniform(2.5, 5) * u:.1f}" fill="{ink}" fill-opacity="{0.45 if dark else 0.35}"/>' for x, y in nodes))

    stops = FIRE_LINE_DARK if dark else FIRE_LIGHT
    grad = c.radial([(o, ok(*ramp(stops, o)), 1) for o in (0, 0.2, 0.4, 0.6, 0.8, 1)], bx, by, 3.3 * S)
    sw = 4.4 * u
    out = []
    for f in bird:
        out.append(f'<path d="M{pts(f["outline"])}Z" fill="none" stroke="{grad}" stroke-width="{sw:.1f}" stroke-linejoin="round"/>')
        sp = f["spine"][2:-3]
        out.append(f'<polyline points="{pts(sp)}" fill="none" stroke="{grad}" stroke-width="{sw * 0.45:.1f}" stroke-opacity="0.7" stroke-linecap="round"/>')
    c.add("".join(out))
    # network edges between feather tips
    for group in ("wing",):
        for side_sel in (lambda p: p[0] > bx, lambda p: p[0] < bx):
            tips = [f["tip"] for f in bird if f["group"] == group and side_sel(f["tip"])]
            c.add(f'<polyline points="{pts(tips)}" fill="none" stroke="{grad}" stroke-width="{sw * 0.4:.1f}" stroke-opacity="0.55" stroke-dasharray="{6 * u:.1f} {10 * u:.1f}"/>')
    tips = [f["tip"] for f in bird]
    c.add("".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{9 * u:.1f}" fill="{bg}" stroke="{grad}" stroke-width="{sw * 0.8:.1f}"/>' for x, y in tips))
    c.add(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="{0.66 * S:.1f}" fill="{bg}" stroke="{grad}" stroke-width="{sw:.1f}"/>')
    c.add(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="{0.5 * S:.1f}" fill="none" stroke="{grad}" stroke-width="{sw * 0.45:.1f}" stroke-opacity="0.6" stroke-dasharray="{6 * u:.1f} {10 * u:.1f}"/>')
    c.add(network_mark(bx, by + 0.03 * S, 0.3 * S, grad, sw, bg, node_stroke=grad, node_r=0.1 * S))
    return c.svg()


def d_slice(W, H, dark, hue, text=True):
    bg = ok(0.155, 0.022, hue_lerp(hue, 295, 0.4)) if dark else ok(0.972, 0.012, hue)
    line = ok(0.78, 0.12, hue) if dark else ok(0.52, 0.12, hue)
    c = Canvas(W, H, bg)
    u = c.u
    cx, cy, R = W * 0.74, H * 0.5, 1.02 * H
    c.add(f'<rect width="{W}" height="{H}" fill="{c.radial([(0, ok(0.23, 0.06, hue) if dark else ok(1, 0, 0), 1), (1, bg, 0)], cx, cy, R * 1.1)}"/>')
    sw = 3.2 * u
    g = [f'<g fill="none" stroke="{line}" stroke-width="{sw:.1f}">']
    for rr, op in ((1.0, 0.55), (0.86, 0.75), (1.16, 0.18), (1.32, 0.09)):
        g.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R * rr:.1f}" stroke-opacity="{op}"/>')
    g.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R * 0.33:.1f}" stroke-opacity="0.75"/>')
    for i in range(12):  # seeds
        a = i * 30
        sx, sy = cx + math.sin(math.radians(a)) * R * 0.6, cy - math.cos(math.radians(a)) * R * 0.6
        g.append(f'<ellipse cx="{sx:.1f}" cy="{sy:.1f}" rx="{R * 0.035:.1f}" ry="{R * 0.06:.1f}" '
                 f'transform="rotate({a} {sx:.1f} {sy:.1f})" stroke-opacity="0.7"/>')
    for i in range(24):  # fibres
        a = math.radians(i * 15 + 7.5)
        g.append(f'<line x1="{cx + math.sin(a) * R * 0.38:.1f}" y1="{cy - math.cos(a) * R * 0.38:.1f}" '
                 f'x2="{cx + math.sin(a) * R * 0.8:.1f}" y2="{cy - math.cos(a) * R * 0.8:.1f}" stroke-opacity="0.16"/>')
    g.append("</g>")
    c.add("".join(g))
    # network mark, centered in the core and floating inside it (same gap to the ring on every side)
    core = R * 0.33
    c.add(network_mark(cx, cy, core * 0.66, line, sw * 1.6, bg, node_stroke=line, node_r=core * 0.17, op=0.9))
    if text:
        lx, ly, ls = W * 0.085, H * 0.5, 190 * u
        c.add(logo(lx + ls / 2, ly, ls, "classic", hue=hue))
        fg = ok(0.95, 0.02, hue) if dark else ok(0.22, 0.04, hue)
        muted = ok(0.72, 0.05, hue) if dark else ok(0.5, 0.05, hue)
        tx = lx + ls + 46 * u
        c.add(f'<text x="{tx:.1f}" y="{ly + 14 * u:.1f}" font-family="Inter, sans-serif" font-weight="300" '
              f'font-size="{120 * u:.1f}" letter-spacing="{-1 * u:.1f}" fill="{fg}">phoenix</text>')
        c.add(f'<text x="{tx + 4 * u:.1f}" y="{ly + 78 * u:.1f}" font-family="Inter, sans-serif" font-weight="500" '
              f'font-size="{34 * u:.1f}" letter-spacing="{6 * u:.1f}" fill="{muted}">POWERED BY KIWI NETWORK</text>')
    return c.svg()


MESHES = {  # name: (hue at left, hue at right, logo hue, rainbow sweep)
    "": (320, 200, NETWORK_HUE, False),          # the original: magenta -> blue
    "ember": (5, 85, 50, False),
    "forest": (115, 205, 150, False),
    "rose": (330, 30, 355, False),
    "rainbow": (0, 330, NETWORK_HUE, True),
    "rainbow-crimson": (0, 330, 22, True),
    "rainbow-ember": (0, 330, 50, True),
    "rainbow-honey": (0, 330, 85, True),
    "rainbow-forest": (0, 330, 150, True),
    "rainbow-teal": (0, 330, 192, True),
    "rainbow-ocean": (0, 330, 240, True),
}

# App wallpapers: icon id in kiwi-icons -> glyph in the kit. Each app gets ripple + mesh
# in its own color with its own icon. Any other glyph works via --app (see main()).
APPS = {
    "kiwi-fox": "fox", "kiwi-updater": "updater", "kiwi-killswitch": "killswitch", "kiwi-server": "server",
    "kiwi-cli-tools-desktop": "cli", "kiwi-pentesting": "pentesting", "kiwi-proxy": "proxy", "kiwi-os": "os",
    "kiwi-app": "mobile", "kiwi-mail": "mail", "kiwi-plugin": "plugin", "ensconce": "ensconce",
}


def app_jobs(apps):
    out = []
    for mode in ("dark", "light"):
        dark = mode == "dark"
        for icon, glyph in apps.items():
            h = k.APP_HUES[glyph]
            out.append((f"{icon}-ripple", mode, lambda W, H, d=dark, hh=h, g=glyph: d_ripple(W, H, d, hh, 1.0, g)))
            out.append((f"{icon}-mesh", mode, lambda W, H, d=dark, hh=h, g=glyph: d_mesh(W, H, d, hh + 40, hh - 60, hh, False, 3, g)))
    return out


def d_mesh(W, H, dark, h0=320, h1=200, logo_h=NETWORK_HUE, sweep=False, seed=3, glyph="network"):
    rnd = random.Random(seed)
    bh = hue_lerp(logo_h, 290, 0.5)
    bg = ok(0.15, 0.03, bh) if dark else ok(0.975, 0.008, bh)
    c = Canvas(W, H, bg)
    u = c.u
    lx, ly, ls = W * 0.5, H * 0.5, 400 * u
    # poisson-ish points
    P, r = [], 150 * u
    tries = 0
    while tries < 9000:
        tries += 1
        x, y = rnd.uniform(-r, W + r), rnd.uniform(-r, H + r)
        dc = math.hypot(x - lx, y - ly)
        if dc < ls * 0.9:
            continue
        rr = r * (0.75 + 0.9 * min(1, dc / (0.9 * H)))
        if all((x - a) ** 2 + (y - b) ** 2 > rr * rr for a, b in P):
            P.append((x, y))
    P = np.array(P)
    tri = Delaunay(P)
    edges = set()
    for s in tri.simplices:
        for a, b in ((s[0], s[1]), (s[1], s[2]), (s[0], s[2])):
            edges.add((min(a, b), max(a, b)))

    def col(x, y, Lx):
        t = min(1.0, max(0.0, x / W))
        h = h0 + (h1 - h0) * t if sweep else hue_lerp(h0, h1, t)
        return ok(Lx, 0.155, h)

    out = []
    for a, b in edges:
        (x1, y1), (x2, y2) = P[a], P[b]
        ln = math.hypot(x2 - x1, y2 - y1)
        if ln > 3.2 * r:
            continue
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        fade = min(1, math.hypot(mx - lx, my - ly) / (0.7 * H))
        op = (0.55 if dark else 0.48) * (1 - 0.5 * fade)
        out.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{col(mx, my, 0.72 if dark else 0.58)}" '
                   f'stroke-opacity="{op:.2f}" stroke-width="{2 * u:.1f}"/>')
    for x, y in P:
        fade = min(1, math.hypot(x - lx, y - ly) / (0.7 * H))
        rr = (7 + 6 * (1 - fade)) * u
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{rr:.1f}" fill="{bg}" stroke="{col(x, y, 0.78 if dark else 0.55)}" '
                   f'stroke-opacity="{0.85 - 0.5 * fade:.2f}" stroke-width="{2.6 * u:.1f}"/>')
    # spokes from the logo: the nearest node in each of 8 directions, so they go all the way round
    d = np.hypot(P[:, 0] - lx, P[:, 1] - ly)
    sector = (np.floor((np.degrees(np.arctan2(P[:, 1] - ly, P[:, 0] - lx)) + 22.5) % 360 / 45)).astype(int)
    spokes = []
    for sct in range(8):
        idx = np.where(sector == sct)[0]
        if len(idx):
            spokes.append(idx[np.argmin(d[idx])])
    for i in spokes:
        x, y = P[i]
        ang = math.atan2(y - ly, x - lx)
        sx, sy = lx + math.cos(ang) * ls * 0.5, ly + math.sin(ang) * ls * 0.5
        out.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{x:.1f}" y2="{y:.1f}" stroke="{ok(0.72 if dark else 0.55, 0.14, logo_h)}" '
                   f'stroke-opacity="0.55" stroke-width="{2.4 * u:.1f}" stroke-dasharray="{8 * u:.1f} {8 * u:.1f}"/>')
    c.add("".join(out))
    glow(c, lx, ly, ls * 1.25, ok(0.6, 0.16, logo_h) if dark else ok(0.85, 0.08, logo_h), 0.45 if dark else 0.5)
    c.add(logo(lx, ly, ls, "classic", hue=logo_h, glyph=glyph))
    return c.svg()


SPECTRUM = [22, 50, 85, 150, 192, 240, 295]


def d_wheel(W, H, dark):
    """12 network logos around the color wheel, linked to a hub logo in the middle."""
    bg = ok(0.155, 0.02, 290) if dark else ok(0.975, 0.006, 290)
    c = Canvas(W, H, bg)
    u = c.u
    cx, cy, R, size, hub = W * 0.5, H * 0.5, 0.355 * H, 180 * u, 330 * u
    c.add(f'<rect width="{W}" height="{H}" fill="{c.radial([(0, ok(0.22, 0.05, 300) if dark else ok(1, 0, 0), 1), (1, bg, 0)], cx, cy, 0.8 * H)}"/>')
    hues = [(NETWORK_HUE + 30 * i) % 360 for i in range(12)]
    spots = [(cx + R * math.sin(math.radians(30 * i)), cy - R * math.cos(math.radians(30 * i))) for i in range(12)]
    ring = ok(0.7, 0.04, 290) if dark else ok(0.6, 0.04, 290)
    c.add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R:.1f}" fill="none" stroke="{ring}" stroke-opacity="0.35" stroke-width="{2.4 * u:.1f}"/>')
    c.add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R * 1.32:.1f}" fill="none" stroke="{ring}" stroke-opacity="0.12" stroke-width="{2 * u:.1f}"/>')
    for (x, y), h in zip(spots, hues):  # spokes
        ang = math.atan2(y - cy, x - cx)
        x1, y1 = cx + math.cos(ang) * hub * 0.56, cy + math.sin(ang) * hub * 0.56
        x2, y2 = x - math.cos(ang) * size * 0.56, y - math.sin(ang) * size * 0.56
        c.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{ok(0.75 if dark else 0.6, 0.13, h)}" '
              f'stroke-opacity="0.6" stroke-width="{2.6 * u:.1f}" stroke-dasharray="{8 * u:.1f} {9 * u:.1f}" stroke-linecap="round"/>')
    for (x, y), h in zip(spots, hues):
        glow(c, x, y, size * 0.95, ok(0.65, 0.15, h) if dark else ok(0.9, 0.07, h), 0.3 if dark else 0.55)
        c.add(logo(x, y, size, "classic", hue=h))
    glow(c, cx, cy, hub * 1.2, ok(0.6, 0.16, NETWORK_HUE) if dark else ok(0.88, 0.07, NETWORK_HUE), 0.45 if dark else 0.6)
    c.add(logo(cx, cy, hub, "classic"))
    return c.svg()


def d_spectrum(W, H, dark):
    bg = ok(0.16, 0.02, 290) if dark else ok(0.975, 0.006, 290)
    c = Canvas(W, H, bg)
    u = c.u
    n = len(SPECTRUM)
    size, gap = 290 * u, 120 * u
    total = n * size + (n - 1) * gap
    x0, cy = (W - total) / 2 + size / 2, H * 0.5
    for i, h in enumerate(SPECTRUM):
        x = x0 + i * (size + gap)
        glow(c, x, cy, size * 0.95, ok(0.65, 0.15, h) if dark else ok(0.9, 0.07, h), 0.32 if dark else 0.55)
    for i, h in enumerate(SPECTRUM):
        x = x0 + i * (size + gap)
        c.add(logo(x, cy, size, "classic", hue=h))
    return c.svg()


RIPPLES = {  # name: (hue, tone) - the spectrum colors plus graphite
    "violet": (295, 1.0), "ember": (50, 1.0), "teal": (192, 1.0), "crimson": (22, 1.0),
    "honey": (85, 1.0), "forest": (150, 1.0), "ocean": (240, 1.0), "graphite": (255, 0.1),
}


def d_ripple(W, H, dark, hue, tone, glyph="network"):
    C = lambda x: x * max(tone, 0.08)  # noqa: E731
    bg = ok(0.15, C(0.022), hue_lerp(hue, 295, 0.35)) if dark else ok(0.972, C(0.012), hue)
    c = Canvas(W, H, bg)
    u = c.u
    cx, cy, ls = W * 0.5, H * 0.5, 470 * u
    c.add(f'<rect width="{W}" height="{H}" fill="{c.radial([(0, ok(0.26, C(0.08), hue) if dark else ok(0.995, C(0.004), hue), 1), (1, bg, 0)], cx, cy, 0.85 * H)}"/>')
    line = ok(0.78, C(0.11), hue) if dark else ok(0.55, C(0.11), hue)
    rings = []
    r, i, gap = ls * 0.66, 0, 70 * u
    while r < math.hypot(W, H) / 2:
        op = 0.62 * math.exp(-i / 4.2)
        rings.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" stroke-opacity="{op:.3f}"/>')
        r += gap
        gap *= 1.32
        i += 1
    c.add(f'<g fill="none" stroke="{line}" stroke-width="{3 * u:.1f}">{"".join(rings)}</g>')
    glow(c, cx, cy, ls * 1.1, ok(0.6, C(0.15), hue) if dark else ok(1, 0, 0), 0.4 if dark else 0.7)
    c.add(logo(cx, cy, ls, "classic", hue=hue, tone=tone, glyph=glyph))
    return c.svg()


# ---------------------------------------------------------------- driver
# ---------------------------------------------------------------- soft series
# Mid-tone wallpapers: "light" = mid (a colored-paper tone), "dark" = dim (a bit darker,
# never black). Kiwi fruit only: slices, seeds, halves. No logos, no text.
def soft_bg(dark, hue, chroma=0.055):
    return ok(0.31 if dark else 0.50, chroma * (0.85 if dark else 1.0), hue)


def soft_line(dark, hue):
    return ok(0.80 if dark else 0.92, 0.07 if dark else 0.045, hue)


def line_slice(cx, cy, R, line, sw, seeds=12, rot=0.0, outer=True, op=1.0):
    """A kiwi cross-section as line art: skin, flesh edge, fibres, seeds, core with rays."""
    g = [f'<g fill="none" stroke="{line}" stroke-width="{sw:.1f}" stroke-linecap="round" opacity="{op}">']
    rings = [(1.0, 0.6), (0.86, 0.85)] + ([(1.16, 0.2), (1.32, 0.1)] if outer else [])
    for rr, o in rings:
        g.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R * rr:.1f}" stroke-opacity="{o}"/>')
    g.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R * 0.33:.1f}" stroke-opacity="0.8"/>')
    for i in range(seeds):
        a = rot + i * 360 / seeds
        sx, sy = cx + math.sin(math.radians(a)) * R * 0.6, cy - math.cos(math.radians(a)) * R * 0.6
        g.append(f'<ellipse cx="{sx:.1f}" cy="{sy:.1f}" rx="{R * 0.035:.1f}" ry="{R * 0.06:.1f}" '
                 f'transform="rotate({a:.1f} {sx:.1f} {sy:.1f})" stroke-opacity="0.8"/>')
    for i in range(seeds * 2):  # fibres between the seeds
        a = math.radians(rot + (i + 0.5) * 180 / seeds)
        g.append(f'<line x1="{cx + math.sin(a) * R * 0.38:.1f}" y1="{cy - math.cos(a) * R * 0.38:.1f}" '
                 f'x2="{cx + math.sin(a) * R * 0.8:.1f}" y2="{cy - math.cos(a) * R * 0.8:.1f}" stroke-opacity="0.3"/>')
    for i in range(seeds):  # short rays inside the core
        a = math.radians(rot + i * 360 / seeds)
        g.append(f'<line x1="{cx + math.sin(a) * R * 0.1:.1f}" y1="{cy - math.cos(a) * R * 0.1:.1f}" '
                 f'x2="{cx + math.sin(a) * R * 0.26:.1f}" y2="{cy - math.cos(a) * R * 0.26:.1f}" stroke-opacity="0.35"/>')
    g.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R * 0.045:.1f}" stroke-opacity="0.6"/></g>')
    return "".join(g)


def fill_slice(cx, cy, R, hue, rot=0.0, dl=0.0, seeds=14, sw=1.0):
    """A kiwi cross-section as a flat, muted illustration."""
    skin, flesh, inner, core, ink = (ok(0.40 + dl, 0.07, hue_lerp(hue, 60, 0.25)), ok(0.66 + dl, 0.11, hue),
                                     ok(0.74 + dl, 0.10, hue), ok(0.90 + dl * 0.6, 0.035, hue), ok(0.24 + dl * 0.5, 0.05, hue))
    g = [f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R:.1f}" fill="{skin}"/>',
         f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R * 0.93:.1f}" fill="{flesh}"/>',
         f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R * 0.62:.1f}" fill="{inner}"/>',
         f'<g stroke="{core}" stroke-opacity="0.45" stroke-width="{sw * R * 0.012:.2f}" stroke-linecap="round">']
    for i in range(seeds * 2):
        a = math.radians(rot + (i + 0.5) * 180 / seeds)
        g.append(f'<line x1="{cx + math.sin(a) * R * 0.3:.1f}" y1="{cy - math.cos(a) * R * 0.3:.1f}" '
                 f'x2="{cx + math.sin(a) * R * 0.86:.1f}" y2="{cy - math.cos(a) * R * 0.86:.1f}"/>')
    g.append(f'</g><g fill="{ink}">')
    for i in range(seeds):
        a = rot + i * 360 / seeds
        for rr, k_ in ((0.47, 1.0), (0.36, 0.8)) if i % 2 == 0 else ((0.44, 1.0),):
            sx, sy = cx + math.sin(math.radians(a)) * R * rr, cy - math.cos(math.radians(a)) * R * rr
            g.append(f'<ellipse cx="{sx:.1f}" cy="{sy:.1f}" rx="{R * 0.022 * k_:.2f}" ry="{R * 0.043 * k_:.2f}" '
                     f'transform="rotate({a:.1f} {sx:.1f} {sy:.1f})"/>')
    g.append(f'</g><circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R * 0.24:.1f}" fill="{core}"/>')
    return "".join(g)


SOFT_SLICES = {"ember": 50, "kiwi": 128, "violet": 295, "teal": 192, "rose": 355, "honey": 85}


def d_soft_slice(W, H, dark, hue):
    """The giant line-art kiwi of Kiwi Slice, on a mid-tone ground, nothing else."""
    bg = soft_bg(dark, hue)
    c = Canvas(W, H, bg)
    cx, cy, R = W * 0.74, H * 0.5, 1.02 * H
    c.add(f'<rect width="{W}" height="{H}" fill="{c.radial([(0, ok(0.40 if dark else 0.60, 0.075, hue), 1), (1, bg, 0)], cx, cy, R * 1.15)}"/>')
    c.add(line_slice(cx, cy, R, soft_line(dark, hue), 4.4 * c.u))
    return c.svg()


def d_soft_duo(W, H, dark, h1=128, h2=50):
    """Two giant line-art kiwis overlapping from opposite corners."""
    bh = hue_lerp(h1, h2, 0.5)
    bg = soft_bg(dark, bh, 0.04)
    c = Canvas(W, H, bg)
    for (cx, cy, hue, rot) in ((W * 0.2, H * 1.02, h1, 8), (W * 0.83, H * -0.05, h2, 0)):
        R = 0.92 * H
        c.add(f'<rect width="{W}" height="{H}" fill="{c.radial([(0, ok(0.40 if dark else 0.60, 0.085, hue), 0.95), (1, bg, 0)], cx, cy, R * 1.25)}"/>')
    for (cx, cy, hue, rot) in ((W * 0.2, H * 1.02, h1, 8), (W * 0.83, H * -0.05, h2, 0)):
        c.add(line_slice(cx, cy, 0.92 * H, soft_line(dark, hue), 4.4 * c.u, rot=rot))
    return c.svg()


def d_soft_scatter(W, H, dark, seed=21):
    """Flat kiwi slices in many colors, scattered and cropped by the edges."""
    rnd = random.Random(seed)
    bg = soft_bg(dark, 300, 0.035)
    c = Canvas(W, H, bg)
    u = c.u
    hues = [128, 128, 50, 85, 150, 192, 22, 295, 355, 128, 240]
    placed, tries = [], 0
    while tries < 6000 and len(placed) < 46:
        tries += 1
        r = rnd.choice([330, 250, 200, 160, 130, 110, 90, 90]) * u
        x, y = rnd.uniform(-0.3 * r, W + 0.3 * r), rnd.uniform(-0.3 * r, H + 0.3 * r)
        if all(math.hypot(x - a, y - b) > (r + q) * 1.16 for a, b, q in placed):
            placed.append((x, y, r))
    dl = -0.10 if dark else 0.0
    for i, (x, y, r) in enumerate(sorted(placed, key=lambda t: -t[2])):
        c.add(f'<circle cx="{x + r * 0.05:.1f}" cy="{y + r * 0.07:.1f}" r="{r:.1f}" fill="#000" fill-opacity="0.13"/>')
        c.add(fill_slice(x, y, r, rnd.choice(hues), rot=rnd.uniform(0, 360), dl=dl, seeds=rnd.choice([12, 14, 16])))
    return c.svg()


def d_soft_hills(W, H, dark):
    """Dusk: a kiwi-slice sun setting behind hills that are kiwi halves lying face down."""
    top, low = (ok(0.30, 0.06, 285), ok(0.50, 0.10, 20)) if dark else (ok(0.50, 0.07, 280), ok(0.72, 0.10, 45))
    c = Canvas(W, H, top)
    u = c.u
    c.add(f'<rect width="{W}" height="{H}" fill="{c.linear([(0, top, 1), (0.55, ok(0.40 if dark else 0.60, 0.09, 340), 1), (1, low, 1)], 0, 0, 0, H * 0.78)}"/>')
    sx, sy, sr = W * 0.62, H * 0.60, 0.30 * H
    glow(c, sx, sy, sr * 2.4, ok(0.85, 0.11, 70), 0.42 if dark else 0.5)
    c.add(fill_slice(sx, sy, sr, 85, rot=10, dl=-0.03 if dark else 0.05, seeds=16))
    # hills, back to front: (center x, base y, radius x, radius y, hue, lightness)
    hills = [(0.20, 0.80, 0.42, 0.26, 300, 0.42), (0.86, 0.82, 0.36, 0.22, 320, 0.40), (0.50, 0.90, 0.40, 0.24, 280, 0.34),
             (0.05, 0.98, 0.34, 0.30, 275, 0.28), (0.97, 1.0, 0.40, 0.27, 285, 0.26), (0.55, 1.08, 0.50, 0.22, 270, 0.21)]
    for hx, hy, rx, ry, hue, L in hills:
        L = L - 0.07 if dark else L
        X, Y, RX, RY = hx * W, hy * H, rx * W, ry * H
        d = f"M{X - RX:.1f} {Y:.1f}A{RX:.1f} {RY:.1f} 0 0 1 {X + RX:.1f} {Y:.1f}L{X + RX:.1f} {H + 10}L{X - RX:.1f} {H + 10}Z"
        c.add(f'<path d="{d}" fill="{ok(L, 0.06, hue)}"/>')
        d2 = f"M{X - RX * 0.93:.1f} {Y:.1f}A{RX * 0.93:.1f} {RY * 0.9:.1f} 0 0 1 {X + RX * 0.93:.1f} {Y:.1f}"
        c.add(f'<path d="{d2}" fill="none" stroke="{ok(L + 0.16, 0.08, hue)}" stroke-opacity="0.55" stroke-width="{3 * u:.1f}"/>')
    return c.svg()


def d_soft_seeds(W, H, dark, hue=128):
    """Kiwi seeds in a sunflower spiral, growing out of one corner."""
    bg = soft_bg(dark, hue, 0.05)
    c = Canvas(W, H, bg)
    u = c.u
    cx, cy = W * 0.70, H * 0.46
    c.add(f'<rect width="{W}" height="{H}" fill="{c.radial([(0, ok(0.42 if dark else 0.63, 0.09, hue), 1), (1, bg, 0)], cx, cy, H * 1.0)}"/>')
    light, ink = soft_line(dark, hue), ok(0.20 if dark else 0.27, 0.05, hue)
    c.add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{120 * u:.1f}" fill="{light}" fill-opacity="0.9"/>')
    out, golden = [], math.pi * (3 - math.sqrt(5))
    for i in range(8, 3400):
        r = 34 * u * math.sqrt(i) * 1.5
        a = i * golden
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        if x < -60 * u or y < -60 * u or x > W + 60 * u or y > H + 60 * u:
            continue
        k_ = 0.75 + 1.1 * min(1.0, r / (1.6 * H))
        op = max(0.10, 0.95 - 0.62 * r / (0.9 * H))
        out.append(f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{11 * u * k_:.1f}" ry="{22 * u * k_:.1f}" fill="{ink if i % 3 else light}" '
                   f'fill-opacity="{op:.2f}" transform="rotate({math.degrees(a) + 90:.1f} {x:.1f} {y:.1f})"/>')
    c.add("".join(out))
    return c.svg()


def soft_jobs(mode, dark):
    out = [(f"soft-kiwi-slice-{n}", mode, lambda W, H, d=dark, hh=h: d_soft_slice(W, H, d, hh)) for n, h in SOFT_SLICES.items()]
    out += [("soft-kiwi-duo", mode, lambda W, H, d=dark: d_soft_duo(W, H, d)),
            ("soft-kiwi-scatter", mode, lambda W, H, d=dark: d_soft_scatter(W, H, d)),
            ("soft-kiwi-hills", mode, lambda W, H, d=dark: d_soft_hills(W, H, d)),
            ("soft-kiwi-seeds", mode, lambda W, H, d=dark: d_soft_seeds(W, H, d))]
    return out


def jobs():
    out = []
    for mode in ("dark", "light"):
        dark = mode == "dark"
        out.append(("firebird-lowpoly", mode, lambda W, H, d=dark: d_lowpoly(W, H, d)))
        out.append(("firebird-line", mode, lambda W, H, d=dark: d_line(W, H, d)))
        for name, hue in (("violet", NETWORK_HUE), ("ember", 50)):
            out.append((f"kiwi-slice-{name}", mode, lambda W, H, d=dark, hh=hue: d_slice(W, H, d, hh)))
        for name, (h0, h1, lh, sw) in MESHES.items():
            out.append((f"network-mesh{'-' + name if name else ''}", mode,
                        lambda W, H, d=dark, a=h0, b=h1, l=lh, s=sw: d_mesh(W, H, d, a, b, l, s)))
        out.append(("kiwi-spectrum", mode, lambda W, H, d=dark: d_spectrum(W, H, d)))
        out.append(("kiwi-wheel", mode, lambda W, H, d=dark: d_wheel(W, H, d)))
        for name, (hue, tone) in RIPPLES.items():
            out.append((f"ripple-{name}", mode, lambda W, H, d=dark, hh=hue, tt=tone: d_ripple(W, H, d, hh, tt)))
        out += soft_jobs(mode, dark)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", default="3840x2160")
    ap.add_argument("--out", default=ROOT)
    ap.add_argument("--only", help="substring filter on the wallpaper name")
    ap.add_argument("--svg-only", action="store_true")
    ap.add_argument("--apps", action="store_true", help="build the per-app wallpapers (into apps/) instead of the main set")
    ap.add_argument("--app", metavar="ICON=GLYPH", action="append", default=[],
                    help="per-app wallpapers for any kit glyph, e.g. --app kiwi-vault=vault (implies --apps)")
    a = ap.parse_args(argv)
    W, H = (int(v) for v in a.size.lower().split("x"))
    res = f"{W}x{H}"
    if not shutil.which("rsvg-convert"):
        sys.exit("rsvg-convert not found (Fedora: librsvg2-tools, Debian/Ubuntu: librsvg2-bin)")
    if a.app:
        out_root, todo = os.path.join(a.out, "apps"), app_jobs(dict(x.split("=", 1) for x in a.app))
    elif a.apps:
        out_root, todo = os.path.join(a.out, "apps"), app_jobs(APPS)
    else:
        out_root, todo = a.out, jobs()
    svg_dir, png_dir = os.path.join(out_root, "svg"), os.path.join(out_root, res)
    os.makedirs(svg_dir, exist_ok=True)
    os.makedirs(png_dir, exist_ok=True)
    for name, mode, fn in todo:
        if a.only and a.only not in name:
            continue
        base = f"{name}-{mode}"
        png = os.path.join(png_dir, base + ".png")
        svg = fn(W, H)
        if res == "3840x2160":
            with open(os.path.join(svg_dir, base + ".svg"), "w") as fh:
                fh.write(svg)
        if not a.svg_only:
            subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H), "-o", png], input=svg.encode(), check=True)
            print("png", png)


if __name__ == "__main__":
    main()
