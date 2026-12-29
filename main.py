#!/usr/bin/env python3
"""Never Met That Sofa -- one guilty cat, one ruined sofa, nothing else.

A single 1024x1024 poster-style illustration drawn entirely with the
Python standard library: a tiny supersampling (2x) span rasterizer plus
a hand-written PNG encoder (zlib + struct). No Pillow, no third-party
packages (the grader has none).

The whole joke is one moment, readable in a thumbnail: a GIANT orange
cat fills the right two-thirds of the frame, sitting bolt upright on
the rug in front of a saturated teal sofa, airplane ears flat, pupils
slammed to the far corner AWAY from the damage, worried brows, tiny
wavy mouth -- clearly denying everything. Behind it on the left, the
sofa tells the truth with exactly two big, simple pieces of evidence:
a cat-shaped dent pressed into the back cushion (ears and curled tail
in the imprint, medium teal, never a black second cat) and one huge
tear down the armrest with cream foam bursting out. A single foam
clump stuck to the cat's paw is the only small detail. No text, no
lamp, no plant, no paw-print trail, no sweat drops -- nothing competes
with the cat's face.

Output: $MAKEFUN_OUTPUT_DIR/entry.png  (fallback /output/entry.png)
"""

import math
import os
import struct
import zlib

OUT = 1024          # final image size
SS = 2              # supersampling factor
W = H = OUT * SS    # raster size

# ---------------------------------------------------------------- palette
INK = (62, 38, 26)          # warm dark outline
WALL_TOP = (253, 236, 205)
WALL_BOT = (248, 212, 164)
ARCH = (246, 194, 134)      # warm peach arch framing the scene
ARCH_IN = (251, 221, 174)
FLOOR = (183, 116, 66)
FLOOR_D = (158, 96, 52)
RUG = (172, 54, 44)
RUG_IN = (192, 68, 52)
SHADOW = (128, 52, 40)      # contact shadow on the rug
TEAL_DK = (10, 70, 72)      # sofa outline / deepest shade
TEAL = (13, 128, 124)       # sofa body, saturated
TEAL_MID = (27, 172, 160)   # back cushions (bright, so the dent's
                            # darker teal silhouette stands out)
TEAL_LT = (45, 184, 168)    # seat cushions
TEAL_PALE = (150, 226, 208)  # cushion light
DENT = (27, 136, 129)       # pressed hollow: one clear step darker
                            # than the cushion, unmistakably still teal
                            # (any darker and it reads as a second cat)
DENT_CORE = (22, 120, 115)  # deepest part of the hollow, still teal
DENT_RIM = (186, 238, 220)  # light on the cushion's raised lip
ORANGE = (247, 145, 38)
ORANGE_D = (219, 107, 23)
ORANGE_LT = (255, 176, 84)
CREAM = (255, 241, 214)
FOAM = (255, 242, 208)
FOAM_SH = (236, 218, 182)
PINK = (246, 152, 162)
NOSE = (233, 108, 124)
WOOD = (122, 82, 48)
WHITE = (255, 255, 255)


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


