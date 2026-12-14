from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from scanning import exposure


def scene(brightness):
    """Fake capture: lens level grows linearly with exposure and clips at 255."""
    def capture(shutter_us, gain):
        capture.calls.append((shutter_us, gain))
        return min(255.0, brightness * shutter_us * gain)
    capture.calls = []
    return capture


class MeterTests(unittest.TestCase):
    def test_already_good_takes_one_probe(self):
        capture = scene(220 / 16000)
        self.assertEqual(exposure.meter(capture), (16000, 1, 220, True))
        self.assertEqual(len(capture.calls), 1)

    def test_clipped_cuts_by_fixed_factor_then_scales(self):
        capture = scene(0.05)
        shutter_us, gain, level, converged = exposure.meter(capture)
        self.assertEqual(capture.calls[:2], [(16000, 1), (4000, 1.0)])
        self.assertTrue(converged)
        self.assertEqual(gain, 1.0)
        self.assertAlmostEqual(level, 225, delta=22.5)
        self.assertAlmostEqual(shutter_us, 4500, delta=1)

    def test_dark_scales_up_then_raises_gain_at_max_shutter(self):
        capture = scene(225 / 66000)
        shutter_us, gain, level, converged = exposure.meter(capture)
        self.assertTrue(converged)
        self.assertEqual(shutter_us, exposure.MAX_SHUTTER_US)
        self.assertAlmostEqual(gain, 2, delta=0.01)

    def test_clamps_and_reports_not_converged(self):
        self.assertEqual(exposure.meter(scene(1e-6)), (33000, 4, 0.132, False))
        self.assertEqual(exposure.next_exposure(16000, 1, 255), (4000, 1.0))
        self.assertEqual(exposure.next_exposure(200, 1, 250), (180, 1.0))
        self.assertEqual(exposure.next_exposure(120, 1, 254), (106, 1.0))
        self.assertEqual(exposure.next_exposure(100, 1, 255), (100, 1.0))
        self.assertEqual(exposure.next_exposure(1000, 1, 0), (33000, 4))


class LensLevelTests(unittest.TestCase):
    def test_measures_inside_lens_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            image = Path(temporary) / "probe.jpg"
            frame = np.zeros((800, 1200, 3), np.uint8)
            cv2.circle(frame, (600, 400), 300, (120, 120, 120), -1)
            frame[:20, :20] = 255
            cv2.imwrite(str(image), frame)
            self.assertAlmostEqual(exposure.lens_level(image), 120, delta=3)
            cv2.imwrite(str(image), np.zeros((80, 120), np.uint8))
            self.assertEqual(exposure.lens_level(image), 0)

    def test_lock_writes_settings(self):
        with tempfile.TemporaryDirectory() as temporary, patch("builtins.print"):
            with patch.object(exposure, "probe", side_effect=[255, 225]) as probe:
                self.assertEqual(exposure.lock_exposure(Path(temporary)), (4000, 1.0))
            self.assertEqual([c.args[1:] for c in probe.call_args_list], [(16000, 1), (4000, 1.0)])
            settings = json.loads((Path(temporary) / "exposure.json").read_text())
            self.assertEqual(settings, {"shutter_us": 4000, "gain": 1.0, "level": 225, "converged": True})
            self.assertEqual([p.name for p in Path(temporary).iterdir()], ["exposure.json"])


if __name__ == "__main__":
    unittest.main()
