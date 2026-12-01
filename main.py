#!/usr/bin/env python3
"""Tiny Robot Coffee Buddy Art Jam — make.fun entry.

Draws one square 1024x1024 PNG of the cutest tiny robot buddy holding a
cup of coffee, and writes it to /output/entry.png.

Python 3, standard library only: the grading sandbox has no network and
may not have PIL, so the PNG is encoded by hand (zlib + struct) and the
picture is drawn with a small pixel rasterizer of my own (filled circles,
rounded rectangles, ellipses, capsules, arcs, triangles) rendered at 2x
supersampling and downsampled for clean anti-aliased edges.

The picture is fully deterministic: no randomness, no timestamps, no
environment input. Running it twice produces byte-identical output.
After writing, the program reads the file back and validates it against
the competition gate (a whole PNG, 1024x1024, at most 1 MiB) before
reporting success.

Design: a warm, cozy palette (cream, peach, terracotta, honey yellow).
The robot is the clear central subject — big round head with a glowing
antenna, a dark face screen with huge glossy eyes, rosy blush and a happy
smile, a warm orange body, and both little arms wrapped around a
steaming terracotta coffee cup with a latte heart. A soft glow, a rug,
coffee beans, hearts and sparkles fill the square frame like a game icon.
"""

import hashlib
import math
import os
import struct
import sys
import zlib

W = H = 1024          # output size in pixels
S = 2                 # supersampling factor for anti-aliasing
BW, BH = W * S, H * S
OUT_PATH = "/output/entry.png"
MAX_BYTES = 1_048_576  # 1 MiB cap from the rules

# ---------------------------------------------------------------- palette
INK      = (92, 58, 33)     # dark cocoa outline
CREAM    = (253, 247, 238)  # robot white metal
BODY     = (242, 166, 90)   # warm orange body
BELLY    = (252, 232, 200)  # pale belly panel
ACCENT   = (232, 131, 74)   # terracotta orange
HONEY    = (255, 201, 77)   # honey yellow
SCREEN   = (51, 65, 92)     # dark face screen
PUPIL    = (31, 42, 55)
BLUSH    = (242, 160, 160)  # rosy blush
CUP      = (182, 92, 58)    # terracotta mug
CUP_BAND = (251, 227, 192)  # cream mug band
COFFEE   = (90, 50, 32)     # dark coffee
LATTE    = (243, 217, 164)  # latte foam
STEAM    = (236, 202, 158)  # warm tan steam, readable on cream
BEAN     = (107, 66, 38)    # coffee bean brown
HEART    = (242, 139, 139)  # little heart pink
BG_TOP   = (246, 223, 184)  # warm cream sky
BG_BOT   = (239, 192, 138)  # peachy horizon
GLOW     = (252, 239, 214)  # soft glow behind the robot
RUG      = (233, 168, 111)  # cozy rug
SHADOW   = (201, 138, 82)   # soft floor shadow

# ---------------------------------------------------------------- framebuffer
buf = bytearray(BW * BH * 3)


def hspan(y, x0, x1, rgb):
    """Fill one horizontal span of the supersampled buffer."""
    if y < 0 or y >= BH:
        return
    x0 = max(x0, 0)
    x1 = min(x1, BW - 1)
    if x1 < x0:
        return
    n = x1 - x0 + 1
    base = y * BW * 3 + x0 * 3
    buf[base:base + n * 3] = bytes(rgb) * n


def _disc(cx, cy, r, rgb):
    """Filled circle, coordinates already in buffer space."""
    for y in range(cy - r, cy + r + 1):
        dy = y - cy
        dx = math.isqrt(max(0, r * r - dy * dy))
        hspan(y, cx - dx, cx + dx, rgb)


def disc(x, y, r, fill, outline=None, ow=0):
    """Filled circle in 1024-space coords, optional outline."""
    cx, cy, rr = int(round(x * S)), int(round(y * S)), int(round(r * S))
    if outline is not None and ow > 0:
        _disc(cx, cy, rr + int(round(ow * S)), outline)
    _disc(cx, cy, rr, fill)