# ---------------------------------------------------------------- canvas
class Canvas:
    """RGB raster filled row-span by row-span (fast slice assignment)."""

    def __init__(self):
        self.buf = bytearray(W * H * 3)

    def _span(self, y, x0, x1, color):
        if y < 0 or y >= H:
            return
        x0 = max(0, x0)
        x1 = min(W - 1, x1)
        if x1 < x0:
            return
        i = (y * W + x0) * 3
        n = x1 - x0 + 1
        self.buf[i:i + n * 3] = bytes(color) * n

    # -- span generators (coordinates in final-image space) -------------
    def _rect_spans(self, x, y, w, h):
        y0, y1 = int(y * SS), int((y + h) * SS) - 1
        x0, x1 = int(x * SS), int((x + w) * SS) - 1
        return [(yy, x0, x1) for yy in range(y0, y1 + 1)]

    def _ellipse_spans(self, cx, cy, rx, ry):
        spans = []
        y0 = int((cy - ry) * SS)
        y1 = int((cy + ry) * SS)
        for yy in range(y0, y1 + 1):
            fy = (yy + 0.5) / SS
            t = (fy - cy) / ry
            if abs(t) >= 1.0:
                continue
            dx = rx * math.sqrt(1.0 - t * t)
            spans.append((yy, int((cx - dx) * SS), int((cx + dx) * SS) - 1))
        return spans

    def _rrect_spans(self, x, y, w, h, r):
        r = min(r, w / 2.0, h / 2.0)
        spans = []
        y0, y1 = int(y * SS), int((y + h) * SS) - 1
        for yy in range(y0, y1 + 1):
            fy = (yy + 0.5) / SS
            if fy < y + r:
                dy = (y + r) - fy
                inset = r - math.sqrt(max(0.0, r * r - dy * dy))
            elif fy > y + h - r:
                dy = fy - (y + h - r)
                inset = r - math.sqrt(max(0.0, r * r - dy * dy))
            else:
                inset = 0.0
            spans.append((yy, int((x + inset) * SS),
                          int((x + w - inset) * SS) - 1))
        return spans

    def _poly_spans(self, pts):
        spans = []
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys) * SS), int(max(ys) * SS)
        n = len(pts)
        for yy in range(y0, y1 + 1):
            fy = (yy + 0.5) / SS
            xs = []
            for i in range(n):
                x1, y1e = pts[i]
                x2, y2e = pts[(i + 1) % n]
                if (y1e <= fy < y2e) or (y2e <= fy < y1e):
                    xs.append(x1 + (fy - y1e) * (x2 - x1) / (y2e - y1e))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                spans.append((yy, int(xs[i] * SS), int(xs[i + 1] * SS) - 1))
        return spans

    def _fill(self, spans, color, clip=None):
        if clip is not None:
            cmap = {}
            for yy, cx0, cx1 in clip:
                cmap.setdefault(yy, []).append((cx0, cx1))
            for yy, x0, x1 in spans:
                for cx0, cx1 in cmap.get(yy, ()):  # intersect with clip
                    self._span(yy, max(x0, cx0), min(x1, cx1), color)
        else:
            for yy, x0, x1 in spans:
                self._span(yy, x0, x1, color)

    # -- public shapes ----------------------------------------------------
    def rect(self, x, y, w, h, color, clip=None):
        self._fill(self._rect_spans(x, y, w, h), color, clip)

    def ellipse(self, cx, cy, rx, ry, color, clip=None):
        self._fill(self._ellipse_spans(cx, cy, rx, ry), color, clip)

    def rrect(self, x, y, w, h, r, color, clip=None):
        self._fill(self._rrect_spans(x, y, w, h, r), color, clip)

    def poly(self, pts, color, clip=None):
        self._fill(self._poly_spans(pts), color, clip)

    def line(self, p1, p2, width, color, clip=None):
        """Thick round-capped segment."""
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * width / 2.0, dx / length * width / 2.0
        quad = [(p1[0] + nx, p1[1] + ny), (p2[0] + nx, p2[1] + ny),
                (p2[0] - nx, p2[1] - ny), (p1[0] - nx, p1[1] - ny)]
        self._fill(self._poly_spans(quad), color, clip)
        self.ellipse(p1[0], p1[1], width / 2.0, width / 2.0, color, clip)
        self.ellipse(p2[0], p2[1], width / 2.0, width / 2.0, color, clip)

    def polyline(self, pts, width, color, clip=None):
        for a, b in zip(pts, pts[1:]):
            self.line(a, b, width, color, clip)

    def curve(self, p0, p1, p2, width, color, clip=None, steps=28):
        """Quadratic bezier as a thick polyline."""
        pts = []
        for i in range(steps + 1):
            t = i / steps
            x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0]
            y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]
            pts.append((x, y))
        self.polyline(pts, width, color, clip)

    def outlined_ellipse(self, cx, cy, rx, ry, color, outline=INK, ow=6):
        self.ellipse(cx, cy, rx + ow, ry + ow, outline)
        self.ellipse(cx, cy, rx, ry, color)

    def outlined_rrect(self, x, y, w, h, r, color, outline=INK, ow=6):
        self.rrect(x - ow, y - ow, w + 2 * ow, h + 2 * ow, r + ow, outline)
        self.rrect(x, y, w, h, r, color)

    def outlined_poly(self, pts, color, outline=INK, ow=6):
        for a, b in zip(pts, pts[1:] + pts[:1]):
            self.line(a, b, ow * 2, outline)
        self.poly(pts, color)


