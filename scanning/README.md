# PCB captures

Capture a square grid (default 10 × 10 mm at 1 mm pitch) with the iDraw and a Pi camera attached to a
pocket microscope. Stitching is not implemented.

## Getting started

On the Pi, use an environment with `pyaxidraw` installed and `rpicam-still`
on PATH. Both the plotter and camera must be connected locally.
Manually place the head at its normal top-left origin and align the camera
with the scan's starting point. Positive X moves right; positive Y moves down.
There is no automatic homing.
The script first stops the labnet live stream (`http://svc/camera/stop`),
which would otherwise hold the camera. It aborts if that request fails.

From the repository root:

```bash
uv run -m scanning.main
```

Set `GRID_SIZE_MM` and `PITCH_MM` at the top of `main.py`; the grid size must be
a multiple of the pitch. The default captures 121 JPEGs from 0 through 10 mm
on each axis, scanning each row left-to-right. Moves run at 10% speed and
10% acceleration (AxiDraw defaults: 75%). It waits for motion completion,
then settles for 0.5 seconds before each capture.
Images are saved in a new `scanning/captures/<timestamp>/` folder, named
`x000_y000.jpg` through `x010_y010.jpg` by grid index; position in mm is
index × `PITCH_MM`. Positions describe capture centers, not the camera's
field of view.

Copy captures from the Pi to this repo on the Mac (from the repository root):

```bash
rsync -av jb-pi@raspberrypi.local:Documents/idraw/scanning/captures/ scanning/captures/
```

Every move, including the successful return to origin, must stay within
0–100 mm on both axes. This is a software coordinate guard, not a physical
limit switch; correct initial positioning is required.
On an error, the script stops without returning and preserves saved images.
Reposition at the origin before another run after an interrupted scan.

Camera settings:
`--shutter 16000 --gain 1 --awbgains 3,1.15 --sharpness 0 --contrast 1.15 --denoise cdn_hq`.
One camera process stays open for the scan, with a single 3-second warm-up.
Captures use zero-shutter-lag mode for temporal denoising, 4608 × 2592
output, and JPEG quality 97. Each capture waits for the JPEG to finish
saving before the next move; a camera exit or 10-second capture timeout
aborts the scan. The camera process is stopped when the scan ends or fails.
Camera focus is locked with `--autofocus-mode manual --lens-position 0`.
Check microscope focus on hardware; the motion-settling delay is uncalibrated.

## Tests without hardware

```bash
uv run --no-sync -m unittest scanning.test_main scanning.test_camera
```
