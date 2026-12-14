import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from scanning.camera import IMAGE_FLAGS


TARGET_LEVEL = 225
TOLERANCE = 0.1
START_SHUTTER_US = 16000
MIN_SHUTTER_US = 100
MAX_SHUTTER_US = 33000
MAX_GAIN = 4
CLIPPED_CUT = 4
MAX_PROBES = 5  # a clipped start needs up to 3 fixed cuts before scaling


def lens_level(image):
    """99.5th-percentile gray inside the lens circle of one frame."""
    gray = cv2.imread(str(image), cv2.IMREAD_REDUCED_GRAYSCALE_4)
    if gray is None:
        raise RuntimeError(f"Could not read probe image: {image}")
    blurred = cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 4)
    lit = (blurred > 0.5 * blurred.max()).astype(np.uint8)
    contours = cv2.findContours(lit, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    if not contours:
        return 0.0
    moments = cv2.moments(max(contours, key=cv2.contourArea))
    if moments["m00"] == 0:
        return 0.0
    center = (round(moments["m10"] / moments["m00"]), round(moments["m01"] / moments["m00"]))
    mask = np.zeros_like(gray)
    cv2.circle(mask, center, round(np.sqrt(moments["m00"] / np.pi)), 1, -1)
    return float(np.percentile(gray[mask > 0], 99.5))


def next_exposure(shutter_us, gain, level):
    # A clipped level only bounds the true brightness from below.
    factor = 1 / CLIPPED_CUT if level >= 255 else TARGET_LEVEL / max(level, 1)
    exposure = shutter_us * gain * factor
    shutter_us = round(min(max(exposure, MIN_SHUTTER_US), MAX_SHUTTER_US))
    return shutter_us, round(min(max(exposure / shutter_us, 1), MAX_GAIN), 2)


def meter(capture, shutter_us=START_SHUTTER_US, gain=1):
    """Probe until the lens level is near TARGET_LEVEL; returns (shutter_us, gain, level, converged)."""
    for _ in range(MAX_PROBES):
        level = capture(shutter_us, gain)
        if abs(level - TARGET_LEVEL) <= TOLERANCE * TARGET_LEVEL:
            return shutter_us, gain, level, True
        shutter_us, gain = next_exposure(shutter_us, gain, level)
    return shutter_us, gain, level, False


def probe(directory, shutter_us, gain):
    image = directory / "probe.jpg"
    image.unlink(missing_ok=True)
    subprocess.run(
        [
            "rpicam-still", "-n", "--immediate", *IMAGE_FLAGS,
            "--shutter", str(shutter_us), "--gain", str(gain), "-o", str(image),
        ],
        check=True, timeout=30,
    )
    return lens_level(image)


def lock_exposure(output_dir):
    with TemporaryDirectory(prefix=".probe-", dir=output_dir) as temporary:
        shutter_us, gain, level, converged = meter(lambda s, g: probe(Path(temporary), s, g))
    settings = {"shutter_us": shutter_us, "gain": gain, "level": level, "converged": converged}
    (output_dir / "exposure.json").write_text(json.dumps(settings, indent=2) + "\n")
    note = "" if converged else f" (not converged after {MAX_PROBES} probes)"
    print(f"Exposure locked: shutter {shutter_us} us, gain {gain}, lens level {level:.0f}{note}", flush=True)
    return shutter_us, gain
