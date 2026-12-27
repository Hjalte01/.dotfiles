"""Prefer 5 GHz on the UM870's home Wi-Fi, with a verified 2.4 GHz fallback."""

import re
import subprocess
import time
from pathlib import Path

IFACE = "wlp3s0"
PROFILE = "fd66ec64-cdf5-4e89-a19b-f756e67c523f"
SUPPLICANT = "fi.w1.wpa_supplicant1"
RETRY = Path("/run/um870-wifi/retry-5ghz")
COOLDOWN = 3600


def run(*args, timeout=6):
    return subprocess.check_output(args, text=True, timeout=timeout, errors="replace").strip("\n")


def gateway():
    values = run("nmcli", "-g", "GENERAL.CON-UUID,IP4.GATEWAY", "dev", "show", IFACE)
    profile, _, router = values.partition("\n")
    return router if profile == PROFILE and router not in ("", "--") else None


def radios():
    output = run("nmcli", "-t", "--escape", "no", "-f", "IN-USE,FREQ,SIGNAL,BSSID,SSID",
                 "dev", "wifi", "list", "ifname", IFACE, "--rescan", "no")
    for line in output.splitlines():
        row = re.fullmatch(r"([* ]?):(\d+) MHz:(\d+):([0-9A-Fa-f:]{17}):(.+)", line)
        if row:
            mark, freq, signal, bssid, ssid = row.groups()
            yield mark == "*", int(freq), int(signal), bssid.lower(), ssid


def current():
    return next((row for row in radios() if row[0]), None)


def alternative(ssid, prefer_5):
    # Only use radios this saved profile has already authenticated with.
    seen = run("nmcli", "--escape", "no", "-g", "802-11-wireless.seen-bssids",
               "con", "show", "uuid", PROFILE).lower().split(",")
    low, high = (5000, 5900) if prefer_5 else (2400, 2500)
    for attempt in range(7):
        options = [(signal, addr) for active, freq, signal, addr, name in radios()
                   if not active and low <= freq <= high and name == ssid and addr in seen]
        if options:
            return max(options)[1]
        if attempt == 0:
            run("nmcli", "dev", "wifi", "rescan", "ifname", IFACE, "ssid", ssid, timeout=12)
        time.sleep(2)
    return None


def healthy(router):
    # A missing echo counts as slow. Ignore a single outlier in each five.
    probe = subprocess.run(
        ["ping", "-n", "-I", IFACE, "-c", "5", "-i", "0.35", "-w", "4", "-W", "1", router],
        text=True, capture_output=True, timeout=6,
    )
    if probe.returncode not in (0, 1):
        raise RuntimeError(probe.stderr.strip() or "gateway probe failed")
    replies = re.findall(r"icmp_seq=(\d+).*?time[=<]([\d.]+) ms", probe.stdout)
    return len({seq for seq, ms in replies if float(ms) < 200}) >= 4


def stalled(router):
    if healthy(router):
        return False
    time.sleep(2)
    return gateway() == router and not healthy(router)


def roam(router, origin, target):
    # Reassociate in place. Never bring down the interface, rewrite the profile,
    # or assume that a successful D-Bus request means the radio has switched.
    active = current()
    if not active or active[3] != origin or gateway() != router:
        return False
    path = run("busctl", "call", SUPPLICANT, "/fi/w1/wpa_supplicant1", SUPPLICANT,
               "GetInterface", "s", IFACE).split('"')[1]
    run("busctl", "call", SUPPLICANT, path, SUPPLICANT + ".Interface", "Roam", "s", target)
    for _ in range(10):
        time.sleep(1)
        active = current()
        if active and active[3] == target and gateway() == router:
            print(f"Connected at {active[1]} MHz", flush=True)
            return True
    raise RuntimeError("Roam did not reach the requested radio")


def ssh_active():
    return bool(run("ss", "-Htn", "state", "established", "( sport = :22 )"))


def can_retry():
    if RETRY.exists() and time.monotonic() < float(RETRY.read_text()):
        return False
    # Recovery probes must not interrupt SSH. Fallback still works during SSH.
    return not ssh_active()


def check():
    router = gateway()
    if not router:
        return
    active = current()
    if not active:
        return
    _, freq, _, origin, ssid = active
    if 5000 <= freq <= 5900:
        if not stalled(router):
            return
        print("Two slow gateway probes on 5 GHz, looking for 2.4 GHz", flush=True)
        target = alternative(ssid, False)
        if target:
            RETRY.write_text(str(time.monotonic() + COOLDOWN))
            if roam(router, origin, target) and stalled(router):
                print("Gateway also slow on 2.4 GHz", flush=True)
    elif 2400 <= freq <= 2500 and can_retry():
        # Throttle even failed scans. Keep the known-good radio for rollback.
        RETRY.write_text(str(time.monotonic() + COOLDOWN))
        target = alternative(ssid, True)
        if not target or not healthy(router) or ssh_active():
            return
        if roam(router, origin, target):
            # On this adapter the first seconds after associating can look
            # good even when packets start arriving in batches just afterward.
            for delay in (3, 8):
                time.sleep(delay)
                if gateway() != router:
                    return
                if stalled(router):
                    print("5 GHz retry stalled, restoring 2.4 GHz", flush=True)
                    roam(router, target, origin)
                    break


if __name__ == "__main__":
    check()
