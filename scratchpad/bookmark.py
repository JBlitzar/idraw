import math
import random
from copy import deepcopy
from dataclasses import dataclass

import opensimplex

opensimplex.seed(7)

random.seed(4)

SW, SH = 1.75, 5.0       # short, long axis of the design (designs build tall)
COLS, ROWS = 2, 4
GAP = 0.15               # gap between bookmarks on the sheet
SHEET_W, SHEET_H = 11.0, 8.5


def draw_polyline(ad, vertices: list[tuple[float, float]]):
    if len(vertices) >= 2:
        ad.draw_path([[x, y] for (x, y) in vertices])
    elif len(vertices) == 1:
        ad.moveto(vertices[0][0], vertices[0][1])


@dataclass(frozen=True, slots=True)
class markframe:
    x: float
    y: float
    w: float
    h: float


def clip_segment(p0, p1, frame: markframe):
    """Liang-Barsky clip; returns the visible sub-segment or None."""
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, x0 - frame.x),
        (dx, frame.x + frame.w - x0),
        (-dy, y0 - frame.y),
        (dy, frame.y + frame.h - y0),
    ):
        if p == 0:
            if q < 0:
                return None
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
    if t0 > t1:
        return None
    return (x0 + t0 * dx, y0 + t0 * dy), (x0 + t1 * dx, y0 + t1 * dy)


def draw_paths_in_frame(ad, paths: list[list[tuple[float, float]]], frame: markframe):
    shifted = [
        [(x + frame.x, y + frame.y) for (x, y) in path] for path in paths
    ]
    out = []
    cur = []

    def flush():
        nonlocal cur
        if len(cur) > 1:
            out.append(deepcopy(cur))
        cur = []

    for path in shifted:
        flush()
        for i in range(len(path) - 1):
            seg = clip_segment(path[i], path[i + 1], frame)
            if seg is None:
                flush()
                continue
            a, b = seg
            if cur and math.dist(cur[-1], a) > 1e-9:
                flush()
            if not cur:
                cur = [a]
            if math.dist(cur[-1], b) > 1e-9:
                cur.append(b)
    flush()

    for path in out:
        draw_polyline(ad, path)


def circle(cx, cy, r, seg=0.015):
    n = max(10, int(2 * math.pi * r / seg))
    return [
        (cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n))
        for i in range(n + 1)
    ]


# --- designs: each returns paths in local frame coords [0,w] x [0,h] ---


def schotter(w, h):
    nx, ny = 8, 24
    cw, ch = w / nx, h / ny
    s = min(cw, ch) * 0.42
    paths = []
    for j in range(ny):
        t = j / (ny - 1)  # chaos grows toward the top
        for i in range(nx):
            ang = random.uniform(-1, 1) * math.radians(30) * t
            dx = random.uniform(-1, 1) * cw * 0.35 * t
            dy = random.uniform(-1, 1) * ch * 0.35 * t
            cx, cy = (i + 0.5) * cw + dx, h - (j + 0.5) * ch + dy
            ca, sa = math.cos(ang), math.sin(ang)
            corners = [(-s, -s), (s, -s), (s, s), (-s, s), (-s, -s)]
            paths.append(
                [(cx + vx * ca - vy * sa, cy + vx * sa + vy * ca) for vx, vy in corners]
            )
    return paths


def dissolve_dots(w, h):
    # variable-radius dart throwing: tiny dots at the bottom, sparse big ones at top
    def radius(y):
        t = y / h
        return 0.025 + 0.075 * t**1.5

    cell = 0.025
    grid: dict[tuple[int, int], list] = {}
    pts = []
    for _ in range(60000):
        x, y = random.uniform(0, w), random.uniform(0, h)
        r = radius(y)
        ix, iy = int(x / cell), int(y / cell)
        reach = int((r + 0.11) / cell) + 1
        ok = True
        for gx in range(ix - reach, ix + reach + 1):
            for gy in range(iy - reach, iy + reach + 1):
                for px, py, pr in grid.get((gx, gy), ()):
                    if (x - px) ** 2 + (y - py) ** 2 < (r + pr + 0.03) ** 2:
                        ok = False
                        break
                if not ok:
                    break
            if not ok:
                break
        if ok:
            pts.append((x, y, r))
            grid.setdefault((ix, iy), []).append((x, y, r))
    return [circle(x, y, r) for x, y, r in pts]




def dissolve_dots2(w, h):
    # variable-radius dart throwing: tiny dots at the bottom, sparse big ones at top
    def radius(y):
        t = 1
        return 0.025 + 0.075 * t**1.5

    cell = 0.025
    grid: dict[tuple[int, int], list] = {}
    pts = []
    for _ in range(60000):
        x, y = random.uniform(0, w), random.uniform(0, h)
        r = radius(y)
        ix, iy = int(x / cell), int(y / cell)
        reach = int((r + 0.11) / cell) + 1
        ok = True
        for gx in range(ix - reach, ix + reach + 1):
            for gy in range(iy - reach, iy + reach + 1):
                for px, py, pr in grid.get((gx, gy), ()):
                    if (x - px) ** 2 + (y - py) ** 2 < (r + pr + 0.03) ** 2:
                        ok = False
                        break
                if not ok:
                    break
            if not ok:
                break
        if ok:
            pts.append((x, y, r))
            grid.setdefault((ix, iy), []).append((x, y, r))
    return [circle(x, y, r) for x, y, r in pts]