# ---------------------------------------------------------------- room
def draw_room(c):
    # warm cream wall, soft vertical gradient
    for i in range(32):
        c.rect(0, i * 26, OUT, 26, lerp(WALL_TOP, WALL_BOT, i / 31.0))
    # one big soft peach arch behind everything: poster framing, real
    # depth, zero competing detail (a single filled shape, no band)
    c.rrect(72, 44, 880, 792, 372, ARCH_IN)
    # floor + a few plank seams
    c.rect(0, 812, OUT, OUT - 812, FLOOR)
    for y in (868, 930, 986):
        c.rect(0, y, OUT, 4, FLOOR_D)
    c.rect(0, 812, OUT, 6, FLOOR_D)
    # huge deep-red rug anchoring the foreground
    c.ellipse(512, 938, 512, 118, RUG)
    c.ellipse(512, 932, 468, 102, RUG_IN)
    c.ellipse(512, 932, 392, 80, RUG)


# ---------------------------------------------------------------- sofa
def draw_sofa(c):
    # contact shadow + short wooden legs
    c.ellipse(372, 852, 372, 42, SHADOW)
    for lx in (96, 612):
        c.rrect(lx, 792, 30, 66, 7, WOOD)
    # backrest shell: big, saturated teal, left two-thirds of the frame
    c.outlined_rrect(26, 296, 706, 440, 74, TEAL, outline=TEAL_DK, ow=7)
    # two back cushions with one soft top-light band each
    for bx in (66, 388):
        c.outlined_rrect(bx, 330, 306, 282, 50, TEAL_MID,
                         outline=TEAL_DK, ow=5)
        cush = c._rrect_spans(bx, 330, 306, 282, 50)
        c.rrect(bx, 330, 306, 58, 28, lerp(TEAL_MID, TEAL_PALE, 0.22),
                clip=cush)
    # seat base + two seat cushions
    c.outlined_rrect(46, 616, 666, 196, 42, lerp(TEAL, TEAL_DK, 0.28),
                     outline=TEAL_DK, ow=7)
    for bx in (78, 394):
        c.outlined_rrect(bx, 626, 298, 118, 36, TEAL_LT,
                         outline=TEAL_DK, ow=5)
        seat = c._rrect_spans(bx, 626, 298, 118, 36)
        c.ellipse(bx + 149, 652, 180, 40, lerp(TEAL_LT, TEAL_PALE, 0.30),
                  clip=seat)
    # arms: left one big and clean, right one mostly hidden by the cat
    c.outlined_rrect(640, 496, 128, 322, 56, TEAL, outline=TEAL_DK, ow=7)
    c.ellipse(704, 512, 62, 38, TEAL_MID)
    c.outlined_rrect(10, 496, 166, 330, 60, TEAL, outline=TEAL_DK, ow=7)
    arm = c._rrect_spans(10, 496, 166, 330, 60)
    c.rrect(130, 496, 46, 330, 20, lerp(TEAL, TEAL_DK, 0.38), clip=arm)
    c.ellipse(93, 514, 78, 40, TEAL_MID)
    c.ellipse(72, 506, 44, 25, lerp(TEAL_MID, TEAL_PALE, 0.30))
    # ---- evidence #1: the cat-shaped dent in the left cushions
    draw_dent(c, cx=276, base=722)
    # ---- evidence #2: one huge tear, foam bursting out of the armrest
    draw_tear(c)


