from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, call, patch

from scanning import main as scanner


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / "staging"
        self.kept = Path(self.temp.name) / "captures"
        self.output.mkdir()
        self.ad = MagicMock()
        self.ad.connect.return_value = True
        self.events = MagicMock()
        self.events.attach_mock(self.ad.moveto, "move")
        self.events.attach_mock(self.ad.block, "block")
        self.camera = MagicMock()
        self.camera.await_frame.side_effect = self.save_image
        self.session = MagicMock()
        self.session.return_value.__enter__.return_value = self.camera
        self.print = MagicMock()
        self.progress = MagicMock()
        self.events.attach_mock(self.camera.trigger, "trigger")
        self.events.attach_mock(self.camera.await_frame, "collect")
        module = SimpleNamespace(axidraw=SimpleNamespace(AxiDraw=lambda: self.ad))
        patches = [
            patch.dict("sys.modules", {"pyaxidraw": module}),
            patch.object(scanner, "STAGING_DIR", self.output),
            patch.object(scanner, "CAPTURES_DIR", self.kept),
            patch.object(scanner, "GRID_SIZE_MM", 10),
            patch.object(scanner, "PITCH_MM", 1),
            patch.object(scanner, "OFFSET_MM", (0, 0)),
            patch.object(scanner, "TRIGGER_DWELL_S", 0),
            patch.object(scanner, "camera_session", self.session),
            patch.object(scanner, "urlopen", self.ad.stop_stream),
            patch("builtins.print", self.print),
            patch.object(scanner, "tqdm", self.progress),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def save_image(self, image):
        image.write_bytes(b"test image")

    def test_full_grid_and_return(self):
        scanner.main()
        self.assertEqual(self.ad.options.units, 2)
        self.assertEqual(self.ad.options.model, 2)
        self.assertIs(self.ad.errors.connect, True)
        self.assertIs(self.ad.errors.button, True)
        self.assertIs(self.ad.errors.disconnect, True)
        images = list(self.output.glob("*/*.jpg"))
        self.assertEqual(len(images), 121)
        folder = images[0].parent
        order = [(x, y) for y in range(11) for x in range(11)]
        image_at = {(x, y): folder / f"x{x:03d}_y{y:03d}.jpg" for x, y in order}
        for image in image_at.values():
            self.assertTrue(image.is_file())
        # The loop overlaps capture with motion: trigger at tile N, move to
        # tile N+1, then collect tile N's frame.
        expected = [call.move(0, 0), call.block(), call.trigger(image_at[(0, 0)])]
        for previous, tile in zip(order, order[1:]):
            expected += [
                call.move(*tile), call.block(),
                call.collect(image_at[previous]), call.trigger(image_at[tile]),
            ]
        expected += [call.collect(image_at[order[-1]]), call.move(0, 0), call.block()]
        self.assertEqual(self.events.mock_calls, expected)
        self.assertEqual(self.ad.mock_calls[0], call.stop_stream("http://svc/camera/stop", timeout=15))
        self.ad.disconnect.assert_called_once_with()
        self.session.assert_called_once_with(folder)
        self.session.return_value.__exit__.assert_called_once()
        self.progress.assert_called_once_with(total=121, unit="img")
        self.assertEqual(self.progress.return_value.__enter__.return_value.update.call_count, 121)

    def test_grid_size_and_pitch(self):
        with patch.object(scanner, "GRID_SIZE_MM", 1), patch.object(scanner, "PITCH_MM", 0.5):
            scanner.main()
        moves = [c.args for c in self.ad.moveto.call_args_list]
        self.assertEqual(moves, [
            (0, 0), (0.5, 0), (1, 0), (0, 0.5), (0.5, 0.5), (1, 0.5),
            (0, 1), (0.5, 1), (1, 1), (0, 0),
        ])
        names = sorted(p.name for p in self.output.glob("*/*.jpg"))
        self.assertEqual(names, [f"x{c:03d}_y{r:03d}.jpg" for c in range(3) for r in range(3)])

    def test_offset_moves_are_guarded_and_return_to_origin(self):
        with patch.object(scanner, "GRID_SIZE_MM", 1), patch.object(scanner, "OFFSET_MM", (1, 4)):
            scanner.main()
        moves = [c.args for c in self.ad.moveto.call_args_list]
        self.assertEqual(moves, [(1, 4), (2, 4), (1, 5), (2, 5), (0, 0)])
        self.ad.reset_mock()
        with patch.object(scanner, "OFFSET_MM", (95, 0)), self.assertRaises(ValueError):
            scanner.main()
        self.assertEqual(self.ad.moveto.call_args_list[-1], call(100, 0))

    def test_keep_command_moves_staged_run_into_captures(self):
        self.kept.mkdir()
        (self.kept / "older").mkdir()
        scanner.main()
        staged = next(self.output.iterdir())
        keep = self.print.call_args_list[-1].args[0].splitlines()[-1]
        subprocess.run(keep, shell=True, check=True)
        self.assertFalse(staged.exists())
        self.assertEqual(len(list((self.kept / staged.name).glob("*.jpg"))), 121)
        self.assertTrue((self.kept / "older").is_dir())

    def test_failed_scan_prints_no_keep_command(self):
        self.ad.block.side_effect = RuntimeError("Motion failed")
        with self.assertRaises(RuntimeError):
            scanner.main()
        self.assertNotIn("To keep it", str(self.print.call_args_list))

    def test_grid_not_multiple_of_pitch_stops_first(self):
        for pitch in [0.3, 0, -1]:
            with self.subTest(pitch=pitch), patch.object(scanner, "PITCH_MM", pitch):
                with self.assertRaisesRegex(ValueError, "multiple of PITCH_MM"):
                    scanner.main()
        self.ad.stop_stream.assert_not_called()
        self.ad.connect.assert_not_called()

    def test_safety_bounds(self):
        for x, y in [(0, 0), (100, 100), (0, 100), (100, 0)]:
            with self.subTest(x=x, y=y):
                scanner.move_mm(self.ad, x, y)
                self.ad.moveto.assert_called_with(x, y)
        self.ad.reset_mock()
        for x, y in [
            (-0.001, 0), (0, -0.001), (100.001, 0), (0, 100.001),
            (float("nan"), 0), (0, float("nan")),
            (float("inf"), 0), (0, float("inf")),
        ]:
            with self.subTest(x=x, y=y), self.assertRaises(ValueError):
                scanner.move_mm(self.ad, x, y)
        self.ad.moveto.assert_not_called()
        self.ad.block.assert_not_called()

    def test_capture_failure_preserves_images_without_return(self):
        def await_frame(image):
            if self.camera.await_frame.call_count == 3:
                raise subprocess.CalledProcessError(1, "rpicam-still")
            self.save_image(image)

        self.camera.await_frame.side_effect = await_frame
        with self.assertRaises(subprocess.CalledProcessError):
            scanner.main()
        self.assertEqual(len(list(self.output.glob("*/*.jpg"))), 2)
        self.assertEqual(self.ad.moveto.call_args_list, [call(0, 0), call(1, 0), call(2, 0), call(3, 0)])
        self.ad.disconnect.assert_called_once_with()
        self.session.return_value.__exit__.assert_called_once()

    def test_motion_failure_stops_before_capture(self):
        self.ad.block.side_effect = RuntimeError("Motion failed")
        with self.assertRaisesRegex(RuntimeError, "Motion failed"):
            scanner.main()
        self.ad.moveto.assert_called_once_with(0, 0)
        self.camera.trigger.assert_not_called()
        self.ad.disconnect.assert_called_once_with()

    def test_missing_or_empty_image_stops(self):
        for empty in [False, True]:
            with self.subTest(empty=empty):
                self.ad.reset_mock()
                self.camera.reset_mock()
                self.camera.await_frame.side_effect = (
                    lambda image: image.touch()
                ) if empty else None
                with self.assertRaisesRegex(RuntimeError, "did not save an image"):
                    scanner.main()
                self.assertEqual(self.ad.moveto.call_args_list, [call(0, 0), call(1, 0)])
                self.assertEqual(self.camera.trigger.call_count, 1)
                self.assertEqual(self.camera.await_frame.call_count, 1)
                self.ad.disconnect.assert_called_once_with()

    def test_camera_start_failure_never_moves(self):
        self.session.return_value.__enter__.side_effect = RuntimeError("Camera failed")
        with self.assertRaisesRegex(RuntimeError, "Camera failed"):
            scanner.main()
        self.ad.moveto.assert_not_called()
        self.ad.disconnect.assert_called_once_with()

    def test_connection_failure_never_moves(self):
        self.ad.connect.return_value = False
        with self.assertRaisesRegex(RuntimeError, "Could not connect"):
            scanner.main()
        self.ad.moveto.assert_not_called()
        self.camera.assert_not_called()

    def test_stream_stop_failure_stops_before_hardware(self):
        self.ad.stop_stream.side_effect = OSError("gateway down")
        with self.assertRaises(OSError):
            scanner.main()
        self.ad.connect.assert_not_called()
        self.camera.assert_not_called()
        self.assertEqual(list(self.output.iterdir()), [])

    def test_existing_run_is_not_overwritten(self):
        with patch.object(scanner, "datetime") as clock:
            clock.now.return_value.strftime.return_value = "existing"
            folder = self.output / "existing"
            folder.mkdir()
            image = folder / "x000_y000.jpg"
            image.write_bytes(b"keep")
            with self.assertRaises(FileExistsError):
                scanner.main()
            self.assertEqual(image.read_bytes(), b"keep")
            self.ad.connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
