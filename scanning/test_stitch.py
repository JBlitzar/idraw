from contextlib import redirect_stdout
import io
import math
from pathlib import Path
import tempfile
import unittest

import cv2
import numpy as np

from scanning import stitch
from scanning.stitch_render import largest_rectangle
from scanning.stitch_solve import grid_edges, solve

COLS, ROWS, PITCH = 5, 4, 130
ANGLE = math.radians(92)
CAMERA = np.array([[math.cos(ANGLE), -math.sin(ANGLE)], [math.sin(ANGLE), math.cos(ANGLE)]])
LENS_CENTER, LENS_RADIUS, SIZE = np.array([250, 170]), 150, (480, 360)
BLANK_TILE = (2, 1)
BLANK_TOLERANCE = 4  # a blank tile is placed from its row and column neighbors, whose slop is up to 3 px


def plate_texture(rng):
    texture = cv2.GaussianBlur(rng.normal(size=(1400, 1400)).astype(np.float32), (0, 0), 2)
    texture = 100 + 40 * texture / texture.std()
    x, y = 300 + PITCH * np.array(BLANK_TILE)
    texture[y - 160:y + 160, x - 160:x + 160] = 100
    return texture


def plate_positions(rng, bend):
    rows = rng.uniform(-8, 8, (ROWS, 2))
    column_0 = np.array([-40, 5]) + rng.uniform(-15, 15, (ROWS, 2))
    positions = []
    for row in range(ROWS):
        for col in range(COLS):
            slop = (0, 0) if (col, row) == BLANK_TILE else rng.uniform(-3, 3, 2)
            positions.append(300 + PITCH * np.array([col, row]) + rows[row] + (col == 0) * column_0[row] + (0, bend[col]) + slop)
    return np.array(positions)


def write_run(folder, rng, pitch=PITCH, bend=np.zeros(COLS)):
    texture = plate_texture(rng)
    positions = plate_positions(rng, bend) * pitch / PITCH
    yy, xx = np.mgrid[:SIZE[1], :SIZE[0]]
    falloff = 1 - 0.3 * ((xx - LENS_CENTER[0]) ** 2 + (yy - LENS_CENTER[1]) ** 2) / LENS_RADIUS ** 2
    lens = np.where(falloff >= 0.7, falloff, 0.02)
    inverse = np.linalg.inv(CAMERA)
    for k, plate in enumerate(positions):
        # Camera pixel u sees plate point inverse @ (u - lens center) + plate position.
        matrix = np.hstack([inverse, (plate - inverse @ LENS_CENTER)[:, None]])
        view = cv2.warpAffine(texture, matrix, SIZE, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        gray = view * lens + rng.normal(0, 2, view.shape)
        image = np.clip(np.dstack([0.8 * gray, gray, 0.9 * gray]), 0, 255).astype(np.uint8)
        cv2.imwrite(str(folder / f"x{k % COLS:03d}_y{k // COLS:03d}.jpg"), image, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return positions @ CAMERA.T


class StitchTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run_dir = Path(temporary.name)

    def stitch(self):
        with redirect_stdout(io.StringIO()):
            return stitch.stitch(self.run_dir, 0.5)

    def assert_positions(self, fit, truth):
        error = np.abs((fit.positions - fit.positions.mean(axis=0)) - (truth - truth.mean(axis=0))).max(axis=1)
        blank = BLANK_TILE[1] * COLS + BLANK_TILE[0]
        self.assertLess(np.delete(error, blank).max(), 1.0)
        self.assertLess(error[blank], BLANK_TOLERANCE)

    def test_recovers_tile_positions_and_rotation(self):
        truth = write_run(self.run_dir, np.random.default_rng(1))
        fit = self.stitch()
        self.assert_positions(fit, truth)
        steps = [truth[k] - truth[k + 1] for k in range(len(truth)) if 0 < k % COLS < COLS - 1]
        encoded = math.degrees(math.atan2(*-np.mean(steps, axis=0)[::-1]))
        self.assertAlmostEqual(encoded, 92, delta=0.5)
        self.assertAlmostEqual(math.degrees(math.atan2(*fit.step_x[::-1])), encoded, delta=0.1)
        for name in ["stitched.jxl", "stitched_debug.jxl"]:
            self.assertGreater((self.run_dir / name).stat().st_size, 0)
        self.assertEqual(list(self.run_dir.glob("tmp*")), [])

    def test_column_offsets_shared_by_every_row(self):
        truth = write_run(self.run_dir, np.random.default_rng(4), bend=np.array([0, 0, 15, 0, 0]))
        self.assert_positions(self.stitch(), truth)

    def test_low_overlap_is_rejected(self):
        write_run(self.run_dir, np.random.default_rng(2), pitch=205)
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.stitch()

    def test_incomplete_grid_is_rejected(self):
        write_run(self.run_dir, np.random.default_rng(3))
        (self.run_dir / "x001_y001.jpg").unlink()
        with self.assertRaisesRegex(ValueError, "missing tiles"):
            self.stitch()

    def test_camera_fixed_peak_is_not_a_grid_step(self):
        truth = plate_positions(np.random.default_rng(4), np.zeros(COLS)) @ CAMERA.T
        edges = grid_edges(COLS, ROWS)
        shifts = truth[edges[:, 0]] - truth[edges[:, 1]]
        # A pattern fixed to the camera peaks at the same shifts in every pair; only half the pairs have texture.
        candidates = np.full((len(edges), 8, 3), np.nan)
        candidates[:, 0], candidates[:, 1] = (0, 60, 12), (0, -60, 12)
        candidates[::2, 2] = np.column_stack([shifts[::2], np.full(len(shifts[::2]), 20)])
        fit = solve(COLS, ROWS, edges, candidates, LENS_RADIUS)
        np.testing.assert_allclose(fit.positions[edges[::2, 0]] - fit.positions[edges[::2, 1]], shifts[::2], atol=1)

    def test_largest_rectangle(self):
        mask = np.zeros((40, 60), bool)
        mask[8:32, 4:52] = True
        mask[0:40, 20:24] = True
        self.assertEqual(largest_rectangle(mask), (4, 8, 52, 32))


if __name__ == "__main__":
    unittest.main()
