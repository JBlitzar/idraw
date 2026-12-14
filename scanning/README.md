# PCB captures

Capture a square grid with the iDraw and a Pi camera attached to a
pocket microscope, then stitch it on the Mac.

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
`OFFSET_MM` + index × `PITCH_MM`. Each scan starts by deleting everything
else in staging, so keep a run (or copy it) before scanning again. After a
successful scan the script prints a one-line command that moves the run into
`scanning/captures/`. Positions describe capture centers, not the camera's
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
`--awbgains 3,1.15 --sharpness 0 --contrast 1.15 --denoise cdn_hq`.
Exposure is locked before the scan, at the head's current position: up to
5 single-shot probes scale `--shutter` (100–33000 µs, starting at 16000) until
the 99.5th-percentile gray inside the lens circle is within 10% of 225/255.
A clipped probe cuts the shutter 4x. Gain stays 1 unless the shutter is at
its maximum, then rises up to 4. The chosen values are printed and written
to `exposure.json` in the run folder; they stay fixed for the whole scan.
One camera process stays open for the scan, with a single 3-second warm-up.
Captures use zero-shutter-lag mode for temporal denoising, 4608 × 2592
output, and JPEG quality 97. Each capture waits for the JPEG to finish
saving before the next move; a camera exit or 10-second capture timeout
aborts the scan. The camera process is stopped when the scan ends or fails.
Camera focus is locked with `--autofocus-mode manual --lens-position 0`.
Check microscope focus on hardware; the motion-settling delay is uncalibrated.

## Stitching

Output is JPEG XL (visually lossless), encoded with `cjxl`:

```bash
brew install jpeg-xl
```

From the repository root on the Mac; with no arguments it stitches the latest
run in `scanning/captures/` at a 0.5 mm pitch. Pass the run folder and the
scan's `PITCH_MM` to override either:

```bash
uv run -m scanning.stitch
uv run -m scanning.stitch scanning/captures/20261212_182651_662905 --pitch 0.5
```

It writes `stitched.jxl` (oriented so plotter +X is right and +Y is down,
cropped to the largest fully covered rectangle) and `stitched_debug.jxl`
into the run folder, and prints the fitted scale, camera rotation, skew,
row-start offset, row and column offsets, and slop.

How it works:
- The usable lens circle is found from the median of up to 101 evenly spaced
  frames. Each tile is divided by a smoothed median frame (flat-field).
- Neighbors are matched by phase correlation. Shifts that horizontal and
  vertical pairs share about equally often come from a pattern fixed to the
  camera, not a stage step, and are discarded. The starting grid step is the
  shift most pairs along each axis agree on. Matches must land near the
  predicted shift. Vertical matches between two rows must agree on one row
  offset, or that row link is dropped.
- One weighted least-squares fit gives the global grid step (rotation, scale,
  skew), an offset for each row, an offset for each column (the X axis does
  not travel in a straight line), the offset of each row's first tile (the
  scan approaches column 0 from the opposite direction), and a small slop per
  tile. Tiles with no good matches fall back to that model, so a blank tile
  still follows its row and column.
- Tiles are blended with weights that fall off toward the lens edge.

Per-tile work runs on all cores. A 41x41 run takes about 35 s and peaks
near 24 GB of RAM.

Constraints: the grid needs at least 3 columns. Neighbors need over 30%
overlap, and a step of at least 30% of the lens radius. In
`stitched_debug.jxl`, green links are matches used in the fit, red links are
rejected matches, and gray links had no match.

## Tests without hardware

```bash
uv run --no-sync -m unittest scanning.test_main scanning.test_camera scanning.test_stitch
```
