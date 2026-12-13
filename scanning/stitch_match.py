import cv2
import numpy as np

from scanning.stitch_tiles import parallel

CANDIDATES = 8
MIN_SHIFT = 0.3  # fraction of lens radius; excludes the zero-shift peak and sidelobes of the shared lens window and JPEG grid


def tile_spectra(images):
    size = cv2.getOptimalDFTSize(2 * images[0].shape[0])
    return size, parallel(lambda image: np.fft.rfft2(image, s=(size, size)).astype(np.complex64), images, "Transform")


def subpixel(left, center, right):
    denominator = left - 2 * center + right
    return 0.5 * (left - right) / denominator if denominator < 0 else 0.0


def shift_candidates(spectrum_a, spectrum_b, size, radius):
    """Top phase-correlation peaks as rows of (dx, dy, score), where b(u) ≈ a(u - (dx, dy)); score is in noise sigmas."""
    cross = spectrum_b * np.conj(spectrum_a)
    cross /= np.abs(cross) + 1e-12
    surface = np.fft.fftshift(np.fft.irfft2(cross, s=(size, size))).astype(np.float32)
    center = size // 2
    yy, xx = np.ogrid[:size, :size]
    surface[(xx - center) ** 2 + (yy - center) ** 2 < (MIN_SHIFT * radius) ** 2] = 0
    # Peak height in units of surface noise, so scores do not depend on overlap area or padding.
    surface /= surface.std()
    peaks = (surface == cv2.dilate(surface, np.ones((9, 9), np.uint8))) & (surface > 0)
    ys, xs = np.nonzero(peaks[1:-1, 1:-1])
    ys, xs = ys + 1, xs + 1
    order = np.argsort(surface[ys, xs])[::-1][:CANDIDATES]
    return np.array([
        (
            x - center + subpixel(surface[y, x - 1], surface[y, x], surface[y, x + 1]),
            y - center + subpixel(surface[y - 1, x], surface[y, x], surface[y + 1, x]),
            surface[y, x],
        )
        for y, x in zip(ys[order], xs[order])
    ]).reshape(-1, 3)


def match_pairs(spectra, edges, size, radius):
    """Candidates for every edge as an (edges, CANDIDATES, 3) array, NaN-padded."""
    found = parallel(lambda edge: shift_candidates(spectra[edge[0]], spectra[edge[1]], size, radius), edges, "Match")
    candidates = np.full((len(edges), CANDIDATES, 3), np.nan)
    for e, rows in enumerate(found):
        candidates[e, :len(rows)] = rows
    return candidates
