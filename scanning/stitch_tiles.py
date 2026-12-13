from concurrent.futures import ThreadPoolExecutor
import re

import cv2
import numpy as np
from tqdm import tqdm

TILE_NAME = re.compile(r"x(\d{3})_y(\d{3})\.jpg")
RIM_MARGIN = 0.95
TAPER_WIDTH = 0.15
SAMPLE = 101  # tiles used for medians; lens falloff and static sensor patterns show in any of them


def parallel(function, items, desc):
    with ThreadPoolExecutor() as pool:
        return list(tqdm(pool.map(function, items), total=len(items), desc=desc, unit="img"))


def sample(items):
    picks = np.unique(np.linspace(0, len(items) - 1, min(SAMPLE, len(items))).round().astype(int))
    return [items[k] for k in picks]


def find_tiles(folder):
    tiles = {}
    for path in folder.iterdir():
        match = TILE_NAME.fullmatch(path.name)
        if match:
            tiles[int(match[1]), int(match[2])] = path
    if not tiles:
        raise ValueError(f"No x###_y###.jpg tiles in {folder}")
    cols = 1 + max(col for col, _ in tiles)
    rows = 1 + max(row for _, row in tiles)
    missing = [(col, row) for row in range(rows) for col in range(cols) if (col, row) not in tiles]
    if missing:
        raise ValueError(f"Incomplete grid, missing tiles (col, row): {missing[:5]}")
    if cols < 2 or rows < 2:
        raise ValueError(f"Need at least a 2x2 grid, got {cols}x{rows}")
    return cols, rows, [tiles[col, row] for row in range(rows) for col in range(cols)]


def read_image(path, flags=cv2.IMREAD_COLOR):
    image = cv2.imread(str(path), flags)
    if image is None:
        raise ValueError(f"Could not read {path}")
    return image


def distance_from_center(size):
    yy, xx = np.mgrid[:size, :size] + 0.5 - size / 2
    return np.hypot(xx, yy).astype(np.float32)


def find_lens(paths):
    """Usable lens circle (cx, cy, radius) in full-resolution pixels, from the median of sampled frames."""
    small = np.stack(parallel(lambda p: read_image(p, cv2.IMREAD_REDUCED_GRAYSCALE_4), sample(paths), "Find lens"))
    height, width = read_image(paths[0], cv2.IMREAD_GRAYSCALE).shape
    scale = width / small.shape[2]
    median = cv2.GaussianBlur(np.median(small, axis=0).astype(np.float32), (0, 0), 4)
    lit = (median > 0.5 * median.max()).astype(np.uint8)
    contour = max(cv2.findContours(lit, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
    moments = cv2.moments(contour)
    cx = round(moments["m10"] / moments["m00"] * scale)
    cy = round(moments["m01"] / moments["m00"] * scale)
    radius = int(RIM_MARGIN * np.sqrt(moments["m00"] / np.pi) * scale)
    if not (radius <= cx <= width - radius and radius <= cy <= height - radius):
        raise ValueError(f"Lens circle ({cx}, {cy}, r={radius}) runs off the image")
    return cx, cy, radius


def load_crops(paths, lens):
    cx, cy, radius = lens
    # copy() releases the decoded full frame; a view would pin all 4608x2592 of it.
    return parallel(lambda p: read_image(p)[cy - radius:cy + radius, cx - radius:cx + radius].copy(), paths, "Load tiles")


def flat_field(crops, radius):
    """Per-channel lens falloff, 1.0 at the brightest point, from a smoothed median of sampled crops."""
    small = parallel(lambda c: cv2.resize(c, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA), sample(crops), "Flat field")
    flat = np.median(np.stack(small), axis=0).astype(np.float32)
    size = flat.shape[0]
    disk = (distance_from_center(size) < size / 2).astype(np.float32)
    sigma = size / 16
    # Normalized blur, so the dark area outside the lens does not drag the rim down.
    flat = cv2.GaussianBlur(flat * disk[..., None], (0, 0), sigma)
    flat /= np.maximum(cv2.GaussianBlur(disk, (0, 0), sigma), 1e-6)[..., None]
    flat = cv2.resize(flat, (2 * radius, 2 * radius), interpolation=cv2.INTER_LINEAR)
    inside = distance_from_center(2 * radius) < radius
    flat /= flat[inside].max(axis=0)
    return np.maximum(flat, 0.05)


def correct(crops, flat):
    return parallel(lambda c: c.astype(np.float32) / flat, crops, "Correct")


def matching_images(tiles, radius):
    sigma = radius / 16
    size = (2 * radius, 2 * radius)
    images = np.empty((len(tiles), *size), np.float32)

    def highpass(k):
        gray = cv2.cvtColor(tiles[k], cv2.COLOR_BGR2GRAY)
        # The background blur is wide, so computing it at quarter resolution loses nothing.
        small = cv2.resize(gray, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
        background = cv2.resize(cv2.GaussianBlur(small, (0, 0), sigma / 4), size, interpolation=cv2.INTER_LINEAR)
        images[k] = gray - background

    parallel(highpass, range(len(tiles)), "High-pass")
    # Hot pixels and lens dust sit still on the sensor; the median keeps only them.
    images -= np.median(images[sample(range(len(tiles)))], axis=0)
    rim = np.clip((radius - distance_from_center(2 * radius)) / (TAPER_WIDTH * radius), 0, 1)
    images *= (0.5 - 0.5 * np.cos(np.pi * rim)).astype(np.float32)
    return images
