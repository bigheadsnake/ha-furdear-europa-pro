"""Exercise the packet decoder without HA, credentials or a feeder."""

import base64
import importlib.util
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "custom_components/furdear_europa/meal_plan.py"
spec = importlib.util.spec_from_file_location("meal_plan", SOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
decode = module.decode_meal_plan


def packet(*records):
    return base64.b64encode(b"".join(map(bytes, records))).decode("ascii")


SAMPLE = [127, 8, 5, 3, 45, 1, 10, 1, 17]


class PlanTests(unittest.TestCase):
    def test_multiple_records_with_different_flags(self):
        other = [1, 23, 59, 5, 15, 0, 25, 0, 1]
        first, second = decode(packet(SAMPLE, other))
        self.assertEqual(first, {
            "time": "08:05", "tray": 3, "window_minutes": 45,
            "repeat": "每天", "repeat_mask": 127, "enabled": True,
            "heating_enabled": True, "heating_minutes": 15,
        })
        self.assertEqual(second["heating_minutes"], 30)
        self.assertIs(second["heating_enabled"], False)
        self.assertIs(second["enabled"], False)
        self.assertEqual(second["repeat_mask"], 1)
        self.assertIsNone(second["repeat"])

    def test_bad_payloads(self):
        for value in (None, 42, "", "!", "中文", packet(SAMPLE[:-1])):
            with self.subTest(value=value):
                self.assertIsNone(decode(value))

    def test_invalid_record_invalidates_whole_packet(self):
        for index, value in [(0, 128), (1, 24), (2, 60), (3, 0), (3, 6),
                             (4, 14), (4, 241), (5, 2), (7, 2)]:
            with self.subTest(index=index, value=value):
                bad = SAMPLE.copy()
                bad[index] = value
                self.assertIsNone(decode(packet(SAMPLE, bad)))

    def test_unknown_duration_is_not_guessed(self):
        sample = SAMPLE.copy()
        sample[6] = 99
        self.assertIsNone(decode(packet(sample))[0]["heating_minutes"])


if __name__ == "__main__":
    unittest.main()
