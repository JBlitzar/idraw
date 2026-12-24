import math
import cmath
import random
from copy import deepcopy
from dataclasses import dataclass

import opensimplex

from pp import greedy_linemerge_reorder_kdtree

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

    out = greedy_linemerge_reorder_kdtree(out)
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


# --- sheet 2 designs ---


def _mapped_squares(w, h, f, x0d, x1d, y0d, y1d, nx, ny, cover):
    # jittered rotated squares through a conformal map. cover=True scales so
    # the image overflows the frame (clipping prunes it); cover=False fits.
    cells = []
    allpts = []
    dx, dy = (x1d - x0d) / nx, (y1d - y0d) / ny
    for i in range(nx):
        for j in range(ny):
            cx = x0d + (i + 0.5) * dx + random.uniform(-0.3, 0.3) * dx
            cy = y0d + (j + 0.5) * dy + random.uniform(-0.3, 0.3) * dy
            th = random.uniform(0, math.pi)
            s = 0.5 * min(dx, dy) * random.uniform(0.6, 1.0)
            corners = [
                complex(
                    cx + s * math.cos(th + q * math.pi / 2),
                    cy + s * math.sin(th + q * math.pi / 2),
                )
                for q in range(4)
            ]
            pts = []
            for q in range(4):
                a, b = corners[q], corners[(q + 1) % 4]
                for k in range(4):
                    pts.append(a + (b - a) * (k / 4))
            m = [f(p) for p in pts]
            m.append(m[0])
            cells.append(m)
            allpts += m
    xs = [p.real for p in allpts]
    ys = [p.imag for p in allpts]
    fit = min((w - 0.1) / (max(xs) - min(xs)), (h - 0.1) / (max(ys) - min(ys)))
    sc = max((w - 0.1) / (max(xs) - min(xs)), (h - 0.1) / (max(ys) - min(ys))) if cover else fit
    ox = (w - sc * (max(xs) + min(xs))) / 2
    oy = (h - sc * (max(ys) + min(ys))) / 2
    return [[(p.real * sc + ox, p.imag * sc + oy) for p in cell] for cell in cells]


def conformal_exp(w, h):
    # e^z: log-polar zoom, scaled to overflow so it covers the whole bookmark
    return _mapped_squares(w, h, cmath.exp, -1.4, 0.9, -1.3, 1.3, 7, 18, cover=True)


def conformal_sin(w, h):
    # sin(z): ellipse/hyperbola orthogonal mesh, fits the tall frame natively
    return _mapped_squares(w, h, cmath.sin, -0.3, 0.3, -1.65, 1.65, 6, 18, cover=False)


def conformal_joukowski(w, h):
    # z + c/z dipole: pinch distortion at the origin, cover-scaled and pruned
    return _mapped_squares(
    )


def square_field(w, h):
    # giant grid of rotated squares well past the frame edges; clipping prunes
    sp = 0.14
    nx, ny = int((w + 1.0) / sp), int((h + 1.0) / sp)
    cells = []
    for i in range(nx):
        for j in range(ny):
            cx = -0.5 + (i + 0.5) * sp
            cy = -0.5 + (j + 0.5) * sp
            th = random.uniform(0, math.pi)
            s = sp * 0.5 * random.uniform(0.7, 1.0)
            pts = []
            for q in range(4):
                a = th + q * math.pi / 2
                pts.append((cx + s * math.sqrt(2) * math.cos(a), cy + s * math.sqrt(2) * math.sin(a)))
            pts.append(pts[0])
            cells.append(pts)
    return cells


# Code 39: 9 elements per char (b,s,b,s,b,s,b,s,b), n=narrow w=wide
CODE39 = {
    "H": "wnnnnwnnw",
    "E": "wnnnwwnnn",
    "L": "nnwnnnnww",
    "O": "wnnnwnnwn",
    " ": "nwwnnnwnn",
    "W": "wwwnnnnnn",
    "R": "wnnnnnwwn",
    "D": "nnnnwwnnw",
    "*": "nwnnwnwnn",
}


def barcode(w, h):
    # real Code 39 of "HELLO WORLD", drawn so the stripes run across the
    # bookmark's long axis (vertical once rotated)
    narrow = 0.022
    msg = "*HELLO WORLD*"
    units = 16 * len(msg) + 12  # 15/char + separator, plus quiet zones
    y = h / 2 - units * narrow / 2

    def bar(bx, bw):
        cy = bx + bw / 2
        if bw <= narrow:
            paths.append([(0.06, cy), (w - 0.06, cy)])
        else:
            for off in (-0.018, 0.018):
                paths.append([(0.06, cy + off), (w - 0.06, cy + off)])

    paths = []
    for c in msg:
        pat = CODE39[c]
        for i, e in enumerate(pat):
            bw = (3 if e == "w" else 1) * narrow
            if i % 2 == 0:
                bar(y, bw)
            y += bw
        y += narrow  # inter-character space
    return paths