def draw_dent(c, cx, base):
    """Cat-shaped hollow pressed into the cushions -- an imprint, not a
    second cat: medium-dark teal, pale lip of light along the top, a few
    wrinkle creases, orange hairs stuck in it. Ears + curled tail read
    at thumbnail size because the silhouette is BIG and simple."""
    def silhouette(ox, oy, color):
        def X(dx):
            return cx + dx + ox
        def Y(dy):
            return base + dy + oy
        # ears: short, soft triangles -- an imprint's ears, blunter than
        # a real cat's so the shape stays a dent, not an animal
        c.poly([(X(-76), Y(-232)), (X(-68), Y(-322)), (X(-10), Y(-272))],
               color)
        c.poly([(X(76), Y(-232)), (X(68), Y(-322)), (X(10), Y(-272))],
               color)
        c.ellipse(X(0), Y(-210), 74, 66, color)        # head hollow
        c.ellipse(X(0), Y(-92), 104, 92, color)        # body hollow
        c.ellipse(X(-88), Y(-40), 46, 42, color)       # haunches
        c.ellipse(X(88), Y(-40), 46, 42, color)
        # curled tail imprint sweeping around the base
        c.curve((X(96), Y(-70)), (X(120), Y(6)), (X(0), Y(14)), 34, color)
        c.curve((X(0), Y(14)), (X(-92), Y(14)), (X(-116), Y(-52)), 32,
                color)

    silhouette(-3, -6, lerp(DENT_RIM, DENT, 0.45))   # pale raised lip
    silhouette(0, 0, DENT)                           # the hollow itself
    # a pale crescent where the cushion bulges back out at the base
    c.curve((cx - 104, base - 6), (cx, base + 30), (cx + 104, base - 6),
            13, lerp(TEAL_LT, DENT_RIM, 0.45))
    # tail imprint restated with a pale gap under it
    c.curve((cx + 100, base - 58), (cx + 122, base + 16),
            (cx, base + 24), 30, lerp(DENT, DENT_RIM, 0.30))
    c.curve((cx + 98, base - 68), (cx + 118, base + 4),
            (cx, base + 12), 26, DENT_CORE)
    c.curve((cx, base + 12), (cx - 94, base + 12),
            (cx - 114, base - 48), 24, DENT_CORE)
    # two wrinkle creases low at the sides, where fabric pulls inward
    for x1, y1, x2, y2 in ((-138, -96, -178, -82), (138, -96, 178, -82)):
        c.curve((cx + x1, base + y1),
                (cx + (x1 + x2) / 2, base + (y1 + y2) / 2 - 8),
                (cx + x2, base + y2), 6, lerp(TEAL_MID, TEAL_DK, 0.45))
    # orange hairs stuck in the hollow: few, fine, unmistakable
    for fx, fy, ang in ((-44, -252, -30), (30, -286, 24), (58, -150, -18),
                        (-66, -104, 38), (6, -84, -44)):
        dx = 14 * math.cos(math.radians(ang))
        dy = 14 * math.sin(math.radians(ang))
        c.curve((cx + fx - dx, base + fy - dy), (cx + fx, base + fy - 5),
                (cx + fx + dx, base + fy + dy), 4, ORANGE_LT)


def draw_tear(c):
    """One enormous diagonal rip torn down the left armrest, cream foam
    exploding out of it and spilling onto the rug. A single white burst
    against clean teal -- the damage reads from across the room, and it
    never fights the dent for the same patch of sofa."""
    # the rip: a wide jagged opening running down the arm, dark inside,
    # torn flaps curling back at both ends
    c.poly([(52, 578), (14, 540), (30, 612), (66, 614)],
           lerp(TEAL, TEAL_PALE, 0.25))
    c.poly([(128, 742), (166, 776), (104, 796), (88, 752)],
           lerp(TEAL, TEAL_PALE, 0.20))
    c.poly([(38, 564), (90, 546), (126, 608), (162, 664), (148, 736),
            (96, 776), (46, 744), (22, 654)], TEAL_DK)
    # foam bursting OUT of the opening: blobs centred on the rip but
    # smaller than it, so the dark jagged torn edge frames the burst
    # on every side -- stuffing escaping, never bubbles on a surface
    blobs = ((72, 606, 30), (110, 650, 35), (84, 698, 32), (120, 724, 25),
             (48, 666, 23), (90, 758, 25))
    for bx, by, br in blobs:                      # soft shadow layer
        c.ellipse(bx + 5, by + 9, br, br * 0.86, FOAM_SH)
    for bx, by, br in blobs:
        c.ellipse(bx, by, br, br * 0.86, FOAM)
    for bx, by, br in blobs[::2]:                 # highlights
        c.ellipse(bx - br * 0.30, by - br * 0.32, br * 0.26, br * 0.19,
                   WHITE)
    # two flat escaped chunks on the rug below the arm
    for bx, by, br in ((96, 884, 25), (172, 910, 19)):
        c.ellipse(bx + 3, by + 5, br, br * 0.62, FOAM_SH)
        c.ellipse(bx, by, br, br * 0.62, FOAM)
        c.ellipse(bx - br * 0.3, by - br * 0.22, br * 0.36, br * 0.2, WHITE)


