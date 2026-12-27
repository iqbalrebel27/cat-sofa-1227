#!/usr/bin/env python3
"""The Dent Has Ears: Never Met That Sofa.

One 1024x1024 image, drawn entirely with the Python standard library:
a tiny supersampling (2x) span rasterizer plus a hand-written PNG encoder
(zlib + struct). No Pillow, no third-party packages.

Scene: a big orange cat sits up straight beside a teal sofa, face perfectly
innocent, eyes sliding away from the crime scene -- a dark cat-shaped dent
(ears and curled tail included) pressed into the cushion, three claw tears
spilling foam from the armrest, a toppled cushion, drifting orange fur, and
one blob of sofa foam still stuck to the cat's ear.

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
INK = (58, 42, 32)          # warm dark outline
WALL_TOP = (248, 233, 201)
WALL_BOT = (240, 214, 172)
FLOOR = (176, 122, 74)
FLOOR_D = (150, 100, 58)
RUG = (184, 74, 57)
RUG_IN = (201, 91, 69)
TEAL_DK = (18, 63, 61)      # sofa outline / deepest shade
TEAL = (31, 122, 114)       # sofa body
TEAL_MID = (42, 157, 143)   # back cushions
TEAL_LT = (53, 181, 166)    # seat cushions
TEAL_PALE = (127, 209, 192)  # dent rim light
DENT = (7, 48, 46)          # the cat-shaped dent (near-black teal: max
                            # contrast against the bright seat cushion)
ORANGE = (240, 140, 44)
ORANGE_D = (214, 110, 30)
ORANGE_LT = (252, 170, 80)
CREAM = (255, 240, 214)
FOAM = (255, 246, 224)
PINK = (244, 150, 160)
NOSE = (232, 110, 125)
YELLOW = (244, 196, 72)
YELLOW_D = (222, 168, 46)
WOOD = (122, 82, 48)
GREEN = (74, 140, 84)
GREEN_D = (52, 110, 64)
TERRA = (190, 96, 64)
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

    def rot_ellipse(self, cx, cy, rx, ry, deg, color, clip=None):
        a = math.radians(deg)
        pts = []
        for i in range(40):
            t = 2 * math.pi * i / 40
            ex, ey = rx * math.cos(t), ry * math.sin(t)
            pts.append((cx + ex * math.cos(a) - ey * math.sin(a),
                        cy + ex * math.sin(a) + ey * math.cos(a)))
        self.poly(pts, color, clip)

    def outlined_ellipse(self, cx, cy, rx, ry, color, outline=INK, ow=5):
        self.ellipse(cx, cy, rx + ow, ry + ow, outline)
        self.ellipse(cx, cy, rx, ry, color)

    def outlined_rrect(self, x, y, w, h, r, color, outline=INK, ow=5):
        self.rrect(x - ow, y - ow, w + 2 * ow, h + 2 * ow, r + ow, outline)
        self.rrect(x, y, w, h, r, color)

    def outlined_poly(self, pts, color, outline=INK, ow=5):
        for a, b in zip(pts, pts[1:] + pts[:1]):
            self.line(a, b, ow * 2, outline)
        self.poly(pts, color)


def bezier_pts(p0, p1, p2, steps=24):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        pts.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                    (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]))
    return pts


def rot_rrect_pts(cx, cy, w, h, r, deg):
    """Sampled points of a rotated rounded rectangle (for the pillow)."""
    a = math.radians(deg)
    pts = []
    corners = [(w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90),
               (-w / 2 + r, -h / 2 + r, 180), (w / 2 - r, -h / 2 + r, 270)]
    for ccx, ccy, start in corners:
        for i in range(7):
            t = math.radians(start + 90 * i / 6)
            ex, ey = ccx + r * math.cos(t), ccy + r * math.sin(t)
            pts.append((cx + ex * math.cos(a) - ey * math.sin(a),
                        cy + ex * math.sin(a) + ey * math.cos(a)))
    return pts


# ---------------------------------------------------------------- scene
def draw_room(c):
    # wall: soft vertical gradient bands
    for i in range(32):
        y = i * 24
        c.rect(0, y, OUT, 24, lerp(WALL_TOP, WALL_BOT, i / 31.0))
    # floor + plank seams
    c.rect(0, 762, OUT, OUT - 762, FLOOR)
    for y in (812, 866, 924, 986):
        c.rect(0, y, OUT, 4, FLOOR_D)
    for x, y in ((180, 762), (520, 762), (850, 762), (330, 816),
                 (700, 816), (120, 870), (470, 870), (810, 870),
                 (260, 928), (620, 928), (930, 928)):
        c.rect(x, y, 4, 48, FLOOR_D)
    # baseboard
    c.rect(0, 736, OUT, 28, (250, 242, 226))
    c.rect(0, 736, OUT, 5, (222, 204, 176))
    # rug
    c.ellipse(500, 912, 468, 104, lerp(RUG, INK, 0.25))
    c.ellipse(500, 908, 452, 96, RUG)
    c.ellipse(500, 908, 392, 76, RUG_IN)
    c.ellipse(500, 908, 300, 54, RUG)


def draw_lamp_and_frame(c):
    # warm glow behind the lamp shade (concentric blended rings)
    for r in range(210, 40, -7):
        t = 1.0 - (r - 40) / 170.0
        c.ellipse(118, 228, r, r * 0.92, lerp(WALL_TOP, (255, 214, 130),
                                              0.04 + 0.22 * t * t))
    # picture frame with a fish silhouette (no text anywhere)
    c.rrect(348, 78, 238, 176, 8, WOOD)
    c.rrect(362, 92, 210, 148, 5, (252, 244, 222))
    fish = (bezier_pts((398, 166), (452, 108), (512, 150)) +
            bezier_pts((512, 150), (540, 128), (548, 112)) +
            [(548, 220), (512, 184)] +
            bezier_pts((512, 184), (452, 226), (398, 166)))
    c.poly(fish, TEAL)
    c.ellipse(428, 156, 7, 7, WHITE)
    for bx, by, br in ((386, 118, 8), (402, 100, 6), (372, 138, 5)):
        c.ellipse(bx, by, br, br, TEAL_PALE)
    # floor lamp (shade + pole; base hides behind the sofa)
    c.line((118, 282), (118, 770), 10, WOOD)
    c.outlined_poly([(62, 282), (174, 282), (150, 168), (86, 168)],
                    (250, 205, 110), ow=4)
    c.ellipse(118, 282, 56, 10, (238, 186, 92))


def draw_plant(c):
    # potted plant standing on the FLOOR at the right edge, behind the cat:
    # leaves stay well below the ear, so the foam blob on the ear remains
    # the clearest silhouette in that corner
    c.ellipse(972, 792, 62, 14, lerp(RUG, INK, 0.35))   # floor shadow
    for cx, cy, rx, ry, deg, col in (
            (958, 576, 22, 84, -18, GREEN), (992, 592, 20, 76, 16, GREEN_D),
            (934, 606, 18, 64, -42, GREEN_D), (976, 540, 18, 66, -4, GREEN),
            (1008, 636, 16, 54, 40, GREEN)):
        c.rot_ellipse(cx, cy, rx, ry, deg, col)
    c.outlined_poly([(930, 690), (1016, 690), (1002, 786), (944, 786)],
                    TERRA, ow=4)
    c.rrect(922, 672, 102, 26, 8, lerp(TERRA, INK, 0.15))


def fur_tuft(c, cx, cy, scale=1.0, color=ORANGE_D):
    # a wispy tuft of shed fur: thin curved strands fanning out from one
    # point, bright and dark orange mixed -- no solid puff, so it can never
    # be mistaken for a flower or a crown
    # strands droop and trail like real shed hair caught mid-drift --
    # mostly downward, asymmetric, never a neat radial starburst
    strands = ((-16, -2, -26, 8), (-11, 4, -19, 17), (-5, 7, -9, 22),
               (1, 8, 0, 25), (7, 6, 10, 21), (13, 2, 20, 14),
               (16, -4, 27, 3), (-9, -6, -17, -9), (4, -8, 9, -15),
               (11, -7, 20, -10))
    for i, (mx, my, ex, ey) in enumerate(strands):
        col = ORANGE_LT if i % 2 == 0 else color
        c.curve((cx, cy), (cx + mx * scale, cy + my * scale),
                (cx + ex * scale, cy + ey * scale), 3.0 * scale, col)
    # a few shorter inner strands for density at the core
    for mx, my, ex, ey in ((-6, 2, -11, 10), (5, 3, 9, 12),
                           (0, 5, 1, 14), (-3, -4, -7, -8)):
        c.curve((cx, cy), (cx + mx * scale, cy + my * scale),
                (cx + ex * scale, cy + ey * scale), 2.6 * scale, ORANGE)


def draw_sofa(c):
    # ground shadow + wooden legs
    c.ellipse(356, 806, 330, 42, lerp(RUG, INK, 0.35))
    for lx in (108, 566):
        c.rrect(lx, 742, 26, 62, 6, WOOD)
    # backrest shell
    c.outlined_rrect(72, 362, 556, 336, 72, TEAL, outline=TEAL_DK, ow=6)
    # two back cushions
    for bx in (106, 362):
        c.outlined_rrect(bx, 388, 238, 212, 46, TEAL_MID, outline=TEAL_DK, ow=4)
        c.ellipse(bx + 119, 470, 9, 9, TEAL_DK)          # button
        c.line((bx + 24, 420), (bx + 24, 566), 4, lerp(TEAL_MID, TEAL_DK, 0.45))
        c.line((bx + 214, 420), (bx + 214, 566), 4, lerp(TEAL_MID, TEAL_DK, 0.45))
    # seat base + two seat cushions
    c.outlined_rrect(88, 592, 524, 168, 42, lerp(TEAL, TEAL_DK, 0.25),
                     outline=TEAL_DK, ow=6)
    c.outlined_rrect(108, 598, 242, 104, 32, TEAL_LT, outline=TEAL_DK, ow=4)
    c.outlined_rrect(362, 598, 242, 104, 32, lerp(TEAL_LT, TEAL_MID, 0.35),
                     outline=TEAL_DK, ow=4)
    # ---- THE DENT: a cat-shaped hollow pressed into the right cushions
    draw_dent(c, cx=483, base=700)
    # arms (left arm carries the claw tears, right arm peeks behind the cat)
    c.outlined_rrect(556, 502, 104, 272, 50, TEAL, outline=TEAL_DK, ow=6)
    c.ellipse(608, 512, 52, 34, TEAL_MID)
    c.outlined_rrect(54, 502, 122, 272, 56, TEAL, outline=TEAL_DK, ow=6)
    c.ellipse(115, 514, 60, 36, TEAL_MID)
    c.line((82, 560), (82, 730), 5, lerp(TEAL, TEAL_DK, 0.5))
    draw_claw_tears(c)


def draw_dent(c, cx, base):
    """Dark sitting-cat silhouette: ears, round head, body, curled tail.

    Scaled ~1.25x so the whole cat shape -- ears, haunches and the tail
    curled clear around its base -- reads at thumbnail size. It sits mainly
    on the right seat cushion and spills up the back cushion, like a cat
    that leaned back and stayed there a long, long time.
    """
    S = 1.25

    def silhouette(ox, oy, color, tail_gap=False):
        def X(dx):
            return cx + dx * S + ox

        def Y(dy):
            return base + dy * S + oy
        # tall, unmistakable triangle ears -- the thumbnail tell
        c.poly([(X(-48), Y(-126)), (X(-44), Y(-196)), (X(-4), Y(-144))], color)
        c.poly([(X(48), Y(-126)), (X(44), Y(-196)), (X(4), Y(-144))], color)
        # head + body + haunches
        c.ellipse(X(0), Y(-110), 46 * S, 42 * S, color)
        c.ellipse(X(0), Y(-44), 64 * S, 56 * S, color)
        c.ellipse(X(-56), Y(-20), 28 * S, 25 * S, color)
        c.ellipse(X(56), Y(-20), 28 * S, 25 * S, color)
        # curled tail sweeping around the base, tip flicking up at the left;
        # a pale gap line under it keeps it separate from the body
        if tail_gap:
            c.curve((X(62), Y(-36)), (X(74), Y(6)), (X(-4), Y(8)),
                    30 * S, TEAL_PALE)
            c.curve((X(-4), Y(8)), (X(-58), Y(8)), (X(-72), Y(-24)),
                    28 * S, TEAL_PALE)
        c.curve((X(62), Y(-36)), (X(74), Y(6)), (X(-4), Y(8)), 22 * S, color)
        c.curve((X(-4), Y(8)), (X(-58), Y(8)), (X(-72), Y(-24)), 20 * S, color)
    silhouette(-7, -8, TEAL_PALE)   # bold pale rim light on the upper edge
    silhouette(0, 0, DENT, tail_gap=True)
    # soft inner shading + a crease under the head sell "hollow, not cat"
    c.ellipse(cx, base - 60, 44, 40, lerp(DENT, TEAL_PALE, 0.14))
    c.curve((cx - 42, base - 95), (cx, base - 80), (cx + 42, base - 95),
            6, lerp(DENT, TEAL_DK, 0.55))
    # fabric wrinkles radiating into the cushion around the hollow
    for x1, y1, x2, y2 in ((cx - 106, base - 160, cx - 80, base - 142),
                           (cx + 106, base - 160, cx + 80, base - 142),
                           (cx - 114, base - 64, cx - 88, base - 56),
                           (cx + 114, base - 64, cx + 88, base - 56),
                           (cx - 98, base + 4, cx - 76, base - 6),
                           (cx + 100, base + 4, cx + 78, base - 6)):
        c.line((x1, y1), (x2, y2), 5, lerp(TEAL_MID, TEAL_DK, 0.5))
    # orange fur caught in the hollow
    for fx, fy, ang in ((cx - 32, base - 120, -30), (cx + 18, base - 152, 20),
                        (cx + 38, base - 78, -15), (cx - 48, base - 50, 35),
                        (cx + 2, base - 38, -40), (cx - 15, base - 175, 10),
                        (cx + 55, base - 22, -25), (cx - 72, base - 10, 15)):
        dx = 12 * math.cos(math.radians(ang))
        dy = 12 * math.sin(math.radians(ang))
        c.line((fx - dx, fy - dy), (fx + dx, fy + dy), 5, ORANGE)


def draw_claw_tears(c):
    """Three diagonal claw slashes in the left armrest.

    Each slash is a dark open gap in the fabric -- NOT a pale stripe --
    with cream foam bursting out of it and loose fibres fraying from the
    torn edges, so it reads as ripped upholstery even at thumbnail size.
    """
    for y in (560, 608, 656):
        x0, y0, x1, y1 = 78, y, 152, y + 42
        # torn fabric flaps: pale teal triangles peeled back along the slash
        for t in (0.08, 0.38, 0.68):
            fx, fy = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            c.poly([(fx - 14, fy - 2), (fx + 12, fy + 12), (fx - 2, fy - 16)],
                   TEAL_PALE)
            c.poly([(fx - 8, fy + 16), (fx + 16, fy + 6), (fx + 4, fy + 26)],
                   lerp(TEAL, TEAL_PALE, 0.35))
        # the dark open gap itself, widest in the middle
        c.line((x0, y0), (x1, y1), 17, (6, 34, 33))
        c.ellipse((x0 + x1) / 2, (y0 + y1) / 2, 34, 13, (6, 34, 33))
        # cream foam bursting OUT of the gap: irregular clumps, biggest
        # mid-slash, spilling over the lower torn edge
        for bx, by, br in ((96, y + 22, 9), (114, y + 32, 13),
                           (132, y + 42, 11), (148, y + 50, 8),
                           (122, y + 50, 9), (104, y + 40, 7)):
            c.ellipse(bx, by, br, br * 0.82, FOAM)
            c.ellipse(bx - br * 0.3, by - br * 0.32, br * 0.34, br * 0.28,
                      WHITE)
        # loose fibres fraying from the torn edges
        for fx, fy, gx, gy in ((84, y + 6, 70, y - 6), (104, y + 14, 96, y - 2),
                               (128, y + 28, 124, y + 10),
                               (150, y + 42, 166, y + 34),
                               (92, y + 26, 80, y + 40),
                               (140, y + 52, 150, y + 70)):
            c.curve((fx, fy), ((fx + gx) / 2, (fy + gy) / 2 - 4), (gx, gy),
                    3, FOAM)
        # one thread dangling from the end of the slash
        c.curve((152, y + 42), (166, y + 60), (156, y + 78), 3, FOAM)
    # one foam chunk that escaped onto the rug
    for bx, by, br in ((196, 806, 17), (222, 814, 13), (208, 790, 12)):
        c.ellipse(bx, by, br, br * 0.8, FOAM)


def draw_pillow(c):
    """Yellow cushion toppled onto the floor in front of the sofa."""
    c.ellipse(306, 902, 118, 26, lerp(RUG, INK, 0.35))
    outer = rot_rrect_pts(300, 838, 196, 132, 34, -16)
    for a, b in zip(outer, outer[1:] + outer[:1]):
        c.line(a, b, 10, INK)
    c.poly(outer, YELLOW)
    c.poly(rot_rrect_pts(300, 838, 158, 96, 26, -16), lerp(YELLOW, WHITE, 0.18))
    # soft creases + centre button (no envelope-style seams)
    c.curve((248, 812), (300, 830), (352, 806), 5, YELLOW_D)
    c.curve((252, 868), (300, 850), (348, 872), 5, YELLOW_D)
    c.ellipse(300, 838, 10, 10, YELLOW_D)


def draw_cat(c):
    cx = 792
    # shadow, haunches, body
    c.ellipse(cx, 902, 196, 36, lerp(RUG, INK, 0.4))
    c.outlined_ellipse(cx - 128, 798, 72, 96, ORANGE, ow=6)
    c.outlined_ellipse(cx + 128, 798, 72, 96, ORANGE, ow=6)
    c.outlined_ellipse(cx, 702, 156, 192, ORANGE, ow=6)
    # side shading + chest
    c.ellipse(cx - 126, 706, 30, 138, lerp(ORANGE, ORANGE_D, 0.6))
    c.ellipse(cx + 126, 706, 30, 138, lerp(ORANGE, ORANGE_D, 0.6))
    c.ellipse(cx, 716, 84, 134, CREAM)
    # front legs, pressed neatly together like a good citizen: shorter and
    # broader than before, with wide flat paws -- prim, not stiff
    for lx in (cx - 70, cx + 12):
        c.outlined_rrect(lx, 732, 58, 144, 26, ORANGE_LT, ow=5)
    for px in (cx - 41, cx + 41):
        c.outlined_ellipse(px, 884, 47, 25, ORANGE_LT, ow=5)
        for tx in (-16, 0, 16):
            c.line((px + tx, 871), (px + tx, 891), 4, INK)
    # tail curled tidily around the front paws, with stripes
    c.curve((cx + 150, 820), (cx + 168, 916), (cx + 30, 928), 48, INK)
    c.curve((cx + 150, 820), (cx + 168, 916), (cx + 30, 928), 38, ORANGE)
    c.curve((cx + 30, 928), (cx - 90, 932), (cx - 148, 896), 48, INK)
    c.curve((cx + 30, 928), (cx - 90, 932), (cx - 148, 896), 38, ORANGE)
    for tx, ty, ang in ((cx + 128, 896, 55), (cx + 66, 920, 80),
                        (cx - 6, 926, 95), (cx - 78, 920, 115)):
        dx = 17 * math.cos(math.radians(ang))
        dy = 17 * math.sin(math.radians(ang))
        c.line((tx - dx, ty - dy), (tx + dx, ty + dy), 9, ORANGE_D)
    # ears
    c.outlined_poly([(cx - 126, 412), (cx - 96, 258), (cx - 18, 356)],
                    ORANGE, ow=6)
    c.outlined_poly([(cx + 126, 412), (cx + 96, 258), (cx + 18, 356)],
                    ORANGE, ow=6)
    c.poly([(cx - 104, 392), (cx - 90, 300), (cx - 42, 358)], PINK)
    c.poly([(cx + 104, 392), (cx + 90, 300), (cx + 42, 358)], PINK)
    # head
    c.outlined_ellipse(cx, 478, 158, 142, ORANGE, ow=6)
    c.ellipse(cx - 128, 520, 34, 66, ORANGE_D)   # cheek shading
    c.ellipse(cx + 128, 520, 34, 66, ORANGE_D)
    # forehead + cheek tabby stripes
    for sx, sy, ex, ey in ((cx - 44, 352, cx - 40, 388), (cx, 346, cx, 384),
                           (cx + 44, 352, cx + 40, 388),
                           (cx - 142, 492, cx - 106, 500),
                           (cx - 140, 528, cx - 106, 530),
                           (cx + 142, 492, cx + 106, 500),
                           (cx + 140, 528, cx + 106, 530)):
        c.line((sx, sy), (ex, ey), 9, ORANGE_D)
    # muzzle
    c.ellipse(cx, 552, 66, 42, CREAM)
    # eyes: wide, innocent, sliding up-left away from the sofa
    for ex in (cx - 66, cx + 66):
        c.outlined_ellipse(ex, 472, 36, 43, WHITE, ow=5)
        c.ellipse(ex - 18, 446, 14, 17, INK)          # pupil hard in the corner
        c.ellipse(ex - 22, 440, 5, 6, WHITE)
    # raised, blameless brows -- high and level, nothing to see here
    c.curve((cx - 104, 414), (cx - 66, 394), (cx - 28, 412), 7, INK)
    c.curve((cx + 28, 412), (cx + 66, 394), (cx + 104, 414), 7, INK)
    # nose + one perfectly flat, deadpan mouth line
    c.poly([(cx - 15, 532), (cx + 15, 532), (cx, 550)], NOSE)
    c.line((cx - 34, 572), (cx + 34, 572), 7, INK)
    # whiskers
    for sx, sy, ex, ey in ((cx - 58, 544, cx - 158, 528),
                           (cx - 60, 562, cx - 156, 566),
                           (cx + 58, 544, cx + 158, 528),
                           (cx + 60, 562, cx + 156, 566)):
        c.line((sx, sy), (ex, ey), 4, (250, 248, 240))
    # the smoking gun: a blob of sofa foam stuck to the right ear
    ear_x, ear_y = cx + 98, 272
    for bx, by, br in ((0, 0, 30), (-24, 12, 21), (24, 10, 22),
                       (-8, -20, 20), (16, -14, 17)):
        c.ellipse(ear_x + bx, ear_y + by, br + 5, (br + 5) * 0.9, INK)
    for bx, by, br in ((0, 0, 30), (-24, 12, 21), (24, 10, 22),
                       (-8, -20, 20), (16, -14, 17)):
        c.ellipse(ear_x + bx, ear_y + by, br, br * 0.9, FOAM)
    c.ellipse(ear_x - 10, ear_y - 12, 10, 8, WHITE)


def draw_fur(c):
    # drifting tufts in the air and settled on the rug
    for fx, fy, s in ((258, 296, 1.1), (618, 238, 0.9), (196, 452, 0.8),
                      (664, 420, 0.75), (452, 760, 1.0), (586, 838, 0.9),
                      (128, 862, 0.85), (700, 150, 0.7)):
        fur_tuft(c, fx, fy, s)


def render():
    c = Canvas()
    draw_room(c)
    draw_lamp_and_frame(c)
    draw_plant(c)
    draw_sofa(c)
    draw_pillow(c)
    draw_cat(c)
    draw_fur(c)
    return c.buf


# ---------------------------------------------------------------- PNG out
def downsample(buf):
    """2x2 box average from the supersampled raster to 1024x1024 rows."""
    rows = []
    stride = W * 3
    for y in range(OUT):
        r0 = (2 * y) * stride
        r1 = r0 + stride
        row = bytearray(OUT * 3)
        for x in range(OUT):
            i0 = r0 + x * 6
            i1 = r1 + x * 6
            o = x * 3
            row[o] = (buf[i0] + buf[i0 + 3] + buf[i1] + buf[i1 + 3]) >> 2
            row[o + 1] = (buf[i0 + 1] + buf[i0 + 4] + buf[i1 + 1] +
                          buf[i1 + 4]) >> 2
            row[o + 2] = (buf[i0 + 2] + buf[i0 + 5] + buf[i1 + 2] +
                          buf[i1 + 5]) >> 2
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
