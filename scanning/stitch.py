import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from scanning.stitch_match import match_pairs, tile_spectra
from scanning.stitch_render import camera_to_mosaic, composite, debug_image, largest_rectangle
from scanning.stitch_solve import grid_edges, solve
from scanning.stitch_tiles import correct, find_lens, find_tiles, flat_field, load_crops, matching_images

JXL_DISTANCE = 1.0  # libjxl's "visually lossless" default
CAPTURES_DIR = Path(__file__).resolve().parent / "captures"


def latest_run():
    runs = sorted(path for path in CAPTURES_DIR.iterdir() if path.is_dir())
    if not runs:
        raise ValueError(f"No runs in {CAPTURES_DIR}")
    return runs[-1]


def find_encoder():
    encoder = shutil.which("cjxl")
    if encoder is None:
        raise RuntimeError("cjxl not found; install it with: brew install jpeg-xl")
    return encoder


def write_jxl(encoder, path, image):
    """OpenCV's pip build has no JPEG XL writer, so encode through a temporary PPM."""
    with TemporaryDirectory(dir=path.parent) as temporary:
        source = Path(temporary) / "image.ppm"
        if not cv2.imwrite(str(source), image):
            raise RuntimeError(f"Could not write {source}")
        subprocess.run([encoder, str(source), str(path), "-d", str(JXL_DISTANCE), "--quiet"], check=True)


def stitch(run, pitch_mm):
    cols, rows, paths = find_tiles(run)
    encoder = find_encoder()
    print(f"{cols}x{rows} tiles in {run}", flush=True)
    lens = find_lens(paths)
    radius = lens[2]
    print(f"Lens circle: center ({lens[0]}, {lens[1]}) px, usable radius {radius} px", flush=True)
    crops = load_crops(paths, lens)
    flat = flat_field(crops, radius)
    tiles = correct(crops, flat)
    del crops
    size, spectra = tile_spectra(matching_images(tiles, radius))
    edges = grid_edges(cols, rows)
    candidates = match_pairs(spectra, edges, size, radius)
    del spectra
    print("Solving tile positions...", flush=True)
    fit = solve(cols, rows, edges, candidates, radius)
    transform = camera_to_mosaic(fit)
    mosaic, coverage, origin = composite(tiles, fit.positions, transform, radius)
    crop = largest_rectangle(coverage)
    if crop[2] <= crop[0] or crop[3] <= crop[1]:
        raise ValueError("Tiles do not cover any rectangle")
    centers = [transform @ (p + radius) - origin for p in fit.positions]
    debug = debug_image(mosaic, edges, fit, centers, radius, crop)
    x0, y0, x1, y1 = crop
    print("Writing images...", flush=True)
    for name, image in [("stitched.jxl", mosaic[y0:y1, x0:x1]), ("stitched_debug.jxl", debug)]:
        write_jxl(encoder, run / name, image)
    report(fit, transform, pitch_mm, edges, (x1 - x0, y1 - y0))
    return fit


def report(fit, transform, pitch_mm, edges, size):
    camera_to_um = np.linalg.inv(np.column_stack([fit.step_x, fit.step_y])) * pitch_mm * 1000
    skew = np.degrees(np.arccos(np.dot(fit.step_x, fit.step_y) / np.linalg.norm(fit.step_x) / np.linalg.norm(fit.step_y))) - 90
    column_0 = fit.column_0 @ camera_to_um.T
    row_shift = np.linalg.norm(fit.row_offsets @ camera_to_um.T, axis=1)
    column_shift = np.linalg.norm(fit.column_offsets @ camera_to_um.T, axis=1)
    slop = np.linalg.norm(fit.slop @ camera_to_um.T, axis=1)
    measured = np.isfinite(fit.shifts[:, 0]).sum()
    print(f"Scale: X {pitch_mm * 1000 / np.linalg.norm(fit.step_x):.3f} um/px, Y {pitch_mm * 1000 / np.linalg.norm(fit.step_y):.3f} um/px")
    print(f"Camera rotation: {np.degrees(np.arctan2(fit.step_x[1], fit.step_x[0])):.2f} deg, skew {skew:.2f} deg")
    print(f"Row-start (column 0) offset: mean X {column_0[:, 0].mean():.0f} um, Y {column_0[:, 1].mean():.0f} um; per row X {np.round(column_0[:, 0]).astype(int).tolist()}")
    print(f"Row offsets: RMS {np.sqrt(np.mean(row_shift ** 2)):.0f} um, max {row_shift.max():.0f} um")
    print(f"Column offsets: RMS {np.sqrt(np.mean(column_shift ** 2)):.0f} um, max {column_shift.max():.0f} um")
    print(f"Tile slop: RMS {np.sqrt(np.mean(slop ** 2)):.0f} um, max {slop.max():.0f} um")
    print(f"Matches: {fit.accepted.sum()} kept, {measured - fit.accepted.sum()} rejected, {len(edges) - measured} blank")
    print(f"Output: {size[0]}x{size[1]} px at {pitch_mm * 1000 / np.linalg.norm(transform @ fit.step_x):.3f} um/px", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Stitch a scan run into stitched.jxl and stitched_debug.jxl.")
    parser.add_argument("run", type=Path, nargs="?", default=None,
                        help="Capture folder with x###_y###.jpg tiles (default: latest in scanning/captures)")
    parser.add_argument("--pitch", type=float, default=0.5,
                        help="Grid pitch in mm, the scan's PITCH_MM (default: 0.5)")
    args = parser.parse_args()
    stitch(args.run or latest_run(), args.pitch)


if __name__ == "__main__":
    main()
