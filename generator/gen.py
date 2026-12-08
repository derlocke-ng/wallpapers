#!/usr/bin/env python3
"""Generate the phoenix-desktop / kiwi-network wallpaper set.

Every design is built from code: the kiwi-network logo comes from the
kiwi-icons kit (kiwi_icon.py, same geometry and OKLCH colors as the app
icons), everything else is plain geometry. Change a number, re-run, done.

  python3 generator/gen.py                    # all wallpapers, 3840x2160
  python3 generator/gen.py --size 5120x2880   # any resolution / aspect ratio
  python3 generator/gen.py --only ripple      # one design family
  python3 generator/gen.py --svg-only         # skip PNG rendering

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
    c.add(logo(bx, by, 1.18 * S, "classic"))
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
    c.add(logo(bx, by, 1.12 * S, "night" if dark else "classic"))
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
    # network glyph, huge, in the core
    s = R * 0.33 / 12
    tri = [(cx, cy - 7 * s), (cx - 8 * s, cy + 7 * s), (cx + 8 * s, cy + 7 * s)]
    g.append(f'<polygon points="{pts(tri)}" stroke-width="{sw * 1.6:.1f}" stroke-linejoin="round" stroke-opacity="0.85"/>')
    g.append("</g>")
    c.add("".join(g))
    c.add("".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{1.9 * s:.1f}" fill="{bg}" stroke="{line}" stroke-width="{sw * 1.6:.1f}"/>' for x, y in tri))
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


def d_mesh(W, H, dark, seed=3):
    rnd = random.Random(seed)
    bg = ok(0.15, 0.03, 288) if dark else ok(0.975, 0.008, 290)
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
        t = x / W
        h = hue_lerp(320, 200, t)
        return ok(Lx, 0.12, h)

    out = []
    for a, b in edges:
        (x1, y1), (x2, y2) = P[a], P[b]
        ln = math.hypot(x2 - x1, y2 - y1)
        if ln > 3.2 * r:
            continue
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        fade = min(1, math.hypot(mx - lx, my - ly) / (0.7 * H))
        op = (0.42 if dark else 0.34) * (1 - 0.55 * fade)
        out.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{col(mx, my, 0.72 if dark else 0.58)}" '
                   f'stroke-opacity="{op:.2f}" stroke-width="{2 * u:.1f}"/>')
    for x, y in P:
        fade = min(1, math.hypot(x - lx, y - ly) / (0.7 * H))
        rr = (7 + 6 * (1 - fade)) * u
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{rr:.1f}" fill="{bg}" stroke="{col(x, y, 0.78 if dark else 0.55)}" '
                   f'stroke-opacity="{0.85 - 0.5 * fade:.2f}" stroke-width="{2.6 * u:.1f}"/>')
    # spokes from logo to nearest nodes
    d = np.hypot(P[:, 0] - lx, P[:, 1] - ly)
    for i in np.argsort(d)[:7]:
        x, y = P[i]
        ang = math.atan2(y - ly, x - lx)
        sx, sy = lx + math.cos(ang) * ls * 0.5, ly + math.sin(ang) * ls * 0.5
        out.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{x:.1f}" y2="{y:.1f}" stroke="{ok(0.72 if dark else 0.55, 0.14, NETWORK_HUE)}" '
                   f'stroke-opacity="0.55" stroke-width="{2.4 * u:.1f}" stroke-dasharray="{8 * u:.1f} {8 * u:.1f}"/>')
    c.add("".join(out))
    glow(c, lx, ly, ls * 1.25, ok(0.6, 0.16, NETWORK_HUE) if dark else ok(0.85, 0.08, NETWORK_HUE), 0.45 if dark else 0.5)
    c.add(logo(lx, ly, ls, "classic"))
    return c.svg()


SPECTRUM = [22, 50, 85, 150, 192, 240, 295]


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
        # reflection
        c.add(f'<g opacity="{0.16 if dark else 0.12}" transform="translate(0 {2 * cy + size * 1.12:.1f}) scale(1 -1)">{logo(x, cy, size, "classic", hue=h)}</g>')
    c.add(f'<rect x="0" y="{cy + size * 0.56:.1f}" width="{W}" height="{H - cy:.1f}" fill="{c.linear([(0, bg, 0.55), (0.35, bg, 0.95), (1, bg, 1)], 0, cy + size * 0.56, 0, cy + size * 1.4)}"/>')
    return c.svg()


RIPPLES = {  # name: (hue, tone)
    "violet": (295, 1.0), "ember": (50, 1.0), "teal": (192, 1.0), "crimson": (22, 1.0), "graphite": (255, 0.1),
}


def d_ripple(W, H, dark, hue, tone):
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
    c.add(logo(cx, cy, ls, "classic", hue=hue, tone=tone))
    return c.svg()


# ---------------------------------------------------------------- low-res / pixel (raster)
BAYER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16.0


def hex_rgb(hx):
    return tuple(int(hx[i:i + 2], 16) for i in (1, 3, 5))


def d_pixel(W, H, dark, out_png, seed=5):
    rnd = random.Random(seed)
    px = max(4, round(20 * H / 2160))         # size of one "pixel"
    w, h = math.ceil(W / px), math.ceil(H / px)
    horizon = int(h * 0.64)
    if dark:
        sky = [(0.15, 0.04, 285), (0.22, 0.07, 295), (0.32, 0.11, 315), (0.46, 0.15, 350), (0.66, 0.16, 40), (0.80, 0.14, 70)]
        sea = [(0.20, 0.05, 300), (0.12, 0.03, 285)]
    else:
        sky = [(0.80, 0.06, 265), (0.86, 0.06, 300), (0.90, 0.06, 340), (0.92, 0.08, 40), (0.94, 0.09, 75)]
        sea = [(0.82, 0.06, 290), (0.70, 0.07, 290)]
    sky_cols = [np.array(hex_rgb(ok(*s))) for s in sky]
    sea_cols = [np.array(hex_rgb(ok(*s))) for s in sea]
    img = np.zeros((h, w, 3), np.uint8)

    def banded(cols, t, x, y):
        n = len(cols) - 1
        v = min(max(t, 0), 0.9999) * n
        i = int(v)
        f = v - i
        return cols[i + 1] if f > BAYER[y % 4, x % 4] else cols[i]

    for y in range(h):
        for x in range(w):
            if y < horizon:
                img[y, x] = banded(sky_cols, (y / horizon) ** 1.25, x, y)
            else:
                img[y, x] = banded(sea_cols, (y - horizon) / (h - horizon), x, y)
    # stars / clouds
    if dark:
        for _ in range(int(w * h / 180)):
            x, y = rnd.randrange(w), rnd.randrange(int(horizon * 0.7))
            img[y, x] = hex_rgb(ok(0.95, 0.03, rnd.choice([80, 295, 220])))
    else:
        cloud = np.array(hex_rgb(ok(0.98, 0.015, 60)))
        for _ in range(7):
            cx0, cy0, ln = rnd.randrange(w), rnd.randrange(int(horizon * 0.15), int(horizon * 0.7)), rnd.randrange(10, 26)
            for dy, (a, b) in enumerate(((3, ln - 3), (0, ln))):
                img[cy0 + dy, max(0, cx0 + a):min(w, cx0 + b)] = cloud
    # the sun = kiwi network logo, rising, rendered small and hard-edged
    ls = int(h * 0.42) | 1
    tmp = os.path.join(ROOT, ".logo-tmp.png")
    svg = k.render("network", style="classic", hue=NETWORK_HUE if dark else 300, size=ls)
    subprocess.run(["rsvg-convert", "-w", str(ls), "-h", str(ls), "-o", tmp], input=svg.encode(), check=True)
    lg = np.asarray(Image.open(tmp).convert("RGBA"))
    os.remove(tmp)
    ox, oy = w // 2 - ls // 2, horizon - int(ls * 0.62)
    for y in range(ls):
        for x in range(ls):
            if lg[y, x, 3] > 140 and 0 <= oy + y < horizon and 0 <= ox + x < w:
                img[oy + y, ox + x] = lg[y, x, :3]
    # reflection stripes on the water
    refl = [np.array(hex_rgb(ok(0.80, 0.14, 300))), np.array(hex_rgb(ok(0.66, 0.15, 300)))] if dark else \
           [np.array(hex_rgb(ok(0.62, 0.14, 300))), np.array(hex_rgb(ok(0.72, 0.12, 300)))]
    for i, y in enumerate(range(horizon + 2, h, 3)):
        span = int(ls * 0.5 * (1 - (y - horizon) / (h - horizon) * 0.75))
        jit = rnd.randrange(-2, 3)
        img[y, max(0, w // 2 - span + jit):min(w, w // 2 + span + jit)] = refl[i % 2]
    # horizon line + birds (three pixel "v"s)
    img[horizon, :] = np.array(hex_rgb(ok(0.85, 0.12, 70) if dark else ok(0.6, 0.12, 300)))
    big = Image.fromarray(img).resize((w * px, h * px), Image.NEAREST).crop((0, 0, W, H))
    big.save(out_png, optimize=True)


# ---------------------------------------------------------------- driver
def jobs():
    out = []
    for mode in ("dark", "light"):
        dark = mode == "dark"
        out.append(("firebird-lowpoly", mode, lambda W, H, d=dark: d_lowpoly(W, H, d)))
        out.append(("firebird-line", mode, lambda W, H, d=dark: d_line(W, H, d)))
        for name, hue in (("violet", NETWORK_HUE), ("ember", 50)):
            out.append((f"kiwi-slice-{name}", mode, lambda W, H, d=dark, hh=hue: d_slice(W, H, d, hh)))
        out.append(("network-mesh", mode, lambda W, H, d=dark: d_mesh(W, H, d)))
        out.append(("kiwi-spectrum", mode, lambda W, H, d=dark: d_spectrum(W, H, d)))
        for name, (hue, tone) in RIPPLES.items():
            out.append((f"ripple-{name}", mode, lambda W, H, d=dark, hh=hue, tt=tone: d_ripple(W, H, d, hh, tt)))
        out.append(("pixel-dawn", mode, ("raster", dark)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", default="3840x2160")
    ap.add_argument("--out", default=ROOT)
    ap.add_argument("--only", help="substring filter on the wallpaper name")
    ap.add_argument("--svg-only", action="store_true")
    a = ap.parse_args(argv)
    W, H = (int(v) for v in a.size.lower().split("x"))
    res = f"{W}x{H}"
    svg_dir, png_dir = os.path.join(a.out, "svg"), os.path.join(a.out, res)
    os.makedirs(svg_dir, exist_ok=True)
    os.makedirs(png_dir, exist_ok=True)
    if not shutil.which("rsvg-convert"):
        sys.exit("rsvg-convert not found (Fedora: librsvg2-tools, Debian/Ubuntu: librsvg2-bin)")
    for name, mode, fn in jobs():
        if a.only and a.only not in name:
            continue
        base = f"{name}-{mode}"
        png = os.path.join(png_dir, base + ".png")
        if isinstance(fn, tuple):
            if not a.svg_only:
                d_pixel(W, H, fn[1], png)
                print("png", png)
            continue
        svg = fn(W, H)
        if res == "3840x2160":
            with open(os.path.join(svg_dir, base + ".svg"), "w") as fh:
                fh.write(svg)
        if not a.svg_only:
            subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H), "-o", png], input=svg.encode(), check=True)
            print("png", png)


if __name__ == "__main__":
    main()
