#!/usr/bin/env python3
"""Astral Age — pilot video generator.

Draws an original 80s New Age space-magic fantasy video procedurally with
PIL (no borrowed art, no real people), synthesises an original synth-pad
score with numpy, and muxes both into video.mp4 with ffmpeg.

    python3 make_video.py            # full 48 s render, 720x1280 @ 24 fps
    python3 make_video.py --seconds 2 --scale 0.5   # smoke test

8 shots of 6 s. Stills land mid-shot, so every shot is composed to look
good at its midpoint.
"""
import argparse
import math
import os
import random
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 720, 1280
BW, BH = 800, 1422          # overscan base, for slow zooms / pans
FPS = 24
DUR = 48
SHOT = 6
N_SHOTS = 8
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SR = 44100


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def vgrad(w, h, stops):
    """Vertical gradient; stops = [(pos0..1, (r,g,b)), ...]."""
    ys = np.linspace(0, 1, h)
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    for x in range(len(stops) - 1):
        p0, c0 = stops[x]
        p1, c1 = stops[x + 1]
        m = (ys >= p0) & (ys <= p1)
        t = np.clip((ys[m] - p0) / max(p1 - p0, 1e-6), 0, 1)[:, None]
        c0a = np.array(c0, dtype=float)
        c1a = np.array(c1, dtype=float)
        arr[m] = (c0a + (c1a - c0a) * t)[:, None, :].astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def glow_disc(size, color, core=0.25):
    """Soft radial glow sprite, RGBA."""
    y, x = np.mgrid[0:size, 0:size]
    r = np.sqrt((x - size / 2) ** 2 + (y - size / 2) ** 2) / (size / 2)
    a = np.clip(1 - r, 0, 1) ** 2
    a = np.where(r < core, 1.0, a)
    arr = np.zeros((size, size, 4), dtype=np.uint8)
    arr[..., 0], arr[..., 1], arr[..., 2] = color
    arr[..., 3] = (a * 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def star_layer(w, h, seed, n=260, bright=10):
    rng = random.Random(seed)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(n):
        x, y = rng.uniform(0, w), rng.uniform(0, h)
        r = rng.uniform(0.6, 2.2)
        c = rng.choice([(255, 255, 255), (200, 220, 255), (255, 230, 200),
                        (220, 190, 255)])
        a = rng.randint(90, 255)
        d.ellipse([x - r, y - r, x + r, y + r], fill=c + (a,))
    for _ in range(bright):  # sparkle crosses
        x, y = rng.uniform(0, w), rng.uniform(0, h * 0.7)
        s = rng.uniform(5, 14)
        c = (255, 255, 255, 230)
        d.line([x - s, y, x + s, y], fill=c, width=1)
        d.line([x, y - s, x, y + s], fill=c, width=1)
    return layer


def twinkles(seed, n=14, ymax=0.75):
    rng = random.Random(seed)
    return [(rng.uniform(0, BW), rng.uniform(0, BH * ymax),
             rng.uniform(8, 26), rng.uniform(0.5, 1.6),
             rng.uniform(0, 6.28)) for _ in range(n)]


def ground(base, y0, c_top, c_bot):
    d = ImageDraw.Draw(base)
    for y in range(y0, BH):
        t = (y - y0) / max(BH - y0, 1)
        d.line([(0, y), (BW, y)], fill=lerp(c_top, c_bot, t))


def chrome_sun(cx, cy, r):
    """A chrome disc: horizontal bands of bright/dark metal + glow rim."""
    bands = [(255, 250, 235), (210, 210, 225), (140, 150, 180),
             (235, 235, 245), (90, 95, 130), (250, 245, 230),
             (160, 165, 200), (255, 252, 240)]
    sun = Image.new("RGB", (BW, BH), (0, 0, 0))
    sd = ImageDraw.Draw(sun)
    for i, col in enumerate(bands):
        y0 = cy - r + 2 * r * i / len(bands)
        y1 = cy - r + 2 * r * (i + 1) / len(bands)
        sd.rectangle([cx - r, y0, cx + r, y1], fill=col)
    mask = Image.new("L", (BW, BH), 0)
    md = ImageDraw.Draw(mask)
    md.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    return sun, mask


def traveller(h=430, rim=(150, 220, 255), cloak=(24, 18, 48),
              staff=False, glow_color=(120, 200, 255)):
    """Hooded traveller silhouette, RGBA. Reused across shots."""
    w = int(h * 0.52)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = w // 2
    # cloak: wide hooded robe, wavy hem
    hem_y = h - 8
    pts = [(cx - w * 0.26, h * 0.34), (cx - w * 0.12, h * 0.16),
           (cx, h * 0.13), (cx + w * 0.12, h * 0.16),
           (cx + w * 0.26, h * 0.34),
           (cx + w * 0.34, hem_y - 22), (cx + w * 0.22, hem_y),
           (cx + w * 0.08, hem_y - 14), (cx, hem_y),
           (cx - w * 0.08, hem_y - 14), (cx - w * 0.22, hem_y),
           (cx - w * 0.34, hem_y - 22)]
    d.polygon(pts, fill=cloak + (255,))
    # hood
    d.ellipse([cx - w * 0.17, h * 0.015, cx + w * 0.17, h * 0.20],
              fill=cloak + (255,))
    # face shadow (dark, no features)
    d.ellipse([cx - w * 0.105, h * 0.075, cx + w * 0.105, h * 0.175],
              fill=(4, 3, 10, 255))
    # two faint star-eyes
    d.ellipse([cx - w * 0.055, h * 0.115, cx - w * 0.02, h * 0.135],
              fill=(190, 230, 255, 255))
    d.ellipse([cx + w * 0.02, h * 0.115, cx + w * 0.055, h * 0.135],
              fill=(190, 230, 255, 255))
    # rim light on the cloak's right edge
    d.line([(cx + w * 0.26, h * 0.36), (cx + w * 0.34, hem_y - 22)],
           fill=rim + (255,), width=3)
    d.line([(cx + w * 0.12, h * 0.17), (cx + w * 0.26, h * 0.36)],
           fill=rim + (255,), width=3)
    d.arc([cx - w * 0.17, h * 0.015, cx + w * 0.17, h * 0.20],
          start=-50, end=55, fill=rim + (255,), width=3)
    if staff:
        sx = cx + w * 0.38
        d.line([(sx, h * 0.05), (sx, hem_y)], fill=(200, 170, 120, 255),
               width=6)
        orb = glow_disc(90, glow_color).resize((90, 90))
        img.alpha_composite(orb, (int(sx - 45), int(h * 0.05 - 45)))
        d.ellipse([sx - 11, h * 0.05 - 11, sx + 11, h * 0.05 + 11],
                  fill=(255, 255, 255, 255))
    return img


def rune_ring(d, cx, cy, r, color, n=24, width=5):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=width)
    d.ellipse([cx - r * 0.82, cy - r * 0.82, cx + r * 0.82, cy + r * 0.82],
              outline=color, width=3)
    for i in range(n):
        a = 2 * math.pi * i / n
        x0, y0 = cx + math.cos(a) * r * 0.88, cy + math.sin(a) * r * 0.88
        x1, y1 = cx + math.cos(a) * r * 0.97, cy + math.sin(a) * r * 0.97
        d.line([(x0, y0), (x1, y1)], fill=color, width=3)
        # small glyph: dot + dash just outside the ring
        gx, gy = cx + math.cos(a) * r * 1.06, cy + math.sin(a) * r * 1.06
        d.ellipse([gx - 3, gy - 3, gx + 3, gy + 3], fill=color)


