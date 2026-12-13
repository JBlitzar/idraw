from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, call, patch

from scanning import camera


class CameraTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name).resolve()
        self.process = MagicMock()
        self.process.poll.return_value = None
        self.process.returncode = 1
        self.capture = camera.Camera(self.process, self.directory)
        self.process.stdin.flush.side_effect = self.save_frame

    def save_frame(self):
        frame = self.directory / f"frame{self.capture.frame_number:06d}.jpg"
        frame.write_bytes(b"jpeg")
        self.capture.latest.symlink_to(frame)

    def test_multiple_captures_wait_for_completion_and_keep_names(self):
        images = [self.directory / "x000_y000.jpg", self.directory / "x001_y000.jpg"]
        for image in images:
            self.capture.capture(image)
            self.assertEqual(image.read_bytes(), b"jpeg")
            self.assertFalse(self.capture.latest.is_symlink())
        self.assertEqual(self.capture.frame_number, 2)
        self.assertEqual(self.process.stdin.write.call_args_list, [call(b"\n")] * 2)
        self.assertEqual(self.process.stdin.flush.call_count, 2)

    def test_pipelined_trigger_and_await_track_frames(self):
        first, second = self.directory / "a.jpg", self.directory / "b.jpg"
        self.capture.trigger(first)
        self.capture.await_frame(first)
        self.capture.trigger(second)
        self.capture.await_frame(second)
        self.assertEqual((first.read_bytes(), second.read_bytes()), (b"jpeg", b"jpeg"))
        self.assertEqual(self.capture.frame_number, 2)

    def test_second_trigger_before_await_is_rejected(self):
        self.capture.trigger(self.directory / "a.jpg")
        with self.assertRaisesRegex(RuntimeError, "await_frame"):
            self.capture.trigger(self.directory / "b.jpg")
        self.assertFalse((self.directory / "b.jpg").exists())

    def test_await_without_matching_trigger_is_rejected(self):
        self.capture.trigger(self.directory / "a.jpg")
        with self.assertRaisesRegex(RuntimeError, "not"):
            self.capture.await_frame(self.directory / "b.jpg")

    def test_existing_image_is_not_overwritten(self):
        image = self.directory / "existing.jpg"
        image.write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            self.capture.capture(image)
        self.assertEqual(image.read_bytes(), b"original")
        self.process.stdin.write.assert_not_called()

    def test_partial_file_without_completion_link_times_out(self):
        frame = self.directory / "frame000000.jpg"
        frame.write_bytes(b"partial")
        self.process.stdin.flush.side_effect = None
        with patch.object(camera.time, "monotonic", side_effect=[0, 11]):
            with self.assertRaises(TimeoutError):
                self.capture.capture(self.directory / "image.jpg")
        self.assertFalse((self.directory / "image.jpg").exists())

    def test_previous_frame_link_is_not_completion(self):
        self.process.stdin.flush.side_effect = None
        previous = self.directory / "previous.jpg"
        previous.write_bytes(b"old")
        self.capture.latest.symlink_to(previous)
        with patch.object(camera.time, "monotonic", side_effect=[0, 11]):
            with self.assertRaises(TimeoutError):
                self.capture.capture(self.directory / "image.jpg")

    def test_empty_completed_frame_is_rejected(self):
        def save_empty():
            frame = self.directory / "frame000000.jpg"
            frame.touch()
            self.capture.latest.symlink_to(frame)

        self.process.stdin.flush.side_effect = save_empty
        with self.assertRaisesRegex(RuntimeError, "did not save"):
            self.capture.capture(self.directory / "image.jpg")

    def test_process_exit_aborts_capture(self):
        self.process.poll.return_value = 1
        with self.assertRaisesRegex(RuntimeError, "Camera exited with code 1"):
            self.capture.capture(self.directory / "image.jpg")

    def test_broken_input_aborts_capture(self):
        self.process.stdin.write.side_effect = BrokenPipeError()
        with self.assertRaises(BrokenPipeError):
            self.capture.capture(self.directory / "image.jpg")

    def test_session_starts_and_warms_only_once(self):
        self.process.wait.side_effect = [subprocess.TimeoutExpired("camera", 3), 0]
        with patch.object(camera.subprocess, "Popen", return_value=self.process) as start:
            with camera.camera_session(self.directory) as session:
                camera_dir = session.directory
                self.capture = session
                self.directory = camera_dir
                session.capture(camera_dir.parent / "first.jpg")
                session.capture(camera_dir.parent / "second.jpg")
            start.assert_called_once_with(
                [
                    "rpicam-still", "-n", "--timeout", "0", "--keypress", "--zsl",
                    "--width", "4608", "--height", "2592",
                    "--autofocus-mode", "manual", "--lens-position", "0",
                    "--shutter", "16000", "--gain", "1", "--awbgains", "3,1.15",
                    "--sharpness", "0", "--contrast", "1.15", "--denoise", "cdn_hq",
                    "--quality", "97", "--framestart", "0",
                    "--latest", str(camera_dir / "latest.jpg"),
                    "-o", str(camera_dir / "frame%06d.jpg"),
                ],
                stdin=subprocess.PIPE,
            )
        self.assertEqual(self.process.wait.call_args_list, [call(timeout=3), call(timeout=5)])
        self.process.terminate.assert_called_once()
        self.process.stdin.close.assert_called_once()
        self.assertFalse(camera_dir.exists())

    def test_startup_exit_cleans_up(self):
        self.process.wait.return_value = 1
        self.process.poll.return_value = 1
        with patch.object(camera.subprocess, "Popen", return_value=self.process):
            with self.assertRaisesRegex(RuntimeError, "Camera exited"):
                with camera.camera_session(self.directory):
                    self.fail("Failed camera must not start scanning")
        self.process.stdin.close.assert_called_once()
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_session_failure_kills_unresponsive_camera(self):
        self.process.wait.side_effect = [
            subprocess.TimeoutExpired("camera", 3),
            subprocess.TimeoutExpired("camera", 5),
            0,
        ]
        with patch.object(camera.subprocess, "Popen", return_value=self.process):
            with self.assertRaisesRegex(RuntimeError, "Motion failed"):
                with camera.camera_session(self.directory):
                    raise RuntimeError("Motion failed")
        self.process.terminate.assert_called_once()
        self.process.kill.assert_called_once()
        self.process.stdin.close.assert_called_once()
        self.assertEqual(list(self.directory.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