# ---------------------------------------------------------------- cat
def draw_cat(c):
    cx = 672
    # contact shadow on the rug
    c.ellipse(cx, 962, 302, 44, SHADOW)
    # haunches + big pear body, sitting bolt upright like a good citizen
    c.outlined_ellipse(cx - 178, 836, 108, 132, ORANGE, ow=7)
    c.outlined_ellipse(cx + 178, 836, 108, 132, ORANGE, ow=7)
    c.outlined_ellipse(cx, 716, 238, 262, ORANGE, ow=7)
    body = c._ellipse_spans(cx, 716, 238, 262)
    c.ellipse(cx - 196, 680, 78, 210, lerp(ORANGE, ORANGE_LT, 0.42),
              clip=body)                       # warm light, left
    c.ellipse(cx + 208, 730, 66, 200, lerp(ORANGE, ORANGE_D, 0.55),
              clip=body)                       # shade, right
    # cream belly + chest
    c.ellipse(cx, 782, 118, 176, CREAM)
    c.ellipse(cx - 30, 740, 50, 110, lerp(CREAM, WHITE, 0.35))
    # tail curled tidily along the base in front of the haunches, bold
    # stripes, paws resting on top of it -- prim denial, tail tucked
    c.curve((cx + 238, 912), (cx + 190, 972), (cx + 40, 976), 62, INK)
    c.curve((cx + 238, 912), (cx + 190, 972), (cx + 40, 976), 48, ORANGE)
    c.curve((cx + 40, 976), (cx - 140, 978), (cx - 226, 930), 62, INK)
    c.curve((cx + 40, 976), (cx - 140, 978), (cx - 226, 930), 48, ORANGE)
    for tx, ty, ang in ((cx + 178, 950, 62), (cx + 96, 968, 84),
                        (cx - 8, 972, 96), (cx - 112, 962, 112),
                        (cx - 192, 940, 128)):
        dx = 20 * math.cos(math.radians(ang))
        dy = 20 * math.sin(math.radians(ang))
        c.line((tx - dx, ty - dy), (tx + dx, ty + dy), 11, ORANGE_D)
    # front legs pressed neatly together, wide flat paws
    for lx in (cx - 96, cx + 8):
        c.outlined_rrect(lx, 792, 88, 138, 36, ORANGE, ow=6)
    for px in (cx - 52, cx + 52):
        c.outlined_ellipse(px, 940, 66, 34, ORANGE_LT, ow=6)
        for tx in (-22, 0, 22):
            c.line((px + tx, 924), (px + tx, 952), 5, INK)
    # the smoking gun: one foam clump stuck to the left front paw, the
    # paw nearest the sofa -- small, but it convicts
    for bx, by, br in ((cx - 118, 912, 19), (cx - 96, 926, 13),
                       (cx - 132, 928, 11)):
        c.ellipse(bx, by, br + 4, (br + 4) * 0.88, INK)
    for bx, by, br in ((cx - 118, 912, 19), (cx - 96, 926, 13),
                       (cx - 132, 928, 11)):
        c.ellipse(bx, by, br, br * 0.88, FOAM)
    c.ellipse(cx - 125, 905, 7, 5, WHITE)

    # ---- head: the focal point, huge, airplane ears flat with guilt
    # ears point sideways-down (the classic guilty-cat tell), drawn
    # before the head so their bases tuck underneath
    c.outlined_poly([(cx - 192, 216), (cx - 308, 300), (cx - 184, 368)],
                    ORANGE, ow=7)
    c.poly([(cx - 202, 254), (cx - 264, 300), (cx - 196, 334)], PINK)
    c.outlined_poly([(cx + 192, 216), (cx + 300, 292), (cx + 184, 368)],
                    ORANGE, ow=7)
    c.poly([(cx + 202, 254), (cx + 258, 296), (cx + 196, 334)], PINK)
    c.outlined_ellipse(cx, 322, 248, 218, ORANGE, ow=7)
    head = c._ellipse_spans(cx, 322, 248, 218)
    c.ellipse(cx - 202, 290, 74, 150, lerp(ORANGE, ORANGE_LT, 0.40),
              clip=head)
    c.ellipse(cx + 214, 356, 58, 128, lerp(ORANGE, ORANGE_D, 0.50),
              clip=head)
    # bold tabby stripes: three on the forehead, two per cheek
    for sx, sy, ex, ey in ((cx - 66, 128, cx - 60, 182),
                           (cx, 118, cx, 176),
                           (cx + 66, 128, cx + 60, 182),
                           (cx - 232, 352, cx - 178, 364),
                           (cx - 226, 402, cx - 176, 406),
                           (cx + 232, 352, cx + 178, 364),
                           (cx + 226, 402, cx + 176, 406)):
        c.line((sx, sy), (ex, ey), 13, ORANGE_D)
    # whisper of blush, premium picture-book warmth
    c.ellipse(cx - 172, 452, 34, 18, lerp(ORANGE, PINK, 0.30))
    c.ellipse(cx + 172, 452, 34, 18, lerp(ORANGE, PINK, 0.30))
    # cream muzzle
    c.ellipse(cx, 460, 108, 72, CREAM)
    c.ellipse(cx - 30, 440, 46, 34, lerp(CREAM, WHITE, 0.35))

    # EXTREME side-eye: huge eyes, pupils slammed to the far RIGHT,
    # away from the ruined sofa on the left. Heavy lids press down.
    for ex in (cx - 98, cx + 98):
        c.outlined_ellipse(ex, 332, 56, 72, WHITE, ow=6)
        c.ellipse(ex + 35, 340, 23, 32, INK)       # pupil: far corner,
        c.ellipse(ex + 28, 328, 8, 10, WHITE)      # slid down and away
        c.curve((ex - 54, 300), (ex - 6, 268), (ex + 52, 294), 11, INK)
    # worried brows: inner ends shot UP toward the middle
    c.curve((cx - 168, 252), (cx - 104, 214), (cx - 38, 222), 12, INK)
    c.curve((cx + 38, 222), (cx + 104, 214), (cx + 168, 252), 12, INK)
    # nose + tiny tense wavy mouth, shifted away from the crime
    c.poly([(cx - 20, 432), (cx + 20, 432), (cx, 456)], NOSE)
    wave = [(cx - 8 + 7 * i, 484 + 4.5 * math.sin(i * 1.8))
            for i in range(11)]
    c.polyline(wave, 7, INK)
    # whiskers, two a side, short and drooping a little with nerves
    for sx, sy, ex, ey in ((cx - 92, 448, cx - 216, 436),
                           (cx - 94, 476, cx - 210, 492),
                           (cx + 92, 448, cx + 216, 436),
                           (cx + 94, 476, cx + 210, 492)):
        c.line((sx, sy), (ex, ey), 5, (255, 250, 238))


