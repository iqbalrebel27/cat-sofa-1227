#!/usr/bin/env python3
"""The Dent Has Ears: Never Met That Sofa.

One 1024x1024 image, drawn entirely with the Python standard library:
a tiny supersampling (2x) span rasterizer plus a hand-written PNG encoder
(zlib + struct). No Pillow, no third-party packages.

Scene: a big orange cat sits up straight overlapping a teal sofa, extreme
side-eye sliding AWAY from the crime scene, one brow up, wavy tense mouth,
bent ear tip, a sweat drop -- beside a medium-teal cat-shaped HOLLOW
(ears and curled tail imprint, radiating wrinkles, orange hairs stuck in
it; a pressed cushion, never a black second cat), irregular claw gashes
spilling foam from the armrest, a clawed toppled cushion, foam-dust paw
prints trailing from sofa to cat, and a small foam clump stuck to its ear.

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
DENT = (36, 122, 112)       # pressed-cushion shadow: MEDIUM teal, never
                            # near-black (that read as a second black cat)
DENT_CORE = (27, 97, 91)    # deepest part of the hollow, still clearly teal
DENT_RIM = (186, 234, 216)  # light catching the cushion's raised upper lip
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
    # floor wood grain: faint wavy streaks between the plank seams
    grain = lerp(FLOOR, FLOOR_D, 0.55)
    for gy, gx0, gx1 in ((790, 40, 420), (842, 560, 980), (898, 60, 380),
                         (954, 640, 1000), (788, 700, 990), (900, 760, 1010)):
        c.curve((gx0, gy), ((gx0 + gx1) / 2, gy + 7), (gx1, gy - 3), 3, grain)
    # rug with a simple woven pattern: rings + a dotted border
    c.ellipse(500, 912, 468, 104, lerp(RUG, INK, 0.25))
    c.ellipse(500, 908, 452, 96, RUG)
    c.ellipse(500, 908, 392, 76, RUG_IN)
    c.ellipse(500, 908, 300, 54, RUG)
    for i in range(28):
        a = 2 * math.pi * i / 28
        c.ellipse(500 + 422 * math.cos(a), 908 + 86 * math.sin(a), 7, 4,
                  lerp(RUG_IN, CREAM, 0.35))
    for i in range(18):
        a = 2 * math.pi * i / 18
        c.ellipse(500 + 345 * math.cos(a), 908 + 64 * math.sin(a), 5, 3,
                  lerp(RUG, CREAM, 0.22))


def draw_lamp_and_frame(c):
    # warm glow behind the lamp shade (concentric blended rings)
    for r in range(210, 40, -7):
        t = 1.0 - (r - 40) / 170.0
        c.ellipse(118, 228, r, r * 0.92, lerp(WALL_TOP, (255, 214, 130),
                                              0.04 + 0.22 * t * t))
    # picture frame with a fish silhouette (no text anywhere) -- smaller
    # and higher so the sofa+cat own the frame
    c.rrect(356, 52, 196, 144, 8, WOOD)
    c.rrect(368, 64, 172, 120, 5, (252, 244, 222))
    fish = (bezier_pts((396, 124), (440, 78), (490, 112)) +
            bezier_pts((490, 112), (512, 94), (518, 82)) +
            [(518, 168), (490, 140)] +
            bezier_pts((490, 140), (440, 174), (396, 124)))
    c.poly(fish, TEAL)
    c.ellipse(420, 116, 6, 6, WHITE)
    for bx, by, br in ((388, 86, 7), (402, 72, 5), (378, 102, 4)):
        c.ellipse(bx, by, br, br, TEAL_PALE)
    # floor lamp (shade + pole; base hides behind the sofa)
    c.line((118, 262), (118, 770), 10, WOOD)
    c.outlined_poly([(62, 262), (174, 262), (150, 146), (86, 146)],
                    (250, 205, 110), ow=4)
    c.ellipse(118, 262, 56, 10, (238, 186, 92))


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
    # a soft lock of shed fur: five tapered strands all curving the SAME
    # way in parallel, like a wisp of hair drifting -- never radial, so it
    # cannot read as a spider, insect or flower. Bright orange with two
    # darker strands woven through; every tip comes to a point.
    for i, oy in enumerate((-15, -8, -1, 6, 13)):
        col = color if i in (1, 3) else ORANGE_LT
        length = (46, 54, 58, 52, 44)[i] * scale
        pts = bezier_pts((cx - length / 2, cy + (oy - 4) * scale),
                         (cx - length * 0.05, cy + (oy - 15) * scale),
                         (cx + length / 2, cy + (oy + 9) * scale), steps=20)
        # taper each strand to a point at both ends, plump in the middle
        left, right = [], []
        for j, (px, py) in enumerate(pts):
            t = j / (len(pts) - 1)
            half = 2.9 * scale * math.sqrt(max(0.0, math.sin(math.pi * t)))
            qx, qy = pts[min(j + 1, len(pts) - 1)]
            wx, wy = pts[max(j - 1, 0)]
            dx, dy = qx - wx, qy - wy
            norm = math.hypot(dx, dy) or 1.0
            left.append((px - dy / norm * half, py + dx / norm * half))
            right.append((px + dy / norm * half, py - dx / norm * half))
        c.poly(left + right[::-1], col)


def fabric_texture(c, x0, y0, x1, y1, base, seed=7):
    """Very faint woven-fabric speckle (deterministic LCG, no imports)."""
    dark = lerp(base, TEAL_DK, 0.08)
    lite = lerp(base, TEAL_PALE, 0.07)
    s = seed
    for _ in range(200):
        s = (s * 1103515245 + 12345) & 0x7FFFFFFF
        px = x0 + (s % max(1, int(x1 - x0)))
        s = (s * 1103515245 + 12345) & 0x7FFFFFFF
        py = y0 + (s % max(1, int(y1 - y0)))
        c.rect(px, py, 3, 2, dark if (s >> 9) & 1 else lite)


def draw_sofa(c):
    # ground shadow + wooden legs
    c.ellipse(340, 818, 340, 42, lerp(RUG, INK, 0.35))
    for lx in (92, 560):
        c.rrect(lx, 752, 26, 62, 6, WOOD)
    # backrest shell -- taller/wider: sofa+cat fill the frame
    c.outlined_rrect(44, 292, 596, 412, 76, TEAL, outline=TEAL_DK, ow=6)
    # warm light wash down the left side of the shell
    c.rrect(58, 306, 150, 384, 60, lerp(TEAL, TEAL_PALE, 0.13))
    # two back cushions with soft top-light gradient bands
    for bx in (82, 352):
        c.outlined_rrect(bx, 320, 258, 244, 48, TEAL_MID, outline=TEAL_DK, ow=4)
        c.rrect(bx + 10, 330, 238, 74, 38, lerp(TEAL_MID, TEAL_PALE, 0.20))
        c.rrect(bx + 10, 492, 238, 62, 30, lerp(TEAL_MID, TEAL_DK, 0.16))
        fabric_texture(c, bx + 16, 336, bx + 242, 548, TEAL_MID, seed=bx)
        c.ellipse(bx + 129, 438, 9, 9, TEAL_DK)          # button
        c.line((bx + 26, 356), (bx + 26, 532), 4, lerp(TEAL_MID, TEAL_DK, 0.45))
        c.line((bx + 232, 356), (bx + 232, 532), 4, lerp(TEAL_MID, TEAL_DK, 0.45))
    # seat base + two seat cushions
    c.outlined_rrect(62, 588, 560, 184, 44, lerp(TEAL, TEAL_DK, 0.25),
                     outline=TEAL_DK, ow=6)
    c.outlined_rrect(86, 592, 256, 116, 34, TEAL_LT, outline=TEAL_DK, ow=4)
    c.rrect(96, 600, 236, 40, 26, lerp(TEAL_LT, TEAL_PALE, 0.22))
    fabric_texture(c, 100, 604, 330, 696, TEAL_LT, seed=31)
    seat_r = lerp(TEAL_LT, TEAL_MID, 0.30)
    c.outlined_rrect(356, 592, 256, 116, 34, seat_r, outline=TEAL_DK, ow=4)
    c.rrect(366, 600, 236, 40, 26, lerp(seat_r, TEAL_PALE, 0.20))
    fabric_texture(c, 370, 604, 600, 696, seat_r, seed=47)
    # ---- THE DENT: a cat-shaped hollow pressed into the right cushions
    draw_dent(c, cx=484, base=706)
    # arms (left arm carries the claw tears; right arm runs BEHIND the cat,
    # which overlaps it -- the pair read as one tight group)
    c.outlined_rrect(556, 478, 112, 298, 52, TEAL, outline=TEAL_DK, ow=6)
    c.ellipse(612, 490, 56, 36, TEAL_MID)
    c.ellipse(596, 484, 34, 22, lerp(TEAL_MID, TEAL_PALE, 0.25))
    c.outlined_rrect(30, 478, 130, 298, 58, TEAL, outline=TEAL_DK, ow=6)
    c.ellipse(95, 492, 64, 38, TEAL_MID)
    c.ellipse(76, 485, 38, 24, lerp(TEAL_MID, TEAL_PALE, 0.25))
    c.line((58, 540), (58, 742), 5, lerp(TEAL, TEAL_DK, 0.5))
    fabric_texture(c, 44, 540, 148, 756, TEAL, seed=13)
    draw_claw_tears(c)


def draw_dent(c, cx, base):
    """A cat-shaped HOLLOW pressed into the cushions -- not a black cat.

    The tell is value + edge, not just shape: the hollow is a MEDIUM teal
    shadow (never near-black), darkest at its centre and lightening toward
    the edges, with a pale rim where the cushion lip catches light at the
    top, wrinkle creases radiating outward, and orange hairs stuck in it.
    Layered, slightly shrinking silhouettes fake the soft pressed gradient.
    Ears + curled tail stay readable as the *imprint* of a sitting cat.
    """
    # wide soft depression shading across seat + lower back cushion first
    c.ellipse(cx, base - 66, 148, 128, lerp(TEAL_MID, TEAL_DK, 0.10))
    c.ellipse(cx, base - 58, 128, 110, lerp(TEAL_MID, TEAL_DK, 0.17))
    c.ellipse(cx, base + 6, 112, 26, lerp(TEAL_LT, TEAL_DK, 0.14))

    def silhouette(scale, ox, oy, color):
        S = 1.28 * scale
        def X(dx):
            return cx + dx * S + ox
        def Y(dy):
            return base + dy * S + oy
        # ears: rounded triangles, slightly soft (an imprint, not a cat)
        c.poly([(X(-50), Y(-118)), (X(-46), Y(-188)), (X(-2), Y(-140))], color)
        c.poly([(X(50), Y(-118)), (X(46), Y(-188)), (X(2), Y(-140))], color)
        c.ellipse(X(0), Y(-104), 47 * S, 43 * S, color)      # head hollow
        c.ellipse(X(0), Y(-40), 66 * S, 58 * S, color)       # body hollow
        c.ellipse(X(-58), Y(-18), 29 * S, 26 * S, color)     # haunches
        c.ellipse(X(58), Y(-18), 29 * S, 26 * S, color)
        # curled tail imprint sweeping around the base
        c.curve((X(64), Y(-34)), (X(78), Y(8)), (X(-2), Y(10)), 21 * S, color)
        c.curve((X(-2), Y(10)), (X(-60), Y(10)), (X(-76), Y(-26)), 19 * S, color)

    silhouette(1.012, -2, -4, lerp(DENT_RIM, DENT, 0.55))  # pale upper lip
    silhouette(1.0, 0, 0, DENT)                # medium-teal shadow body
    # pressed-deeper centre: many tiny value steps in one tall soft blob
    # (never a nested cat silhouette, never two hard dark circles)
    for i in range(6):
        t = i / 5.0
        c.ellipse(cx, base - 78 + 10 * t, 64 - 34 * t, 96 - 44 * t,
                  lerp(DENT, DENT_CORE, 0.16 + 0.62 * t))
    # tail imprint re-stated slightly darker, with a pale gap beneath it
    c.curve((cx + 88, base - 30), (cx + 104, base + 18), (cx - 2, base + 22),
            30, lerp(DENT, DENT_RIM, 0.35))
    c.curve((cx + 88, base - 38), (cx + 102, base + 8), (cx - 2, base + 12),
            24, lerp(DENT, DENT_CORE, 0.45))
    c.curve((cx - 2, base + 12), (cx - 78, base + 12), (cx - 98, base - 28),
            22, lerp(DENT, DENT_CORE, 0.45))
    # cushion bulge highlights either side of the hollow (fabric pushed out)
    c.curve((cx - 122, base - 150), (cx - 138, base - 70), (cx - 118, base - 4),
            6, lerp(TEAL_MID, TEAL_PALE, 0.30))
    c.curve((cx + 122, base - 150), (cx + 138, base - 70), (cx + 118, base - 4),
            6, lerp(TEAL_MID, TEAL_PALE, 0.24))
    # wrinkle creases radiating from the hollow, dark + a light twin each
    creases = ((-88, -196, -128, -226), (88, -196, 128, -226),
               (-104, -140, -146, -152), (104, -140, 146, -152),
               (-112, -76, -152, -72), (112, -76, 152, -72),
               (-104, -22, -142, -6), (104, -22, 142, -6),
               (-70, 16, -104, 34), (72, 16, 108, 34),
               (-34, -222, -44, -252), (36, -222, 48, -252))
    for x1, y1, x2, y2 in creases:
        mx, my = cx + (x1 + x2) / 2, base + (y1 + y2) / 2 - 6
        c.curve((cx + x1, base + y1), (mx, my), (cx + x2, base + y2),
                4, lerp(TEAL_MID, TEAL_DK, 0.38))
    # a soft crease where head met body, and seat-front squash line
    c.curve((cx - 46, base - 96), (cx, base - 84), (cx + 46, base - 96),
            4, lerp(DENT, TEAL_DK, 0.30))
    c.curve((cx - 96, base + 22), (cx, base + 34), (cx + 96, base + 22),
            5, lerp(TEAL_LT, TEAL_DK, 0.32))
    # orange hairs stuck IN the hollow: thin, varied, unmistakably shed fur
    hairs = ((-30, -128, -35, 13), (16, -158, 25, 12), (40, -84, -20, 11),
             (-50, -56, 40, 13), (2, -44, -45, 12), (-14, -182, 12, 10),
             (56, -26, -30, 11), (-70, -14, 18, 11))
    for fx, fy, ang, ln in hairs:
        dx = ln * math.cos(math.radians(ang))
        dy = ln * math.sin(math.radians(ang))
        c.curve((cx + fx - dx, base + fy - dy), (cx + fx, base + fy - 4),
                (cx + fx + dx, base + fy + dy), 3, ORANGE)


def draw_claw_tears(c):
    """Three clean diagonal claw tears in the left armrest.

    Each tear is one bold cream-white slash (thin dark-teal edge only, to
    keep it crisp), two or three small foam clumps along its lower side,
    and a loose fibre or two -- nothing else, so the claw marks read
    instantly even at thumbnail size.
    """
    # four irregular diagonal gashes, staggered like one downward swipe --
    # varied length/angle/width so they never read as a neat ladder
    gashes = ((52, 548, 128, 606, 15), (66, 596, 150, 668, 18),
              (48, 652, 118, 712, 13), (84, 700, 142, 748, 10))
    for x0, y0, x1, y1, w in gashes:
        # jagged dark slit (torn fabric shadow), wider mid-gash
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        c.poly([(x0, y0), (mx - 4, my - w * 0.75), (x1, y1),
                (mx + 6, my + w * 0.8), (x0 + 8, y0 + 12)], TEAL_DK)
        # cream foam bulging out unevenly: small torn patches inside the
        # dark slit, never a white caterpillar
        foam_c = (238, 222, 188)
        for t, br in ((0.24, 6), (0.50, 8), (0.76, 6)):
            bx = x0 + (x1 - x0) * t
            by = y0 + (y1 - y0) * t + w * 0.28
            c.rot_ellipse(bx, by, br * 2.1, br * 0.78, 52, foam_c)
        # a flap of torn teal fabric curling back at the top end
        c.poly([(x0, y0), (x0 - 12, y0 + 16), (x0 + 14, y0 + 20)],
               lerp(TEAL, TEAL_PALE, 0.30))
        # short dangling fibres / stuffing strands
        c.curve((x1 - 6, y1 - 4), (x1 + 6, y1 + 10), (x1 + 1, y1 + 22), 3,
                (242, 228, 196))
        c.curve((mx, my + 8), (mx + 9, my + 20), (mx + 3, my + 30), 3,
                lerp(FOAM, YELLOW, 0.30))
    # foam chunks that escaped onto the rug below the arm
    for bx, by, br in ((186, 822, 16), (214, 832, 12), (200, 806, 11),
                       (160, 840, 9)):
        c.ellipse(bx, by, br, br * 0.8, FOAM)
        c.ellipse(bx - 4, by - 4, br * 0.4, br * 0.3, WHITE)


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
    # small claw gash with foam escaping -- same culprit, same story
    c.poly([(322, 792), (362, 820), (356, 832), (318, 806)], lerp(YELLOW_D, INK, 0.45))
    for bx, by, br in ((336, 814, 10), (352, 826, 8), (326, 802, 6)):
        c.ellipse(bx, by, br, br * 0.78, FOAM)
    c.curve((356, 828), (372, 846), (366, 864), 3, FOAM)
    for fx, fy, ang in ((272, 820, -30), (300, 858, 25), (250, 846, 50)):
        dx = 11 * math.cos(math.radians(ang))
        dy = 11 * math.sin(math.radians(ang))
        c.line((fx - dx, fy - dy), (fx + dx, fy + dy), 4, ORANGE)


def draw_cat(c):
    cx = 788
    # shadow, haunches, body -- big, overlapping the sofa's right arm so
    # cat + sofa form one tight group (drawn after the sofa)
    c.ellipse(cx, 908, 206, 36, lerp(RUG, INK, 0.4))
    c.outlined_ellipse(cx - 136, 800, 76, 100, ORANGE, ow=6)
    c.outlined_ellipse(cx + 136, 800, 76, 100, ORANGE, ow=6)
    c.outlined_ellipse(cx, 698, 166, 200, ORANGE, ow=6)
    # soft fur gradient: warm light from the left, shade on the right
    c.ellipse(cx - 128, 680, 36, 150, lerp(ORANGE, ORANGE_LT, 0.45))
    c.ellipse(cx + 132, 706, 32, 144, lerp(ORANGE, ORANGE_D, 0.65))
    c.ellipse(cx - 150, 800, 26, 74, lerp(ORANGE, ORANGE_LT, 0.30))
    c.ellipse(cx + 152, 806, 24, 70, lerp(ORANGE, ORANGE_D, 0.55))
    c.ellipse(cx, 714, 88, 138, CREAM)
    c.ellipse(cx - 30, 690, 44, 96, lerp(CREAM, WHITE, 0.35))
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
    # ears: left ear tip FOLDED forward (guilty tell), right ear straight
    c.outlined_poly([(cx - 134, 404), (cx - 104, 248), (cx - 14, 348)],
                    ORANGE, ow=6)
    c.poly([(cx - 112, 384), (cx - 94, 296), (cx - 42, 352)], PINK)
    # folded tip flap hanging over the ear front, darker underside
    c.outlined_poly([(cx - 104, 248), (cx - 62, 238), (cx - 70, 292),
                     (cx - 92, 282)], lerp(ORANGE, ORANGE_D, 0.45), ow=4)
    c.outlined_poly([(cx + 134, 404), (cx + 102, 246), (cx + 18, 348)],
                    ORANGE, ow=6)
    c.poly([(cx + 112, 384), (cx + 96, 290), (cx + 42, 352)], PINK)
    # head, bigger; warm light left, shade right
    c.outlined_ellipse(cx, 468, 168, 150, ORANGE, ow=6)
    c.ellipse(cx - 118, 446, 44, 92, lerp(ORANGE, ORANGE_LT, 0.40))
    c.ellipse(cx + 136, 512, 34, 70, ORANGE_D)   # cheek shading
    c.ellipse(cx - 140, 528, 28, 58, lerp(ORANGE, ORANGE_D, 0.35))
    # forehead + cheek tabby stripes
    for sx, sy, ex, ey in ((cx - 46, 340, cx - 42, 378), (cx, 334, cx, 374),
                           (cx + 46, 340, cx + 42, 378),
                           (cx - 152, 484, cx - 114, 492),
                           (cx - 150, 520, cx - 114, 522),
                           (cx + 152, 484, cx + 114, 492),
                           (cx + 150, 520, cx + 114, 522)):
        c.line((sx, sy), (ex, ey), 9, ORANGE_D)
    # muzzle
    c.ellipse(cx, 546, 68, 44, CREAM)
    # EXTREME side-eye: pupils slammed to the far RIGHT corner, away from
    # the sofa (which is on the cat's left) -- "never met that sofa"
    for ex in (cx - 68, cx + 68):
        c.outlined_ellipse(ex, 462, 38, 46, WHITE, ow=5)
        c.ellipse(ex + 21, 442, 14, 18, INK)          # pupil in far corner
        c.ellipse(ex + 16, 435, 5, 6, WHITE)
        # upper lid line pressing down on the sofa side: shifty
        c.curve((ex - 36, 438), (ex - 4, 420), (ex + 34, 434), 6, INK)
    # asymmetric brows: left shot up, right slanted -- pure overacting
    c.curve((cx - 110, 392), (cx - 68, 366), (cx - 28, 388), 8, INK)
    c.curve((cx + 28, 404), (cx + 68, 388), (cx + 110, 406), 8, INK)
    # nose + tense wavy mouth (holding in a confession)
    c.poly([(cx - 15, 526), (cx + 15, 526), (cx, 544)], NOSE)
    wave = [(cx - 36 + 6 * i, 566 + 3.6 * math.sin(i * 1.9))
            for i in range(13)]
    c.polyline(wave, 6, INK)
    # one sweat drop sliding off the temple
    c.poly([(cx + 146, 392), (cx + 160, 420), (cx + 134, 422)], (140, 205, 235))
    c.ellipse(cx + 147, 416, 14, 12, (140, 205, 235))
    c.ellipse(cx + 142, 411, 5, 4, WHITE)
    # whiskers
    for sx, sy, ex, ey in ((cx - 58, 538, cx - 166, 520),
                           (cx - 60, 556, cx - 164, 560),
                           (cx + 58, 538, cx + 166, 520),
                           (cx + 60, 556, cx + 164, 560)):
        c.line((sx, sy), (ex, ey), 4, (250, 248, 240))
    # the smoking gun, SMALL: an irregular foam clump stuck to the side of
    # the right ear (not a chef hat), plus a bit on the left front paw
    for bx, by, br in ((cx + 116, 306, 13), (cx + 130, 320, 9),
                       (cx + 104, 322, 8), (cx + 122, 292, 7)):
        c.ellipse(bx, by, br + 3, (br + 3) * 0.88, INK)
    for bx, by, br in ((cx + 116, 306, 13), (cx + 130, 320, 9),
                       (cx + 104, 322, 8), (cx + 122, 292, 7)):
        c.ellipse(bx, by, br, br * 0.88, FOAM)
    c.ellipse(cx + 111, 300, 5, 4, WHITE)
    for bx, by, br in ((cx - 74, 856, 10), (cx - 58, 866, 7), (cx - 86, 868, 6)):
        c.ellipse(bx, by, br, br * 0.82, FOAM)


def paw_print(c, cx, cy, scale, ang, color):
    """One faint paw print in foam dust: pad + four toes."""
    a = math.radians(ang)
    def rot(dx, dy):
        return (cx + (dx * math.cos(a) - dy * math.sin(a)) * scale,
                cy + (dx * math.sin(a) + dy * math.cos(a)) * scale)
    px, py = rot(0, 5)
    c.ellipse(px, py, 12 * scale, 9 * scale, color)
    for dx, dy in ((-12, -6), (-4, -11), (5, -11), (12, -5)):
        tx, ty = rot(dx, dy)
        c.ellipse(tx, ty, 4.6 * scale, 6 * scale, color)


def draw_fur(c):
    # NO floating fur: shed hair only where it landed -- on the sofa, the
    # seat edge, and the rug between sofa and cat. Thin stray strands.
    strands = ((238, 430, -25), (196, 640, -40), (392, 716, 15),
               (548, 736, -30), (452, 792, -15), (128, 884, 20),
               (330, 742, -50))
    for fx, fy, ang in strands:
        dx = 12 * math.cos(math.radians(ang))
        dy = 12 * math.sin(math.radians(ang))
        c.curve((fx - dx, fy - dy), (fx, fy - 4), (fx + dx, fy + dy), 3, ORANGE)
    # evidence trail: foam-dust paw prints from the sofa base to the cat
    dust = lerp(RUG, (232, 212, 182), 0.38)
    for px, py, s, ang in ((472, 838, 0.85, 68), (534, 868, 0.9, 58),
                           (590, 842, 0.85, 72), (642, 878, 0.95, 60)):
        paw_print(c, px, py, s, ang, dust)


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
    """2x2 box average to 1024x1024, with a whisper of vignette and warm
    light falling from the lamp side (separable per-axis factors)."""
    fx = []
    for x in range(OUT):
        edge = abs(x - OUT / 2) / (OUT / 2)
        warm = 1.0 + 0.035 * (1.0 - x / OUT)      # lamp glow from the left
        fx.append((1.0 - 0.10 * edge ** 3) * warm)
    fy = []
    for y in range(OUT):
        edge = abs(y - OUT / 2) / (OUT / 2)
        fy.append(1.0 - 0.10 * edge ** 3)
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
