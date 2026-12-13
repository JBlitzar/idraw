# PCB captures

Capture a square grid with the iDraw and a Pi camera attached to a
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
a multiple of the pitch. The scan includes both grid edges and runs each row
left-to-right, rows top-to-bottom. Moves run at 10% speed and
10% acceleration (AxiDraw defaults: 75%). It waits for motion completion,
then settles for 0.5 seconds before each capture.
`OFFSET_MM` shifts the grid's top-left corner; the head returns to (0, 0)
after a successful scan.
Images are staged in a new `scanning/staging/<timestamp>/` folder, named
`x<col>_y<row>.jpg` (e.g. `x000_y000.jpg`) by grid index; position in mm is
`OFFSET_MM` + index × `PITCH_MM`. After a successful scan the script prints a
one-line command that moves the run into `scanning/captures/`. Runs you don't
keep stay in staging until you delete them. Positions describe capture centers, not the camera's
field of view.

Copy kept captures from the Pi to this repo on the Mac (from the repository
root). Staged runs are not copied:

```bash
rsync -av jb-pi@raspberrypi.local:Documents/idraw/scanning/captures/ scanning/captures/
```

Every commanded position, offset included, must stay within 0–100 mm on
both axes. This is a software coordinate guard, not a physical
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
