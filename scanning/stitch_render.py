from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from tqdm import tqdm

from scanning.stitch_tiles import distance_from_center

DEBUG_MAX_SIZE = 2000
BLEND_BATCH = 64
RECTANGLE_CELLS = 512  # autocrop search grid per side; coarser cells only trim a few pixels


def camera_to_mosaic(fit):
    """Linear map from camera pixels to an image where plotter +X is right, +Y is down, at camera resolution."""
    grid_to_camera = np.column_stack([fit.step_x, fit.step_y])
    scale = (np.linalg.norm(fit.step_x) + np.linalg.norm(fit.step_y)) / 2
    return scale * np.linalg.inv(grid_to_camera)


def composite(tiles, positions, transform, radius):
    size = 2 * radius
    distance = distance_from_center(size)
    weight = np.clip(1 - distance / radius, 0, 1)
    disk = (distance < radius).astype(np.uint8)
    corners = np.array([[0, 0], [size, 0], [0, size], [size, size]], float)
    tile_corners = np.array([(corners + p) @ transform.T for p in positions])
    origin = np.floor(tile_corners.reshape(-1, 2).min(axis=0))
    width, height = (np.ceil(tile_corners.reshape(-1, 2).max(axis=0)) - origin).astype(int)
    total = np.zeros((height, width, 3), np.float32)
    weights = np.zeros((height, width), np.float32)
    coverage = np.zeros((height, width), bool)
    weighted_rgb = weight[..., None]

    def warp(k):
        x0, y0 = (np.floor(tile_corners[k].min(axis=0)) - origin).astype(int)
        x1, y1 = (np.ceil(tile_corners[k].max(axis=0)) - origin).astype(int)
        matrix = np.hstack([transform, (transform @ positions[k] - origin - (x0, y0))[:, None]])
        roi = (x1 - x0, y1 - y0)
        return (
            (slice(y0, y1), slice(x0, x1)),
            cv2.warpAffine(tiles[k] * weighted_rgb, matrix, roi, flags=cv2.INTER_LINEAR),
            cv2.warpAffine(weight, matrix, roi, flags=cv2.INTER_LINEAR),
            cv2.warpAffine(disk, matrix, roi, flags=cv2.INTER_NEAREST) > 0,
        )

    # Warps run in parallel; accumulation stays serial because neighboring tiles overlap.
    with ThreadPoolExecutor() as pool, tqdm(total=len(tiles), desc="Blend", unit="img") as progress:
        for start in range(0, len(tiles), BLEND_BATCH):
            for region, color, tile_weight, tile_disk in pool.map(warp, range(start, min(start + BLEND_BATCH, len(tiles)))):
                total[region] += color
                weights[region] += tile_weight
                coverage[region] |= tile_disk
                progress.update()
    mosaic = total / np.maximum(weights, 1e-6)[..., None]
    return np.clip(mosaic, 0, 255).astype(np.uint8), coverage, origin


def largest_rectangle(mask, cell=4):
    """Largest axis-aligned rectangle (x0, y0, x1, y1) inside a boolean mask, on a cell grid."""
    cell = max(cell, -(-max(mask.shape) // RECTANGLE_CELLS))
    h, w = mask.shape[0] // cell, mask.shape[1] // cell
    cells = mask[:h * cell, :w * cell].reshape(h, cell, w, cell).all(axis=(1, 3))
    heights = np.zeros(w, int)
    best = (0, 0, 0, 0, 0)
    for y in range(h):
        heights = np.where(cells[y], heights + 1, 0)
        stack = []
        for x, height in enumerate(heights.tolist() + [0]):
            start = x
            while stack and stack[-1][1] >= height:
                start, top = stack.pop()
                if top * (x - start) > best[0]:
                    best = (top * (x - start), start, y + 1 - top, x, y + 1)
            stack.append((start, height))
    _, x0, y0, x1, y1 = best
    return x0 * cell, y0 * cell, x1 * cell, y1 * cell


def debug_image(mosaic, edges, fit, centers, radius, crop):
    scale = min(1.0, DEBUG_MAX_SIZE / max(mosaic.shape[:2]))
    small = cv2.resize(mosaic, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA).astype(np.float32)
    image = np.clip(small * (255 / max(np.percentile(small, 99.5), 1)), 0, 255).astype(np.uint8)
    point = lambda p: tuple(int(round(v * scale)) for v in p)
    for center in centers:
        cv2.circle(image, point(center), round(radius * scale), (160, 120, 0), 1)
    for e, (i, j) in enumerate(edges):
        color = (0, 200, 0) if fit.accepted[e] else (0, 0, 255) if np.isfinite(fit.shifts[e, 0]) else (90, 90, 90)
        cv2.line(image, point(centers[i]), point(centers[j]), color, 2)
    cv2.rectangle(image, point(crop[:2]), point(crop[2:]), (255, 0, 255), 2)
    return image
