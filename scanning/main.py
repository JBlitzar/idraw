from datetime import datetime
from pathlib import Path
import math
import shlex
import time
from urllib.request import urlopen

from tqdm import tqdm

from scanning.camera import camera_session


GRID_SIZE_MM = 5
PITCH_MM = 0.5
OFFSET_MM = (33,0)

STAGING_DIR = Path(__file__).resolve().parent / "staging"
CAPTURES_DIR = Path(__file__).resolve().parent / "captures"
STOP_STREAM_URL = "http://svc/camera/stop"
TRIGGER_DWELL_S = 0.1  # the frame is still being exposed after the keypress; leaving early smears it


def move_mm(ad, x, y):
    if not (0 <= x <= 100 and 0 <= y <= 100):
        raise ValueError(f"Move outside 0–100 mm safety bounds: ({x}, {y})")
    ad.moveto(x, y)
    ad.block()


def grid_steps():
    steps = round(GRID_SIZE_MM / PITCH_MM) if PITCH_MM > 0 else 0
    if PITCH_MM <= 0 or not math.isclose(steps * PITCH_MM, GRID_SIZE_MM):
        raise ValueError(f"GRID_SIZE_MM must be a multiple of PITCH_MM: {GRID_SIZE_MM}, {PITCH_MM}")
    return steps


def main():
    from pyaxidraw import axidraw

    steps = grid_steps()
    urlopen(STOP_STREAM_URL, timeout=15).close()

    output_dir = STAGING_DIR / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    output_dir.mkdir(parents=True)
    print(f"Saving captures to {output_dir}", flush=True)

    ad = axidraw.AxiDraw()
    ad.interactive()
    ad.options.model = 2
    ad.options.units = 2  # AxiDraw's millimeter unit selector.
    ad.options.speed_penup = 100
    ad.options.accel = 100
    ad.errors.connect = True
    ad.errors.button = True
    ad.errors.disconnect = True
    if not ad.connect():
        raise RuntimeError("Could not connect to the plotter")

    try:
        with camera_session(output_dir) as camera, tqdm(total=(steps + 1) ** 2, unit="img") as progress:
            tiles = [
                (
                    round(OFFSET_MM[0] + col * PITCH_MM, 6),
                    round(OFFSET_MM[1] + row * PITCH_MM, 6),
                    output_dir / f"x{col:03d}_y{row:03d}.jpg",
                )
                for row in range(steps + 1)
                for col in range(steps + 1)
            ]

            def settle(x, y, image):
                camera.await_frame(image)
                if not image.is_file() or image.stat().st_size == 0:
                    raise RuntimeError(f"Camera did not save an image: {image}")
                progress.write(f"Captured ({x}, {y}) mm")
                progress.update()

            def grab(x, y, image):
                camera.trigger(image)
                # The frame is still being exposed after the keypress, so the
                # head must hold still briefly; the encode finishes during the
                # next move.
                time.sleep(TRIGGER_DWELL_S)

            # Each frame encodes while the head moves to the next tile, so the
            # per-tile cost is the longer of motion and capture, not their sum.
            pending = tiles[0]
            move_mm(ad, pending[0], pending[1])
            grab(*pending)
            for tile in tiles[1:]:
                move_mm(ad, tile[0], tile[1])
                settle(*pending)
                grab(*tile)
                pending = tile
            settle(*pending)
        move_mm(ad, 0, 0)
    finally:
        ad.disconnect()

    keep = f"mkdir -p {shlex.quote(str(CAPTURES_DIR))} && mv {shlex.quote(str(output_dir))} {shlex.quote(str(CAPTURES_DIR))}/"
    print(f"Scan staged. To keep it:\n{keep}", flush=True)


if __name__ == "__main__":
    main()