def _rect(x0, y0, x1, y1, rgb):
    for y in range(y0, y1 + 1):
        hspan(y, x0, x1, rgb)


def _rrect(x0, y0, x1, y1, r, rgb):
    """Filled rounded rectangle, buffer-space coords."""
    _rect(x0 + r, y0, x1 - r, y1, rgb)
    _rect(x0, y0 + r, x1, y1 - r, rgb)
    _disc(x0 + r, y0 + r, r, rgb)
    _disc(x1 - r, y0 + r, r, rgb)
    _disc(x0 + r, y1 - r, r, rgb)
    _disc(x1 - r, y1 - r, r, rgb)


def rrect(x0, y0, x1, y1, r, fill, outline=None, ow=0):
    """Filled rounded rect in 1024-space coords, optional outline."""
    if outline is not None and ow > 0:
        o = int(round(ow * S))
        _rrect(x0 * S - o, y0 * S - o, x1 * S + o, y1 * S + o,
               int(round(r * S)) + o, outline)
    _rrect(x0 * S, y0 * S, x1 * S, y1 * S, int(round(r * S)), fill)


def ellipse(cx, cy, rx, ry, fill, outline=None, ow=0):
    """Filled ellipse in 1024-space coords, optional outline."""
    if outline is not None and ow > 0:
        _ellipse(cx * S, cy * S, int(round((rx + ow) * S)),
                 int(round((ry + ow) * S)), outline)
    _ellipse(cx * S, cy * S, int(round(rx * S)), int(round(ry * S)), fill)


def _ellipse(cx, cy, rx, ry, rgb):
    for y in range(cy - ry, cy + ry + 1):
        dy = y - cy
        t = 1.0 - (dy * dy) / float(ry * ry)
        if t < 0:
            continue
        dx = int(rx * math.sqrt(t))
        hspan(y, cx - dx, cx + dx, rgb)


def _capsule(x0, y0, x1, y1, r, rgb):
    """Thick line with round caps, buffer-space coords, one solid pass."""
    steps = max(2, int(math.hypot(x1 - x0, y1 - y0) / max(1.0, r / 1.5)) + 1)
    for i in range(steps + 1):
        t = i / steps
        _disc(int(round(x0 + (x1 - x0) * t)),
              int(round(y0 + (y1 - y0) * t)), int(round(r)), rgb)


def capsule(x0, y0, x1, y1, w, fill, outline=None, ow=0):
    """Thick line with round caps, in 1024-space coords.

    The outline is drawn as one solid thick pass first, then the fill
    pass on top, so the edge stays smooth instead of striped.
    """
    if outline is not None and ow > 0:
        _capsule(x0 * S, y0 * S, x1 * S, y1 * S,
                 (w / 2.0 + ow) * S, outline)
    _capsule(x0 * S, y0 * S, x1 * S, y1 * S, (w / 2.0) * S, fill)


def arc(cx, cy, r, a0_deg, a1_deg, tw, color):
    """Thick circular arc (angles in degrees, y grows downwards)."""
    steps = max(4, int(abs(a1_deg - a0_deg) / 4.0) + 1)
    for i in range(steps + 1):
        a = math.radians(a0_deg + (a1_deg - a0_deg) * i / steps)
        disc(cx + r * math.cos(a), cy + r * math.sin(a), tw / 2.0, color)


def triangle(p1, p2, p3, fill):
    """Filled triangle, 1024-space coords, scanline fill."""
    pts = sorted([(int(round(x * S)), int(round(y * S)))
                  for x, y in (p1, p2, p3)], key=lambda p: p[1])
    (x0, y0), (x1, y1), (x2, y2) = pts
    for y in range(y0, y2 + 1):
        if y < y1:
            xa = x0 if y1 == y0 else x0 + (x1 - x0) * (y - y0) / (y1 - y0)
            xb = x0 if y2 == y0 else x0 + (x2 - x0) * (y - y0) / (y2 - y0)
        else:
            xa = x1 if y2 == y1 else x1 + (x2 - x1) * (y - y1) / (y2 - y1)
            xb = x0 if y2 == y0 else x0 + (x2 - x0) * (y - y0) / (y2 - y0)
        hspan(y, int(min(xa, xb)), int(max(xa, xb)), fill)


