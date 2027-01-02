import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/codex-reset.py"
spec = importlib.util.spec_from_file_location("codex_reset", SCRIPT)
reset = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reset)

NOW = reset.timestamp("2027-01-02T10:00:00Z")
OLD = "2027-01-01T01:09:01Z"
NEW = "2027-01-02T09:30:00Z"


def feed(**fields):
    return {"last_reset_at": OLD, "official_signal": None, **fields}


class UpdateTests(unittest.TestCase):
    def setUp(self):
        timezone = patch.dict(os.environ, TZ="Europe/Copenhagen")
        timezone.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(timezone.stop)
        self.state = {}

    def delivered(self, data):
        messages = []
        for message, change in reset.updates(data, self.state, NOW):
            self.state.update(change)
            messages.append(message)
        return messages

    def test_quiet_baseline_model_changes_and_old_cache(self):
        self.assertEqual(self.delivered(feed()), [])
        self.assertEqual(self.delivered(feed(probabilities={"rounded_24h": 99},
                                             time_window={"label": "21:00"})), [])
        current = feed(last_reset_at=NEW)
        self.assertEqual(self.delivered(current)[0][:2], ("Codex reset confirmed", "10:30"))
        for response in [current, feed(), feed(last_reset_at=None), current]:
            self.assertEqual(self.delivered(response), [])

    def test_announcement_reruns_only_for_changed_target_or_new_id(self):
        window = {"target_kind": "deadline", "target_at": "2027-01-02T15:00:00Z"}
        signal = {"tweet_id": "1", "window": window}
        data = feed(official_signal=signal)
        self.assertEqual(self.delivered(data)[0][1], "By 16:00")
        data.update(updated_at="2027-01-02T10:01:00Z", age_days=2)
        window["target_at"] = "2027-01-02T16:00:00+01:00"
        self.assertEqual(self.delivered(data), [])
        window["target_at"] = "2027-01-02T16:00:00Z"
        self.assertEqual(self.delivered(data)[0][1], "By 17:00")
        signal["tweet_id"] = "2"
        self.assertEqual(len(self.delivered(data)), 1)
        self.assertEqual(self.delivered(feed(last_reset_at=NEW))[0][1], "10:30")

    def test_homepage_target_uses_summer_offset(self):
        signal = {"tweet_id": "1", "window": {"target_kind": "center",
                                               "target_at": "2027-07-03T22:15:00Z"}}
        msg = self.delivered(feed(reset_outlook={"display_signal": signal}))[0]
        self.assertEqual(msg[1], "Around 00:15")
        self.assertIn("4 July", msg[2])
        self.assertIn("CEST", msg[2])

    def test_window_and_closed_watch(self):
        window = {"start_at": "2027-01-02T22:00:00Z", "end_at": "2027-01-03T01:00:00Z"}
        alert = {"kind": "watch", "state": "active", "id": "1", "window": window}
        data = feed(latest_alert=alert)
        msg = self.delivered(data)[0]
        self.assertEqual(msg[1], "23:00 – 02:00")
        self.assertIn("2 Jan", msg[2])
        self.assertIn("3 Jan", msg[2])
        alert["state"] = "expired"
        self.assertIsNone(reset.active_watch(data, NOW))
        alert["state"] = "active"
        self.assertIsNone(reset.active_watch(data, NOW + 86400))

    def test_undated_watch_and_unverified_completion(self):
        alert = {"kind": "watch", "state": "active", "id": "1"}
        data = feed(latest_alert=alert)
        self.assertEqual(self.delivered(data)[0][1], "Time pending")
        alert["pending"] = "done"
        self.assertEqual(self.delivered(data)[0][1], "Awaiting confirmation")
        self.assertEqual(self.delivered(data), [])

    def test_banked_grant_is_separate(self):
        self.state = {"reset": reset.timestamp(OLD), "checked": NOW - 3600}
        data = feed(reset_outlook={"last_opportunity": {"at": NEW, "types": ["banked"]}})
        self.assertIn("Banked", self.delivered(data)[0][0])
        self.assertEqual(self.delivered(data), [])
        self.assertEqual(self.state["reset"], reset.timestamp(OLD))

    def test_invalid_confirmation_times(self):
        for value in ["2027-01-03T15:00:00Z", "2027-01-01T20:00:00", "broken"]:
            with self.assertRaises(ValueError):
                self.delivered(feed(last_reset_at=value))


class CheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "state.json"

    def check(self, minute):
        with patch.object(reset.time, "time", return_value=NOW + minute * 60):
            reset.check(self.path)

    @patch.object(reset, "show", side_effect=[False, True])
    @patch.object(reset, "fetch", side_effect=[feed()] + [feed(last_reset_at=NEW)] * 3)
    def test_return_after_idle_and_unseen_notification(self, fetch, show):
        self.check(0)
        self.check(0.5)
        self.assertEqual(fetch.call_count, 1)
        self.check(1)
        self.assertEqual(json.loads(self.path.read_text())["reset"], reset.timestamp(OLD))
        self.check(2)
        self.check(3)
        self.assertEqual(show.call_count, 2)
        self.assertEqual(json.loads(self.path.read_text())["reset"], reset.timestamp(NEW))

    def test_offline_and_rate_limits_preserve_the_reset(self):
        error = HTTPError(reset.FEED, 429, "Slow down", {"Retry-After": "180"}, None)
        with patch.object(reset, "fetch", side_effect=[feed(), URLError("offline"), error, feed()]) as fetch:
            self.check(0)
            with self.assertRaises(URLError):
                self.check(1)
            with self.assertRaises(HTTPError):
                self.check(2)
            self.check(4)
            self.assertEqual(fetch.call_count, 3)
            self.check(5)
            self.assertEqual(fetch.call_count, 4)
            self.assertEqual(json.loads(self.path.read_text())["reset"], reset.timestamp(OLD))

    @patch.object(reset.subprocess, "check_output")
    def test_unavailable_desktop_or_virtual_focus(self, read):
        active = "Active=yes\nLockedHint=no\n"
        virtual = {"name": "idle", "focused": True, "dpmsStatus": True}
        panel = {"name": "eDP-1", "focused": False, "dpmsStatus": True}
        for replies in [["Active=yes\nLockedHint=yes"], [active, "do-not-disturb\n"],
                        [active, "default", json.dumps([virtual, dict(panel, dpmsStatus=False)])]]:
            read.side_effect = replies
            self.assertIsNone(reset.visible_output())
        read.side_effect = [active, "default", json.dumps([virtual, panel])]
        self.assertEqual(reset.visible_output(), panel)


if __name__ == "__main__":
    unittest.main()
