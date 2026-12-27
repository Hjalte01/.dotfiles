"""Offline checks for the UM870 Wi-Fi timer, with no network or root access."""

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, call

spec = importlib.util.spec_from_file_location(
    "wifi", Path(__file__).resolve().parents[1] / "nixos/um870-wifi.py"
)
wifi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wifi)

GW = "192.0.2.1"
FAST = "02:00:00:00:00:05"
SLOW = "02:00:00:00:00:02"
HOME = "example"


class WifiTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(wifi, "RETRY", Path(tmp.name) / "retry"))
        self.enterContext(patch.object(wifi.time, "sleep"))
        self.enterContext(patch.object(wifi, "gateway", return_value=GW))
        self.current = self.enterContext(patch.object(wifi, "current"))
        self.current.return_value = (True, 5180, 90, FAST, HOME)
        self.choose = self.enterContext(patch.object(wifi, "alternative", return_value=SLOW))
        self.ssh = self.enterContext(patch.object(wifi, "ssh_active", return_value=False))
        self.roam = self.enterContext(patch.object(wifi, "roam", return_value=True))
        self.ping = self.enterContext(patch.object(wifi.subprocess, "run"))

    def probes(self, *batches):
        self.ping.side_effect = [
            subprocess.CompletedProcess([], int(len(batch) < 5),
                stdout="".join(f"icmp_seq={i} ttl=64 time={ms} ms\n" for i, ms in enumerate(batch)))
            for batch in batches
        ]

    def test_no_route_or_unrelated_profile(self):
        wifi.gateway.return_value = None
        wifi.check()
        self.current.assert_not_called()
        self.ping.assert_not_called()

    def test_isolated_outlier_and_transient_slowdown(self):
        self.probes([1, 2, 3, 5, 800], [300, 400, 900], [2, 3, 1, 5])
        wifi.check()
        wifi.check()
        self.choose.assert_not_called()
        self.roam.assert_not_called()

    def test_repeated_stalls_fall_back_even_during_ssh(self):
        self.ssh.return_value = True
        self.probes([1, 500, 300, 2, 4], [], [4] * 5)
        wifi.check()
        self.roam.assert_called_once_with(GW, FAST, SLOW)
        self.assertTrue(wifi.RETRY.exists())

    def test_no_candidate_keeps_link(self):
        self.choose.return_value = None
        self.probes([], [])
        wifi.check()
        self.roam.assert_not_called()

    def test_retry_respects_cooldown_and_ssh(self):
        self.current.return_value = (True, 2457, 90, SLOW, HOME)
        wifi.RETRY.write_text(str(wifi.time.monotonic() + 120))
        wifi.check()
        wifi.RETRY.write_text("0")
        self.ssh.return_value = True
        wifi.check()
        self.choose.assert_not_called()

    def test_retry_checks_ssh_again_after_scan(self):
        self.current.return_value = (True, 2457, 90, SLOW, HOME)
        self.choose.return_value = FAST
        self.ssh.side_effect = [False, True]
        self.probes([2] * 5)
        wifi.check()
        self.roam.assert_not_called()

    def test_failed_retry_restores_original_radio(self):
        self.current.return_value = (True, 2457, 90, SLOW, HOME)
        self.choose.return_value = FAST
        self.probes([1] * 5, [400] * 5, [500] * 5)
        wifi.check()
        self.assertEqual(self.roam.call_args_list, [call(GW, SLOW, FAST), call(GW, FAST, SLOW)])

    def test_healthy_retry_stays_on_5ghz(self):
        self.current.return_value = (True, 2457, 90, SLOW, HOME)
        self.choose.return_value = FAST
        self.probes([2] * 5, [3] * 5, [4] * 5)
        wifi.check()
        self.roam.assert_called_once_with(GW, SLOW, FAST)

    def test_delayed_stall_after_successful_first_probe(self):
        self.current.return_value = (True, 2457, 90, SLOW, HOME)
        self.choose.return_value = FAST
        self.probes([2] * 5, [3] * 5, [1300, 900, 600, 300, 10], [350] * 5)
        wifi.check()
        self.assertEqual(self.roam.call_args_list, [call(GW, SLOW, FAST), call(GW, FAST, SLOW)])


class RadioTest(unittest.TestCase):
    def test_select_known_radio_from_same_network_only(self):
        rows = (f"*:5180 MHz:80:{FAST.upper()}:example\n"
                f" :2457 MHz:90:02:00:00:00:00:aa:example\n"
                f" :2457 MHz:99:02:00:00:00:00:bb:other\n"
                f" :2457 MHz:70:{SLOW.upper()}:example\n")
        with patch.object(wifi, "run", side_effect=[f"{FAST},{SLOW},02:00:00:00:00:bb", rows]):
            self.assertEqual(wifi.alternative(HOME, False), SLOW)

    def test_ignore_changed_connection(self):
        with patch.object(wifi, "current", return_value=(True, 2457, 85, SLOW, HOME)), \
             patch.object(wifi, "run") as tool:
            self.assertFalse(wifi.roam(GW, FAST, SLOW))
            tool.assert_not_called()


if __name__ == "__main__":
    unittest.main()
