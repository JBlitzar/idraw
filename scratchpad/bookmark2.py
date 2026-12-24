import cmath
import math
import random

try:
    from scratchpad.bookmark import plot_sheet
except ImportError:
    from bookmark import plot_sheet

random.seed(4)

SLERP_SHARPNESS = 0.2    # sigmoid steepness knob for harmonic fade-ins


def _poisson(x0d, x1d, y0d, y1d, min_dist, tries=250000):
    cell = min_dist
    grid: dict[tuple[int, int], list] = {}
    pts = []
    for _ in range(tries):
        cx = random.uniform(x0d, x1d)
        cy = random.uniform(y0d, y1d)
        ix, iy = int((cx - x0d) / cell), int((cy - y0d) / cell)
        ok = True
        for gx in range(ix - 2, ix + 3):
            for gy in range(iy - 2, iy + 3):
                for px, py in grid.get((gx, gy), ()):
                    if (cx - px) ** 2 + (cy - py) ** 2 < min_dist**2:
                        ok = False
                        break
                if not ok:
                    break
            if not ok:
                break
        if ok:
            pts.append((cx, cy))
            grid.setdefault((ix, iy), []).append((cx, cy))
    return pts


def _mapped_squares(w, h, f, x0d, x1d, y0d, y1d, min_dist, cover, avoid=None, cap=None):
    # poisson-sample a big field of squares in the domain, map through f,
    # then scale to overflow (clipping prunes) or fit. avoid: list of
    # (x, y, r) domain circles to skip; cap: drop cells with |f| > cap.
    cells = []
    allpts = []
    for cx, cy in _poisson(x0d, x1d, y0d, y1d, min_dist):
        if avoid and any((cx - ax) ** 2 + (cy - ay) ** 2 < ar**2 for ax, ay, ar in avoid):
            continue
        th = random.uniform(0, math.pi)
        s = 0.45 * min_dist * random.uniform(0.7, 1.1)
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
        if cap and any(abs(p) > cap for p in m):
            continue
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
    # e^z: log-polar zoom with the singularity offset left, cover-scaled
    return _mapped_squares(w, h, cmath.exp, -1.5, 1.2, -1.5, 1.5, 0.14, cover=True)


def conformal_pow(w, h):
    # z^2: parabolic swirl, scale grows linearly with radius
    return _mapped_squares(w, h, lambda z: z * z, -1.7, 1.7, -1.7, 1.7, 0.13, cover=True)


def conformal_mobius(w, h):
    # double zeros at (0.9, 1.25) and (0.9, 3.75): each piles squares at an
    # image point, and f(sigma(z)) = conj(f(z)) for sigma the reflection in
    # y=2.5, so the pair lands exactly mirrored on the rotated bookmark
    p1 = complex(0.9, 1.25)
    p2 = complex(0.9, 3.75)

    def f(z):
        return ((z - p1) * (z - p2)) ** 2 - (z - 2.5j) + 0.85

    return _mapped_squares(
        w, h, f, -0.3, w + 0.3, -0.3, h + 0.3, 0.07,
        cover=True, cap=3.5,
    )


def conformal_sin_inv(w, h):
    # sin(1/z): oscillation cascade piling up at the origin
    return _mapped_squares(
        w, h, lambda z: cmath.sin(1 / z), -1.5, 1.5, -1.5, 1.5, 0.09,
        cover=True, avoid=[(0.0, 0.0, 0.32)], cap=6,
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
    # real Code 39 of "HELLO WORLD", stripes run across the long axis
    # (vertical once rotated)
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
    # sine at the start, harmonics fading in per (t/h)^3 with a sigmoid slerp
    # at each inclusion (no partial-sum jumps, Gibbs ripple kept)
    f0 = 2 * math.pi / 1.25
    K = 61
    # harmonic n (odd, >=3) fades in around t_n = h*((n-1)/K)^(1/3)
    starts = {}
    for n in range(3, K + 1, 2):
        t_n = h * ((n - 1) / K) ** (1 / 3)
        width = max(0.002, min(0.04, 0.15 / (f0 * n)))
        starts[n] = (t_n, SLERP_SHARPNESS / width)
    pts = []
    t = 0.0
    while t <= h + 1e-9:
        v = math.sin(f0 * t)
        for n, (t_n, S) in starts.items():
            if t > t_n - 0.01:
                s = 1 / (1 + math.exp(-S * (t - t_n)))
                v += s * math.sin(n * f0 * t) / n
        pts.append((w / 2 + 0.55 * (4 / math.pi) * v, t))
        t += 0.002
    return [pts]


def blank(w, h):
    return []


def conformal_tripoles(w, h):
    # sum of three simple poles just outside the page: no singularities in
    # the domain, the whole field warps toward the nearest pole
    poles = ((-1.6, 1.2, 1.5), (3.3, 3.8, 1.5), (0.9, 6.8, 1.5))

    def f(z):
        return sum(c / (z - complex(px, py)) for px, py, c in poles)

    return _mapped_squares(
        w, h, f, -0.3, w + 0.3, -0.3, h + 0.3, 0.10,
        cover=True, cap=14,
    )


DESIGNS2 = [
    conformal_exp,
    #conformal_pow,
   conformal_mobius,
   conformal_tripoles,
    #conformal_sin_inv,
    #square_field,
    #barcode,
    fourier_square,
    #blank,
    blank,blank,
    blank,blank,
    blank,blank,
]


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

    plot_sheet(ad, DESIGNS2, mirror=False)
    ad.penup()
    ad.goto(0, 0)
    input("Front done. Flip the paper on its short edge, then press Enter...")
    plot_sheet(ad, DESIGNS2, mirror=True)

    ad.penup()
    ad.goto(0, 0)
    ad.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
