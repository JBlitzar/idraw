import cv2
import numpy as np
from tqdm import trange
import math
from fake_ad import FakeAD

W, H = 5.5, 8.5#8.5, 11                 # inches, portrait
PPI = 200                        # mask resolution
CELL = 0.12                 # hex center-to-center spacing (inches)
ANGLES = (0, 20, 40)             # c, m, y grid rotations (degrees)
COLORS = ("gold", "cyan", "magenta")
OFFSETS = {"cyan": (-0.4, 0.0), "magenta": (0.0, 0.0), "gold": (0.4, 0.0)}
LINE_W = 0.05

def shift_pts(pts, dx, dy):
    """Shift sample polygon (inches) so the mask appears moved by (dx, dy) cells."""
    return [(W - (x - dx * CELL), H - (y - dy * CELL)) for x, y in pts]

def fill_disc(cx, cy, R, w=LINE_W, seg=0.01):
    """Fill a disc of outer radius R with concentric rings, outside in.
    - R <= w/2: the pen footprint covers it, so draw a dot
    - otherwise: draw the outline with its outer ink edge at R (centerline R - w/2),
      then recurse on the remaining inner disc of radius R - w"""
    paths = []
    while R > 0:
        if R <= w / 2:
            paths.append([(cx, cy), (cx + 1e-3, cy)])
            break
        rc = R - w / 2
        paths.append(circle(cx, cy, rc, n=max(12, int(2 * math.pi * rc / seg))))
        R -= w
    return paths

def draw_polyline(ad, vertices: list[tuple[float, float]]):
    if len(vertices) >= 2:
        ad.draw_path([[x, y] for (x, y) in vertices])
    elif len(vertices) == 1:
        ad.moveto(vertices[0][0], vertices[0][1])


def make_mask():
    m = np.zeros((int(H * PPI), int(W * PPI)), np.uint8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    lines = ["Happy", "Birthday!"]
    scale = 0.8 * m.shape[1] / cv2.getTextSize(lines[1], font, 1, 1)[0][0]
    th = max(1, int(scale * 3))
    sizes = [cv2.getTextSize(s, font, scale, th)[0] for s in lines]
    gap = int(0.5 * sizes[0][1])
    y = (m.shape[0] - (sum(h for _, h in sizes) + gap)) // 2
    for s, (tw, h) in zip(lines, sizes):
        y += h
        cv2.putText(m, s, ((m.shape[1] - tw) // 2, y - PPI * 1), font, scale, 1, th, cv2.LINE_AA)
        y += gap
    return m


def hex_cells(angle):
    """Yield (cx, cy, hexagon verts) in inches for a hex lattice rotated about the page center."""
    a = math.radians(angle)
    ca, sa = math.cos(a), math.sin(a)
    r = CELL / math.sqrt(3)
    verts = [(r * math.cos(math.radians(30 + 60 * k)), r * math.sin(math.radians(30 + 60 * k)))
             for k in range(6)]
    n = int(math.hypot(W, H) / CELL) + 2
    for j in range(-n, n + 1):
        for i in range(-n, n + 1):
            x, y = CELL * (i + j / 2), CELL * math.sqrt(3) / 2 * j
            cx, cy = W / 2 + x * ca - y * sa, H / 2 + x * sa + y * ca
            if -CELL < cx < W + CELL and -CELL < cy < H + CELL:
                yield cx, cy, [(cx + vx * ca - vy * sa, cy + vx * sa + vy * ca) for vx, vy in verts]

def coverage(padded, pad, hexpts):
    p = np.array(hexpts) * PPI + pad
    x0, y0 = np.floor(p.min(0)).astype(int)
    x1, y1 = np.ceil(p.max(0)).astype(int) + 1
    roi = padded[y0:y1, x0:x1]
    cell = np.zeros(roi.shape, np.uint8)  # explicit contiguous buffer
    cv2.fillConvexPoly(cell, np.round(p - [x0, y0]).astype(np.int32), 1)
    return (roi & cell).sum() / max(1, cell.sum())

def circle(cx, cy, r, n=24):
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n))
            for k in range(n + 1)]


def main():

    try:
        ad = FakeAD()
        ad.pen_w(LINE_W)
    except Exception as e:
        from pyaxidraw import axidraw
        ad = axidraw.AxiDraw()

    ad.interactive()
    ad.options.speed_pendown = 80
    ad.options.speed_penup = 80
    ad.options.pen_rate_lower = 100
    ad.options.pen_rate_raise = 100
    if not ad.connect():
        return 1

    mask = make_mask()
    pad = int(2 * CELL * PPI) + 2
    padded = np.pad(mask, pad)


    ad.penup()
    for angle, color in zip(ANGLES, COLORS):
        ad._color = color
        input(f"insert {color}")
        if input("skip?") == "y":
            continue
        dx, dy = OFFSETS[color]
        for cx, cy, hexpts in hex_cells(angle):
            f = coverage(padded, pad, shift_pts(hexpts, dx, dy))
            if f > 0.01:
                for pts in fill_disc(cx, cy, f * CELL / 2):
                    draw_polyline(ad, pts)

    ad.penup()
    ad.goto(0, 0)
    ad.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
