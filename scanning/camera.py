from contextlib import contextmanager
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time


CAMERA_COMMAND = [
    "rpicam-still", "-n", "--timeout", "0", "--keypress", "--zsl",
    "--width", "4608", "--height", "2592",
    "--autofocus-mode", "manual", "--lens-position", "0",
    "--shutter", "16000", "--gain", "1", "--awbgains", "3,1.15",
    "--sharpness", "0", "--contrast", "1.15", "--denoise", "cdn_hq",
    "--quality", "97", "--framestart", "0",
]


class Camera:
    def __init__(self, process, directory):
        self.process = process
        self.directory = directory
        self.latest = directory / "latest.jpg"
        self.frame_number = 0
        self.pending = None  # destination path of the requested-but-uncollected frame

    def trigger(self, image):
        """Request a frame and return immediately; collect it later with await_frame.

        The ZSL buffer holds a frame taken while the head was stationary, so the
        plotter may move between trigger and await_frame without blurring it.
        """
        if self.pending is not None:
            raise RuntimeError("A frame is already pending; call await_frame first")
        if image.exists():
            raise FileExistsError(image)
        self.process.stdin.write(b"\n")
        self.process.stdin.flush()
        self.pending = image

    def await_frame(self, image):
        if image != self.pending:
            raise RuntimeError(f"Waiting on {self.pending}, not {image}")
        frame = self.directory / f"frame{self.frame_number:06d}.jpg"
        deadline = time.monotonic() + 10
        while True:
            if self.process.poll() is not None:
                raise RuntimeError(f"Camera exited with code {self.process.returncode}")
            # rpicam updates --latest only after the JPEG has been saved.
            if self.latest.is_symlink() and self.latest.resolve() == frame:
                if not frame.is_file() or frame.stat().st_size == 0:
                    raise RuntimeError(f"Camera did not save an image: {image}")
                self.latest.unlink()
                frame.replace(image)
                self.frame_number += 1
                self.pending = None
                return
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Camera did not save an image: {image}")
            time.sleep(0.02)

    def capture(self, image):
        self.trigger(image)
        self.await_frame(image)


@contextmanager
def camera_session(directory):
    with TemporaryDirectory(prefix=".camera-", dir=directory) as temporary:
        camera_dir = Path(temporary).resolve()
        process = subprocess.Popen(
            [
                *CAMERA_COMMAND,
                "--latest", str(camera_dir / "latest.jpg"),
                "-o", str(camera_dir / "frame%06d.jpg"),
            ],
            stdin=subprocess.PIPE,
        )
        try:
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
            else:
                raise RuntimeError(f"Camera exited with code {process.returncode}")
            yield Camera(process, camera_dir)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            process.stdin.close()
