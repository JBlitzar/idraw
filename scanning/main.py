from datetime import datetime
from pathlib import Path
import subprocess
import time
from urllib.request import urlopen


CAPTURES_DIR = Path(__file__).resolve().parent / "captures"
STOP_STREAM_URL = "http://svc/camera/stop"
CAMERA_COMMAND = [
    "rpicam-still", "-n", "--immediate",
    "--shutter", "16000", "--gain", "1", "--awbgains", "3,1.15",
    "--sharpness", "0", "--contrast", "1.15", "--denoise", "cdn_hq",
]


def move_mm(ad, x, y):
    if not (0 <= x <= 100 and 0 <= y <= 100):
        raise ValueError(f"Move outside 0–100 mm safety bounds: ({x}, {y})")
    ad.moveto(x, y)
    ad.block()


def main():
    from pyaxidraw import axidraw

    urlopen(STOP_STREAM_URL, timeout=15).close()

    output_dir = CAPTURES_DIR / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    output_dir.mkdir(parents=True)
    print(f"Saving captures to {output_dir}", flush=True)

    ad = axidraw.AxiDraw()
    ad.interactive()
    ad.options.model = 2
    ad.options.units = 2  # AxiDraw's millimeter unit selector.
    ad.options.speed_penup = 10
    ad.options.accel = 10
    ad.errors.connect = True
    ad.errors.button = True
    ad.errors.disconnect = True
    if not ad.connect():
        raise RuntimeError("Could not connect to the plotter")

    try:
        for y in range(11):
            for x in range(11):
                move_mm(ad, x, y)
                time.sleep(0.5)
                image = output_dir / f"x{x:03d}_y{y:03d}.jpg"
                subprocess.run(
                    [*CAMERA_COMMAND, "-o", str(image)],
                    check=True,
                )
                if not image.is_file() or image.stat().st_size == 0:
                    raise RuntimeError(f"Camera did not save an image: {image}")
                print(f"Captured ({x}, {y}) mm", flush=True)
        move_mm(ad, 0, 0)
    finally:
        ad.disconnect()


if __name__ == "__main__":
    main()