def crystals(d, rng, y_base, n=14):
    for _ in range(n):
        x = rng.uniform(30, BW - 30)
        wdt = rng.uniform(26, 70)
        hgt = rng.uniform(90, 300)
        col = rng.choice([(150, 200, 255), (190, 160, 255), (120, 230, 220),
                          (230, 180, 255)])
        pts = [(x - wdt / 2, y_base), (x, y_base - hgt), (x + wdt / 2, y_base)]
        d.polygon(pts, fill=col)
        d.line([(x, y_base - hgt), (x + wdt / 2, y_base)],
               fill=(255, 255, 255), width=2)
        d.line([(x, y_base - hgt), (x - wdt / 2, y_base)],
               fill=(255, 255, 255), width=1)


def nebula_blobs(base, seed, blobs):
    """Soft coloured clouds: draw ellipses on a layer, blur, composite."""
    rng = random.Random(seed)
    layer = Image.new("RGBA", (BW, BH), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for (cx, cy, rx, ry, col, a) in blobs:
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=col + (a,))
    layer = layer.filter(ImageFilter.GaussianBlur(90))
    base.alpha_composite(layer)


# ---------------------------------------------------------------- shots
def shot1():
    base = vgrad(BW, BH, [(0, (10, 4, 38)), (0.45, (74, 24, 110)),
                          (0.75, (150, 60, 130)), (1, (30, 10, 60))])
    base = base.convert("RGBA")
    nebula_blobs(base, 1, [(200, 300, 320, 180, (190, 90, 220), 90),
                           (600, 500, 300, 200, (90, 120, 255), 80),
                           (400, 180, 260, 140, (255, 120, 180), 70)])
    base.alpha_composite(star_layer(BW, BH, 11))
    glow = glow_disc(700, (200, 160, 255))
    base.alpha_composite(glow, (50, 210))
    sun, mask = chrome_sun(400, 560, 250)
    base.paste(sun, (0, 0), mask)
    ground(base, 1050, (40, 16, 70), (8, 4, 20))
    # horizon shimmer
    d = ImageDraw.Draw(base)
    d.line([(0, 1050), (BW, 1050)], fill=(255, 180, 240, 160), width=3)
    # small clean title, top centre
    font = ImageFont.truetype(FONT, 64)
    title = "A S T R A L   A G E"
    tw = d.textlength(title, font=font)
    glow_layer = Image.new("RGBA", (BW, BH), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_layer)
    gd.text(((BW - tw) / 2, 130), title, font=font, fill=(255, 220, 160, 255))
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(6))
    base.alpha_composite(glow_layer)
    d.text(((BW - tw) / 2, 130), title, font=font, fill=(255, 240, 210, 255))
    return base


