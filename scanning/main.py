from datetime import datetime
from pathlib import Path
import math
import shlex
import shutil
import time
from urllib.request import urlopen

from tqdm import tqdm

from scanning.camera import camera_session
from scanning.exposure import lock_exposure


GRID_SIZE_MM = 20
PITCH_MM = 0.5
OFFSET_MM = (0,0)

STAGING_DIR = Path(__file__).resolve().parent / "staging"
CAPTURES_DIR = Path(__file__).resolve().parent / "captures"
STOP_STREAM_URL = "http://svc/camera/stop"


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
    # Staging holds only the newest run; keeping one is a manual move into captures.
    for path in STAGING_DIR.iterdir():
        if path != output_dir:
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    print(f"Saving captures to {output_dir}", flush=True)

    ad = axidraw.AxiDraw()
    ad.interactive()
    ad.options.model = 2
    ad.options.units = 2  # AxiDraw's millimeter unit selector.
    ad.options.speed_penup = 20
    ad.options.accel = 20
    ad.errors.connect = True
    ad.errors.button = True
    ad.errors.disconnect = True
    if not ad.connect():
        raise RuntimeError("Could not connect to the plotter")

    try:
        shutter_us, gain = lock_exposure(output_dir)
        with camera_session(output_dir, shutter_us, gain) as camera, tqdm(total=(steps + 1) ** 2, unit="img") as progress:
            for row in range(steps + 1):
                for col in range(steps + 1):
                    x = round(OFFSET_MM[0] + col * PITCH_MM, 6)
                    y = round(OFFSET_MM[1] + row * PITCH_MM, 6)
                    move_mm(ad, x, y)
                    time.sleep(0.0)
                    image = output_dir / f"x{col:03d}_y{row:03d}.jpg"
                    camera.capture(image)
                    if not image.is_file() or image.stat().st_size == 0:
                        raise RuntimeError(f"Camera did not save an image: {image}")
                    progress.write(f"Captured ({x}, {y}) mm")
                    progress.update()
        move_mm(ad, 0, 0)
    finally:
        ad.disconnect()

    keep = f"mkdir -p {shlex.quote(str(CAPTURES_DIR))} && mv {shlex.quote(str(output_dir))} {shlex.quote(str(CAPTURES_DIR))}/"
    print(f"Scan staged. To keep it:\n{keep}", flush=True)


if __name__ == "__main__":
    main()
