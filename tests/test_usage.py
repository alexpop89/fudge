import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from claude_projects.usage import UsageReader

DAY = 86400
RESET = datetime(2026, 11, 28, 23, 59, 59, tzinfo=timezone.utc).timestamp()
WEEK_START = RESET - 7 * DAY


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def week(percent):
    return {"utilization": percent, "resets_at": iso(RESET)}


class UsageReaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "usage-cache.json"
        self.read = UsageReader(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, as_of=WEEK_START + 3.5 * DAY, **data):
        self.path.write_text(json.dumps({"timestamp": as_of * 1000, "data": data}))

    def test_week_usage_with_its_reset_and_the_time_of_the_reading(self):
        self.write(seven_day=week(21), five_hour=None)
        usage = self.read()
        self.assertEqual(usage["as_of"], WEEK_START + 3.5 * DAY)
        self.assertEqual(usage["limits"], [{"label": "Week", "percent": 21, "resets_at": RESET, "runs_out_at": None}])

    def test_warns_when_use_is_ahead_of_pace(self):
        self.write(seven_day=week(70))  # 70% used half way through: at this pace it runs out at 5/7 of the week
        self.assertAlmostEqual(self.read()["limits"][0]["runs_out_at"], WEEK_START + 5 * DAY, places=3)

    def test_no_warning_too_early_in_the_window_or_once_the_limit_is_reached(self):
        self.write(as_of=WEEK_START + 0.2 * DAY, seven_day=week(10))
        self.assertIsNone(self.read()["limits"][0]["runs_out_at"])
        self.write(seven_day=week(100))
        self.assertIsNone(self.read()["limits"][0]["runs_out_at"])

    def test_five_hour_window_shows_only_when_the_plan_has_one(self):
        five = {"utilization": 40, "resets_at": iso(RESET)}
        self.write(seven_day=week(21), five_hour=five)
        self.assertEqual([limit["label"] for limit in self.read()["limits"]], ["5 hours", "Week"])

    def test_model_limits_show_only_while_active(self):
        scoped = {"kind": "weekly_scoped", "percent": 12, "resets_at": iso(RESET), "is_active": True,
                  "scope": {"model": {"display_name": "Fable"}}}
        inactive = dict(scoped, is_active=False, scope={"model": {"display_name": "Opus"}})
        self.write(seven_day=week(21), limits=[{"kind": "weekly_all", "percent": 21}, scoped, inactive])
        self.assertEqual([(l["label"], l["percent"]) for l in self.read()["limits"]], [("Week", 21), ("Fable week", 12)])

    def test_missing_corrupt_or_malformed_cache_gives_nothing_or_skips_the_bad_rows(self):
        self.assertIsNone(self.read())
        self.path.write_text("{not json")
        self.assertIsNone(self.read())
        self.path.write_text(json.dumps({"timestamp": "soon", "data": {}}))
        self.assertIsNone(self.read())
        self.write(seven_day={"utilization": "lots", "resets_at": "someday"}, five_hour=[1])
        self.assertEqual(self.read()["limits"], [])


if __name__ == "__main__":
    unittest.main()