def shot2():
    base = vgrad(BW, BH, [(0, (4, 8, 40)), (0.5, (30, 30, 96)),
                          (0.8, (90, 50, 130)), (1, (16, 8, 40))])
    base = base.convert("RGBA")
    nebula_blobs(base, 2, [(150, 260, 300, 160, (120, 90, 230), 80),
                           (650, 420, 280, 170, (80, 160, 255), 70)])
    base.alpha_composite(star_layer(BW, BH, 22))
    d = ImageDraw.Draw(base)
    for cx, cy, r, col in [(180, 260, 70, (240, 240, 250)),
                           (620, 200, 95, (255, 235, 200))]:
        g = glow_disc(2 * r + 120, col)
        base.alpha_composite(g, (int(cx - r - 60), int(cy - r - 60)))
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
        d.ellipse([cx - r * 0.7, cy - r * 0.7, cx - r * 0.2, cy - r * 0.2],
                  fill=(255, 255, 255))
    ground(base, 980, (26, 20, 70), (6, 4, 22))
    crystals(d, random.Random(23), 1180)
    return base


def shot3():
    base = vgrad(BW, BH, [(0, (8, 4, 40)), (0.5, (60, 20, 110)),
                          (1, (12, 4, 30))])
    base = base.convert("RGBA")
    nebula_blobs(base, 3, [(400, 320, 340, 200, (200, 90, 220), 80)])
    base.alpha_composite(star_layer(BW, BH, 33))
    ground(base, 1000, (50, 20, 90), (10, 4, 26))
    d = ImageDraw.Draw(base)
    cx, cy = 400, 1120
    rune_ring(d, cx, cy, 300, (140, 240, 255), n=28)
    rune_ring(d, cx, cy, 210, (255, 140, 230), n=20, width=4)
    g = glow_disc(700, (120, 200, 255))
    base.alpha_composite(g, (50, 770))
    return base