def heart(cx, cy, s, fill):
    """Little heart centred at (cx, cy), size s, in 1024-space coords."""
    disc(cx - s * 0.32, cy - s * 0.18, s * 0.36, fill)
    disc(cx + s * 0.32, cy - s * 0.18, s * 0.36, fill)
    triangle((cx - s * 0.62, cy - s * 0.02),
             (cx + s * 0.62, cy - s * 0.02),
             (cx, cy + s * 0.72), fill)


def sparkle(cx, cy, s, color):
    """Four-point sparkle (a plus sign), 1024-space coords."""
    capsule(cx - s, cy, cx + s, cy, s * 0.28, color)
    capsule(cx, cy - s, cx, cy + s, s * 0.28, color)


# ---------------------------------------------------------------- scene
def draw_background():
    for y in range(BH):
        t = y / (BH - 1)
        r = int(BG_TOP[0] + (BG_BOT[0] - BG_TOP[0]) * t)
        g = int(BG_TOP[1] + (BG_BOT[1] - BG_TOP[1]) * t)
        b = int(BG_TOP[2] + (BG_BOT[2] - BG_TOP[2]) * t)
        base = y * BW * 3
        buf[base:base + BW * 3] = bytes((r, g, b)) * BW
    # soft glow behind the robot
    ellipse(512, 470, 380, 380, GLOW)
    # cozy rug + soft floor shadow
    ellipse(512, 912, 330, 66, RUG)
    ellipse(512, 872, 255, 40, SHADOW)


def draw_robot():
    # ---- feet (drawn first so the body overlaps their tops)
    ellipse(436, 772, 48, 24, ACCENT, outline=INK, ow=6)
    ellipse(588, 772, 48, 24, ACCENT, outline=INK, ow=6)

    # ---- body
    rrect(372, 528, 652, 748, 56, BODY, outline=INK, ow=7)
    rrect(410, 576, 614, 724, 40, BELLY, outline=INK, ow=4)
    disc(512, 608, 20, HONEY, outline=INK, ow=5)
    disc(506, 602, 6, (255, 236, 170))  # glint on the chest light

    # ---- arms reaching forward to hold the cup
    capsule(392, 600, 462, 706, 44, CREAM, outline=INK, ow=6)
    capsule(632, 600, 562, 706, 44, CREAM, outline=INK, ow=6)

    # ---- antenna (behind the head)
    capsule(512, 258, 512, 180, 12, ACCENT, outline=INK, ow=5)
    disc(512, 162, 26, HONEY, outline=INK, ow=6)
    disc(505, 155, 8, (255, 240, 190))

    # ---- ears
    disc(344, 385, 26, ACCENT, outline=INK, ow=6)
    disc(680, 385, 26, ACCENT, outline=INK, ow=6)

    # ---- head
    rrect(352, 250, 672, 520, 70, CREAM, outline=INK, ow=8)

    # ---- face screen with big glossy eyes
    rrect(388, 296, 636, 484, 44, SCREEN)
    ellipse(462, 388, 30, 42, (255, 255, 255))
    ellipse(562, 388, 30, 42, (255, 255, 255))
    disc(466, 394, 15, PUPIL)
    disc(566, 394, 15, PUPIL)
    disc(472, 382, 5, (255, 255, 255))
    disc(572, 382, 5, (255, 255, 255))
    # rosy blush cheeks
    ellipse(414, 452, 20, 12, BLUSH)
    ellipse(610, 452, 20, 12, BLUSH)
    # happy little smile
    arc(512, 428, 26, 20, 160, 9, (247, 233, 207))

    # ---- coffee cup, held front and centre
    ellipse(512, 780, 92, 16, ACCENT, outline=INK, ow=5)      # saucer
    disc(578, 712, 30, CUP, outline=INK, ow=6)                # handle ring
    disc(578, 712, 17, BODY)                                   # handle hole
    rrect(448, 648, 576, 772, 22, CUP, outline=INK, ow=7)      # mug
    rrect(448, 700, 576, 726, 8, CUP_BAND)                     # cream band
    ellipse(512, 652, 64, 14, COFFEE)                          # coffee top
    heart(512, 650, 13, LATTE)                                 # latte heart
    # little hands gripping the mug
    disc(452, 718, 20, CREAM, outline=INK, ow=5)
    disc(572, 718, 20, CREAM, outline=INK, ow=5)

    # ---- steam wisps curling up from the coffee: smooth wavy strokes
    # in a warm tan that stays readable against the cream belly and glow.
    for base_x, phase in ((482, 0.0), (544, 0.8)):
        pts = []
        for k in range(9):
            t = k / 8.0
            pts.append((base_x + 11 * math.sin(t * 2.6 + phase),
                        640 - t * 96))
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            capsule(ax, ay, bx, by, 11, STEAM)
        disc(pts[-1][0], pts[-1][1], 6, STEAM)  # soft puff at the top