def warped_stripes(w, h):
    # vertical lines pushed sideways by domain-warped noise (marble grain)
    sp = 0.055
    n = int(w / sp)
    s = 1.2
    paths = []
    for i in range(n + 1):
        x0 = i * w / n
        pts = []
        y = 0.0
        while y <= h + 1e-9:
            n1 = opensimplex.noise2(x0 * s, y * s)
            n2 = opensimplex.noise2(x0 * s + 2.0 * n1 + 5.0, y * s + 2.0 * n1)
            pts.append((x0 + 0.22 * n2, y))
            y += 0.03
        paths.append(pts)
    return paths


def moire(w, h):
    c1 = (w * 0.40, h * 0.62)
    c2 = (w * 0.60, h * 0.38)
    rmax = math.hypot(w, h)
    paths = []
    r = 0.06
    while r < rmax:
        paths.append(circle(*c1, r))
        paths.append(circle(*c2, r))
        r += 0.07
    return paths


def warped_grid(w, h):
    # square grid, warp amplitude grows toward the top
    sp = 0.05
    nx, ny = int(round(w / sp)), int(round(h / sp))
    s = 2.0

    def warp(x, y):
        t = y / h
        n1 = opensimplex.noise2(x * s, y * s)
        n2 = opensimplex.noise2(x * s + 2.0 * n1 + 7.0, y * s + 2.0 * n1)
        n3 = opensimplex.noise2(x * s + 3.3, y * s + 8.8)
        amp = 0.02 + 0.10 * t
        return (x + amp * n2, y + amp * n3)

    paths = []
    step = 0.04
    for j in range(ny + 1):
        y0 = j * h / ny
        pts = []
        x = 0.0
        while x <= w + 1e-9:
            pts.append(warp(x, y0))
            x += step
        paths.append(pts)
    for i in range(nx + 1):
        x0 = i * w / nx
        pts = []
        y = 0.0
        while y <= h + 1e-9:
            pts.append(warp(x0, y))
            y += step
        paths.append(pts)
    return paths


def warped_grid2(w, h):
    # square grid, warp amplitude grows toward the top
    sp = 0.05
    nx, ny = int(round(w / sp)), int(round(h / sp))
    s = 2.0

    def warp(x, y):
        t = 1
        n1 = opensimplex.noise2(x * s, y * s)
        n2 = opensimplex.noise2(x * s + 2.0 * n1 + 7.0, y * s + 2.0 * n1 + 7.0)
        n3 = opensimplex.noise2(x * s + 3.3, y * s + 3.3)
        amp = 0.02 + 0.10 * t
        return (x + amp * n2, y + amp * n3)

    paths = []
    step = 0.04
    for j in range(ny + 1):
        y0 = j * h / ny
        pts = []
        x = 0.0
        while x <= w + 1e-9:
            pts.append(warp(x, y0))
            x += step
        paths.append(pts)
    for i in range(nx + 1):
        x0 = i * w / nx
        pts = []
        y = 0.0
        while y <= h + 1e-9:
            pts.append(warp(x0, y))
            y += step
        paths.append(pts)
    return paths



DESIGNS = [schotter, dissolve_dots, warped_grid2, warped_stripes, moire, warped_grid, dissolve_dots2, schotter]


def rotate_paths(paths):
    # tall (SW x SH) -> wide (SH x SW), design's bottom edge ends up on the left
    return [[(y, SW - x) for (x, y) in path] for path in paths]


def plot_sheet(ad, mirror: bool):
    total_w = COLS * SH + (COLS - 1) * GAP
    total_h = ROWS * SW + (ROWS - 1) * GAP
    x0 = (SHEET_W - total_w) / 2
    y0 = (SHEET_H - total_h) / 2
    for i, design in enumerate(DESIGNS):
        col, row = i % COLS, i // COLS
        fx = x0 + col * (SH + GAP)
        fy = y0 + total_h - (row + 1) * SW - row * GAP
        frame = markframe(fx, fy, SH, SW)
        print(f"Building {design.__name__}...")
        paths = rotate_paths(design(SW, SH))
        if mirror:
            # flip on the short edge mirrors x; pre-mirror so the back lines up
            paths = [[(SH - x, y) for (x, y) in path] for path in paths]
            frame = markframe(SHEET_W - (frame.x + frame.w), frame.y, frame.w, frame.h)
        draw_paths_in_frame(ad, paths, frame)


def main():
    from fake_ad import FakeAD

    try:
        ad = FakeAD()
    except Exception:
        from pyaxidraw import axidraw

        ad = axidraw.AxiDraw()

    ad.interactive()
    ad.options.speed_pendown = 80
    ad.options.speed_penup = 100
    ad.options.pen_rate_lower = 100
    ad.options.pen_rate_raise = 100
    if not ad.connect():
        return 1

    ad.penup()

    plot_sheet(ad, mirror=False)
    ad.penup()
    ad.goto(0, 0)
    input("Front done. Flip the paper on its short edge, then press Enter...")
    plot_sheet(ad, mirror=True)

    ad.penup()
    ad.goto(0, 0)
    ad.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