def shot4():
    base = vgrad(BW, BH, [(0, (6, 4, 44)), (0.45, (70, 30, 120)),
                          (0.8, (160, 70, 140)), (1, (20, 8, 50))])
    base = base.convert("RGBA")
    nebula_blobs(base, 4, [(200, 300, 320, 190, (190, 90, 220), 90),
                           (620, 560, 300, 190, (90, 140, 255), 80),
                           (420, 180, 240, 130, (255, 120, 190), 60)])
    base.alpha_composite(star_layer(BW, BH, 44))
    d = ImageDraw.Draw(base)
    # chrome monoliths: two-tone faces + neon top edge
    for x, wdt, hgt, dark, light in [
            (90, 130, 520, (150, 155, 185), (215, 220, 240)),
            (300, 100, 700, (110, 115, 150), (165, 170, 205)),
            (560, 150, 600, (170, 175, 205), (230, 235, 250))]:
        d.polygon([(x, 1080), (x, 1080 - hgt), (x + wdt // 2, 1080 - hgt),
                   (x + wdt // 2, 1080)], fill=dark)
        d.polygon([(x + wdt // 2, 1080), (x + wdt // 2, 1080 - hgt),
                   (x + wdt, 1080 - hgt), (x + wdt, 1080)], fill=light)
        d.line([(x, 1080 - hgt), (x + wdt, 1080 - hgt)],
               fill=(255, 255, 255), width=3)
        d.line([(x + wdt // 2, 1080 - hgt), (x + wdt // 2, 1080)],
               fill=(255, 255, 255, 140), width=2)
    # glow behind the floating pyramid
    g = glow_disc(420, (170, 200, 255))
    base.alpha_composite(g, (190, 270))
    # floating pyramid
    px, py, s = 400, 480, 210
    d.polygon([(px, py - s), (px - s, py + s * 0.7), (px + s, py + s * 0.7)],
              fill=(190, 195, 220))
    d.polygon([(px, py - s), (px, py + s * 0.7), (px + s, py + s * 0.7)],
              fill=(120, 125, 165))
    d.line([(px, py - s), (px, py + s * 0.7)], fill=(255, 255, 255), width=3)
    ground(base, 1080, (36, 16, 70), (8, 4, 22))
    crystals(d, random.Random(44), 1180, n=6)
    return base


def shot5():
    base = vgrad(BW, BH, [(0, (4, 4, 36)), (0.5, (50, 20, 110)),
                          (1, (14, 6, 34))])
    base = base.convert("RGBA")
    nebula_blobs(base, 5, [(400, 300, 340, 200, (180, 100, 230), 85),
                           (180, 620, 240, 150, (90, 140, 255), 70)])
    base.alpha_composite(star_layer(BW, BH, 55))
    d = ImageDraw.Draw(base)
    cx, cy, r = 400, 620, 300
    # swirling portal interior
    for i in range(9):
        rr = r * (0.15 + 0.09 * i)
        col = [(60, 30, 120), (120, 60, 180), (200, 90, 200),
               (90, 140, 255)][i % 4]
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=col)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(230, 240, 255),
              width=14)
    d.ellipse([cx - r - 26, cy - r - 26, cx + r + 26, cy + r + 26],
              outline=(140, 200, 255), width=4)
    g = glow_disc(760, (150, 120, 255))
    base.alpha_composite(g, (20, 240))
    ground(base, 1080, (40, 18, 80), (8, 4, 22))
    return base


def shot6():
    base = vgrad(BW, BH, [(0, (20, 6, 60)), (0.5, (90, 30, 130)),
                          (1, (10, 4, 30))])
    base = base.convert("RGBA")
    d = ImageDraw.Draw(base)
    cx, cy = 400, 640
    for i in range(14):
        rr = 60 + i * 52
        t = i / 14
        col = lerp((255, 220, 160), (90, 60, 200), t)
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=col, width=10)
    # spiral arms
    for k in range(3):
        pts = []
        for a in range(0, 720, 6):
            rad = math.radians(a + k * 120)
            rr = 60 + a * 0.9
            pts.append((cx + math.cos(rad) * rr, cy + math.sin(rad) * rr))
        d.line(pts, fill=(255, 240, 200), width=5)
    g = glow_disc(500, (255, 200, 140))
    base.alpha_composite(g, (150, 390))
    base.alpha_composite(star_layer(BW, BH, 66))
    return base


def shot7():
    base = vgrad(BW, BH, [(0, (6, 6, 44)), (0.5, (60, 24, 110)),
                          (1, (12, 4, 30))])
    base = base.convert("RGBA")
    nebula_blobs(base, 7, [(400, 300, 330, 190, (200, 100, 220), 85),
                           (160, 640, 220, 140, (90, 150, 255), 70)])
    base.alpha_composite(star_layer(BW, BH, 77))
    d = ImageDraw.Draw(base)
    cx, cy = 400, 700
    # orbiting sigils
    for i in range(8):
        a = 2 * math.pi * i / 8
        x, y = cx + math.cos(a) * 320, cy + math.sin(a) * 320
        g = glow_disc(110, (150, 220, 255))
        base.alpha_composite(g, (int(x - 55), int(y - 55)))
        d.ellipse([x - 16, y - 16, x + 16, y + 16],
                  outline=(220, 240, 255), width=3)
        d.line([x - 28, y, x + 28, y], fill=(220, 240, 255), width=2)
        d.line([x, y - 28, x, y + 28], fill=(220, 240, 255), width=2)
    ground(base, 1080, (44, 18, 84), (8, 4, 22))
    return base


def shot8():
    base = vgrad(BW, BH, [(0, (16, 10, 50)), (0.45, (120, 50, 110)),
                          (0.75, (230, 130, 120)), (1, (40, 14, 50))])
    base = base.convert("RGBA")
    nebula_blobs(base, 8, [(200, 300, 320, 180, (255, 150, 160), 80),
                           (600, 480, 300, 190, (255, 200, 120), 70)])
    base.alpha_composite(star_layer(BW, BH, 88))
    glow = glow_disc(700, (255, 190, 140))
    base.alpha_composite(glow, (50, 210))
    sun, mask = chrome_sun(400, 560, 250)
    base.paste(sun, (0, 0), mask)
    ground(base, 1050, (50, 20, 60), (10, 4, 20))
    d = ImageDraw.Draw(base)
    d.line([(0, 1050), (BW, 1050)], fill=(255, 200, 170, 160), width=3)
    # stars aligning: a bright arc of stars above the sun
    for i in range(7):
        a = math.pi * (0.12 + 0.76 * i / 6)
        x, y = 400 + math.cos(a) * 390, 560 - math.sin(a) * 390
        g = glow_disc(60, (255, 240, 200))
        base.alpha_composite(g, (int(x - 30), int(y - 30)))
        d.ellipse([x - 7, y - 7, x + 7, y + 7], fill=(255, 255, 255))
    return base


SHOT_BUILDERS = [shot1, shot2, shot3, shot4, shot5, shot6, shot7, shot8]

# traveller placement per shot: (height, x_center, y_bottom, staff?)
TRAVELLER = {
    0: (300, 400, 1200, False),
    1: (250, 400, 1180, False),
    2: (270, 400, 1200, False),
    4: (280, 400, 1200, False),
    5: (200, 400, 900, False),
    6: (300, 400, 1200, True),
    7: (300, 400, 1200, False),
}

# per-shot twinkle layers
TWINKS = {i: twinkles(100 + i) for i in range(N_SHOTS)}


def make_audio(path, seconds):
    """Original synth pad: Am9-Fmaj7-Cmaj7-G, arpeggio + low drone."""
    t = np.arange(int(SR * seconds)) / SR
    chords = [
        [110.00, 130.81, 164.81, 196.00, 246.94],   # Am9
        [87.31, 110.00, 130.81, 164.81],           # Fmaj7
        [130.81, 164.81, 196.00, 246.94],          # Cmaj7
        [98.00, 123.47, 146.83, 185.00],           # G
    ]
    chord_len = seconds / len(chords)
    sig = np.zeros_like(t)
    for ci, freqs in enumerate(chords):
        start = ci * chord_len
        seg = (t >= start) & (t < start + chord_len)
        lt = t[seg] - start
        env = np.minimum(1, lt / 2.0) * np.minimum(1, (chord_len - lt) / 2.0)
        env = np.clip(env, 0, 1) ** 1.5
        for f in freqs:
            for h, g in [(1, 1.0), (2, 0.35), (3, 0.15)]:
                sig[seg] += g * np.sin(2 * np.pi * f * h * t[seg]) * env
    # soft pentatonic arpeggio
    arp = [440.0, 523.25, 587.33, 659.25, 783.99, 880.0]
    rng = np.random.RandomState(7)
    step = 0.5
    for i in range(int(seconds / step)):
        f = arp[rng.randint(0, len(arp))]
        s0 = i * step
        m = (t >= s0) & (t < s0 + 1.6)
        lt = t[m] - s0
        sig[m] += 0.22 * np.exp(-lt * 2.2) * np.sin(2 * np.pi * f * t[m])
    # low drone
    sig += 0.18 * np.sin(2 * np.pi * 55.0 * t)
    sig /= np.max(np.abs(sig)) * 1.25
    left = (sig * 32767).astype(np.int16)
    right = (np.roll(sig, 220) * 32767).astype(np.int16)
    stereo = np.stack([left, right], axis=1)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(stereo.tobytes())


# precomputed glow sprites reused every frame (cheap animation)
WHITE_GLOW = {s: glow_disc(s, (255, 255, 255)) for s in (24, 32, 48, 64, 96)}
FOOT_GLOW = glow_disc(160, (140, 200, 255))


def render_frame(shot, t_shot, bases, sprites, ow, oh):
    """Assemble one frame at overscan size, then scale to output."""
    base = bases[shot]
    # slow zoom-in + tiny pan
    zoom = 1.0 + 0.05 * (t_shot / SHOT)
    cw, ch = int(BW / zoom), int(BH / zoom)
    x0 = (BW - cw) // 2 + int(8 * math.sin(t_shot * 0.4 + shot))
    y0 = (BH - ch) // 2
    frame = base.crop((x0, y0, x0 + cw, y0 + ch)).resize((ow, oh),
                                                         Image.BILINEAR)
    sx, sy = ow / BW, oh / BH
    # twinkling stars
    for (x, y, s, f, ph) in TWINKS[shot]:
        a = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(2 * math.pi * f * t_shot + ph))
        key = min(WHITE_GLOW, key=lambda k: abs(k - 2 * s))
        g = WHITE_GLOW[key]
        # fade by scaling alpha through a copy
        ga = g.copy()
        alpha = ga.split()[3].point(lambda v: int(v * a))
        ga.putalpha(alpha)
        px, py = int(x * sx - key // 2), int(y * sy - key // 2)
        frame.alpha_composite(ga, (px, py))
    # traveller with gentle bob
    if shot in TRAVELLER:
        hgt, cx, ybot, staff = TRAVELLER[shot]
        spr = sprites[(shot, staff)]
        bob = int(6 * math.sin(2 * math.pi * 0.5 * t_shot))
        wdt = int(spr.width * hgt / spr.height)
        spr_r = spr.resize((wdt, hgt))
        px = int(cx * sx - wdt / 2)
        py = int(ybot * sy - hgt + bob)
        frame.alpha_composite(spr_r, (px, py))
        # soft glow at the traveller's feet (faint, mostly hidden)
        fg = FOOT_GLOW.copy()
        alpha = fg.split()[3].point(lambda v: int(v * 0.45))
        fg.putalpha(alpha)
        frame.alpha_composite(fg,
                              (int(cx * sx - 80), int(ybot * sy - 70)))
    return frame.convert("RGB")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=DUR)
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--out", default=os.path.join(HERE, "video.mp4"))
    ap.add_argument("--no-audio", action="store_true")
    args = ap.parse_args()

    seconds = args.seconds
    ow, oh = int(W * args.scale), int(H * args.scale)
    n_frames = int(seconds * FPS)
    print(f"rendering {n_frames} frames at {ow}x{oh}, {seconds}s", flush=True)

    print("building shot bases ...", flush=True)
    bases = [b() for b in SHOT_BUILDERS]
    sprites = {}
    for shot, (hgt, cx, ybot, staff) in TRAVELLER.items():
        rim = (255, 200, 140) if shot == 7 else (150, 220, 255)
        sprites[(shot, staff)] = traveller(hgt, rim=rim, staff=staff)

    audio_path = os.path.join(HERE, "audio.wav")
    if not args.no_audio:
        print("synthesising audio ...", flush=True)
        make_audio(audio_path, seconds)

    cmd = ["ffmpeg", "-v", "error", "-y"]
    if not args.no_audio:
        cmd += ["-i", audio_path]
    cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{ow}x{oh}",
            "-r", str(FPS), "-i", "-"]
    if not args.no_audio:
        cmd += ["-map", "0:a", "-map", "1:v"]
    else:
        cmd += ["-map", "0:v"]
    cmd += ["-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
            "-r", str(FPS)]
    if not args.no_audio:
        cmd += ["-c:a", "aac", "-b:a", "128k", "-shortest"]
    cmd += [args.out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for fi in range(n_frames):
            t = fi / FPS
            shot = min(int(t // SHOT), N_SHOTS - 1)
            frame = render_frame(shot, t - shot * SHOT, bases, sprites,
                                 ow, oh)
            proc.stdin.write(frame.tobytes())
            if fi % 240 == 0:
                print(f"  frame {fi}/{n_frames}", flush=True)
    finally:
        proc.stdin.close()
        proc.wait()
    if proc.returncode != 0:
        sys.exit(f"ffmpeg failed with {proc.returncode}")
    print("wrote", args.out, os.path.getsize(args.out), "bytes")


if __name__ == "__main__":
    main()