def render():
    c = Canvas()
    draw_room(c)
    draw_sofa(c)
    draw_cat(c)
    return c.buf


# ---------------------------------------------------------------- PNG out
def downsample(buf):
    """2x2 box average to 1024x1024, with a gentle vignette and warm
    light falling from the upper left (separable per-axis factors)."""
    fx = []
    for x in range(OUT):
        edge = abs(x - OUT / 2) / (OUT / 2)
        warm = 1.0 + 0.03 * (1.0 - x / OUT)
        fx.append((1.0 - 0.11 * edge ** 3) * warm)
    fy = []
    for y in range(OUT):
        edge = abs(y - OUT / 2) / (OUT / 2)
        fy.append(1.0 - 0.11 * edge ** 3)
    rows = []
    stride = W * 3
    for y in range(OUT):
        r0 = (2 * y) * stride
        r1 = r0 + stride
        row = bytearray(OUT * 3)
        f_y = fy[y]
        for x in range(OUT):
            i0 = r0 + x * 6
            i1 = r1 + x * 6
            o = x * 3
            f = fx[x] * f_y
            row[o] = min(255, int(((buf[i0] + buf[i0 + 3] + buf[i1] +
                                    buf[i1 + 3]) >> 2) * f))
            row[o + 1] = min(255, int(((buf[i0 + 1] + buf[i0 + 4] +
                                        buf[i1 + 1] + buf[i1 + 4]) >> 2) * f))
            row[o + 2] = min(255, int(((buf[i0 + 2] + buf[i0 + 5] +
                                        buf[i1 + 2] + buf[i1 + 5]) >> 2) * f))
        rows.append(bytes(row))
    return rows


def write_png(path, rows):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    raw = b"".join(b"\x00" + row for row in rows)
    png = (b"\x89PNG\r\n\x1a\n" +
           chunk(b"IHDR", struct.pack(">IIBBBBB", OUT, OUT, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw, 9)) +
           chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "entry.png")
    size = write_png(path, downsample(render()))
    print(f"wrote {path} ({OUT}x{OUT}, {size} bytes)")


if __name__ == "__main__":
    main()