def fourier_square(w, h):
    # pure sine for the first stretch, harmonics ramping to 61 by 45% of the
    # length, then a square wave flat enough that the Gibbs ripple disappears
    f0 = 2 * math.pi / 1.25
    K = 61
    t1, t2 = 0.15 * h, 0.45 * h
    pts = []
    t = 0.0
    while t <= h + 1e-9:
        u = min(max((t - t1) / (t2 - t1), 0.0), 1.0)
        k = 1 + int(K * u)
        v = sum(math.sin(n * f0 * t) / n for n in range(1, k + 1, 2))
        pts.append((w / 2 + 0.55 * (4 / math.pi) * v, t))
        t += 0.002
    return [pts]


def blank(w, h):
    return []


def guilloche(w, h):
    cx = w / 2
    paths = []
    for cy in (h * 0.3, h * 0.7):
        for sc in (1.0, 0.85):
            pts = []
            n = 1200
            for i in range(n + 1):
                th = 2 * math.pi * i / n
                r = sc * (0.52 + 0.16 * math.sin(7 * th) + 0.05 * math.sin(17 * th + 1.3))
                pts.append((cx + r * math.cos(th), cy + r * math.sin(th)))
            paths.append(pts)
    return paths


def harmonograph(w, h):
    cx = w / 2
    paths = []
    for cy, (f1, f2, p1) in ((h * 0.28, (2, 3, math.pi / 2)), (h * 0.72, (3, 4, 0.0))):
        pts = []
        n = 4000
        T = 16 * math.pi
        for i in range(n + 1):
            t = T * i / n
            x = 0.62 * math.sin(f1 * t + p1) * math.exp(-0.03 * t)
            y = 0.62 * math.sin(f2 * t) * math.exp(-0.045 * t)
            pts.append((cx + x, cy + y))
        paths.append(pts)
    return paths


def hilbert(w, h):
    # order-5 Hilbert curve in a centered square
    n = 32
    side = 1.6
    ox, oy = w / 2 - side / 2, h / 2 - side / 2

    def d2xy(d):
        rx = ry = 0
        x = y = 0
        s = 1
        t = d
        while s < n:
            rx = 1 & (t // 2)
            ry = 1 & (t ^ rx)
            if ry == 0:
                if rx == 1:
                    x = s - 1 - x
                    y = s - 1 - y
                x, y = y, x
            x += s * rx
            y += s * ry
            t //= 4
            s *= 2
        return x, y

    pts = [
        (ox + (x + 0.5) * side / n, oy + (y + 0.5) * side / n)
        for x, y in (d2xy(d) for d in range(n * n))
    ]
    return [pts]


def twisted_stack(w, h):
    n = 40
    rc = 1.1 * math.sqrt(2) / 2
    paths = []
    for i in range(n):
        t = i / (n - 1)
        cy = 0.3 + t * (h - 0.6)
        ang = t * math.radians(75) + math.pi / 4
        pts = []
        for q in range(5):
            a = ang + q * math.pi / 2
            pts.append((w / 2 + rc * math.cos(a), cy + rc * math.sin(a)))
        paths.append(pts)
    return paths


DESIGNS2 = [
    conformal_exp,
    conformal_sin,
    conformal_joukowski,
    square_field,
    barcode,
    fourier_square,
    blank,
]


def rotate_paths(paths):
    # tall (SW x SH) -> wide (SH x SW), design's bottom edge ends up on the left
    return [[(y, SW - x) for (x, y) in path] for path in paths]


def plot_sheet(ad, designs, mirror: bool):
    rows = math.ceil(len(designs) / COLS)
    total_w = COLS * SH + (COLS - 1) * GAP
    total_h = rows * SW + (rows - 1) * GAP
    x0 = (SHEET_W - total_w) / 2
    y0 = (SHEET_H - total_h) / 2
    for i, design in enumerate(designs):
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

    for si, designs in enumerate([DESIGNS, DESIGNS2]):
        plot_sheet(ad, designs, mirror=False)
        ad.penup()
        ad.goto(0, 0)
        if si == 0:
            input("Front done. Flip the paper on its short edge, then press Enter...")
        else:
            input("Swap in a new sheet, then press Enter...")
        plot_sheet(ad, designs, mirror=True)
        ad.penup()
        ad.goto(0, 0)
        if si == 0:
            input("Back done. Remove the sheet and load a fresh one, then press Enter...")

    ad.penup()
    ad.goto(0, 0)
    ad.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