def draw_decorations():
    # coffee beans
    ellipse(248, 700, 26, 36, BEAN)
    capsule(248, 672, 248, 728, 5, LATTE)
    ellipse(792, 636, 22, 32, BEAN)
    capsule(792, 612, 792, 660, 5, LATTE)
    # little hearts
    heart(238, 380, 26, HEART)
    heart(800, 420, 22, HEART)
    heart(742, 830, 18, HEART)
    # sparkles
    sparkle(300, 250, 16, HONEY)
    sparkle(742, 300, 13, HONEY)
    sparkle(826, 756, 14, HONEY)
    sparkle(196, 560, 11, HONEY)


# ---------------------------------------------------------------- PNG encode
def png_chunk(typ, data):
    out = struct.pack(">I", len(data)) + typ + data
    out += struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)
    return out


def encode_png(rgb):
    raw = b"".join(b"\x00" + bytes(rgb[y * W * 3:(y + 1) * W * 3])
                   for y in range(H))
    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n"
            + png_chunk(b"IHDR", ihdr)
            + png_chunk(b"IDAT", zlib.compress(raw, 9))
            + png_chunk(b"IEND", b""))


def downsample():
    """Average each 2x2 block of the supersampled buffer to 1024x1024."""
    out = bytearray(W * H * 3)
    for y in range(H):
        src0 = (2 * y) * BW * 3
        src1 = (2 * y + 1) * BW * 3
        dst = y * W * 3
        for x in range(W):
            i0 = src0 + x * 6
            i1 = src1 + x * 6
            o = dst + x * 3
            out[o] = (buf[i0] + buf[i0 + 3] + buf[i1] + buf[i1 + 3] + 2) // 4
            out[o + 1] = (buf[i0 + 1] + buf[i0 + 4] + buf[i1 + 1] + buf[i1 + 4] + 2) // 4
            out[o + 2] = (buf[i0 + 2] + buf[i0 + 5] + buf[i1 + 2] + buf[i1 + 5] + 2) // 4
    return out


def validate_png(path):
    """Read the written file back and check the gate: a whole PNG,
    1024x1024, at most 1 MiB. Raises SystemExit with an error otherwise."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        print("ERROR: not a PNG file", file=sys.stderr)
        sys.exit(1)
    w, h = struct.unpack(">II", data[16:24])
    if (w, h) != (W, H):
        print(f"ERROR: entry.png is {w}x{h}, must be 1024x1024",
              file=sys.stderr)
        sys.exit(1)
    if len(data) > MAX_BYTES:
        print(f"ERROR: entry.png is {len(data)} bytes, over the 1 MiB cap",
              file=sys.stderr)
        sys.exit(1)
    return len(data), hashlib.sha256(data).hexdigest()


def main():
    draw_background()
    draw_robot()
    draw_decorations()
    rgb = downsample()
    png = encode_png(rgb)
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "wb") as f:
        f.write(png)
    size, digest = validate_png(OUT_PATH)
    print(f"wrote {OUT_PATH}: {W}x{H}, {size} bytes, sha256 {digest}")


if __name__ == "__main__":
    main()
