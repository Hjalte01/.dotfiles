#!/usr/bin/env python3
"""Watch the public Codex Reset feed. No Codex session or credentials needed."""

import argparse
import fcntl
import json
import math
import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

FEED = "https://codex-reset.com/api/forecast"
AGENT = "codex-reset-desktop/1.0 (+https://github.com/Hjalte01/.dotfiles)"
DISPLAY_MS = 5000


def timestamp(value):
    if value is None:
        return None
    date = datetime.fromisoformat(value)
    if date.tzinfo is None:
        raise ValueError("Missing timezone in reset feed")
    return date.timestamp()


def active_watch(data, now):
    """Use absolute targets. The model's time_window is only a historical peak."""
    latest = data.get("latest_alert") or {}
    watch = latest.get("kind") == "watch" and latest.get("state") == "active"
    # The homepage can show a newer signal in its combined reset outlook.
    outlook = data.get("reset_outlook") or {}
    signal = outlook.get("display_signal") or data.get("official_signal") or {}
    if not signal and not watch:
        return None
    if not watch:
        latest = {}
    window = signal.get("window") or latest.get("window") or {}
    start = timestamp(window.get("start_at"))
    end = timestamp(window.get("end_at"))
    target = timestamp(window.get("target_at"))
    if (end or target or float("inf")) <= now:
        return None
    identity = signal.get("tweet_id") or latest.get("id") or signal.get("at")
    if not identity:
        raise ValueError("Missing announcement ID")
    return {
        "id": str(identity),
        "pending": latest.get("pending"),
        "start": start,
        "end": end,
        "target": target,
        "kind": window.get("target_kind"),
    }


def local_time(at):
    return datetime.fromtimestamp(at).astimezone()


def when(at):
    date = local_time(at)
    return date.strftime("%H:%M"), date.strftime("%A, %-d %B  ·  %Z")


def announcement(watch):
    title = "Codex reset announced"
    start, end, target = watch["start"], watch["end"], watch["target"]
    if target or end:
        at = target or end
        if watch["kind"] == "deadline":
            at = math.ceil(at / 60) * 60
        clock, date = when(at)
        if watch["kind"] == "center":
            return title, f"Around {clock}", date
        if start and end and not target and watch["kind"] != "deadline":
            first, last = local_time(start), local_time(end)
            if first.date() == last.date() and first.tzname() == last.tzname():
                return title, f"{first:%H:%M} – {clock}", date
            return title, f"{first:%H:%M} – {clock}", f"{first:%-d %b %Z}  →  {last:%-d %b %Z}"
        return title, f"By {clock}", date
    if watch["pending"] in ("done", "on_its_way"):
        return "Codex reset reported", "Awaiting confirmation", "No reset time confirmed yet"
    return "Codex reset watch", "Time pending", "No reset time announced yet"


def updates(data, state, now):
    """Return (message, state changes) pairs. Acknowledge only after display."""
    reset = timestamp(data["last_reset_at"])
    if reset is not None and reset > now:
        raise ValueError("Future confirmation in reset feed")
    if reset and reset < (state.get("reset") or 0):
        return  # An older cached response cannot advance the tracker.
    if "reset" not in state:
        # Seed the old reset silently. A current announcement is still useful.
        state["reset"] = reset
    elif reset is not None and reset > (state["reset"] or 0):
        yield ("Codex reset confirmed", *when(reset)), {"reset": reset}

    # A banked reset is a separate credit. It never advances the global clock.
    state.setdefault("banked", state.get("checked", now))
    opportunity = (data.get("reset_outlook") or {}).get("last_opportunity") or {}
    if "banked" in opportunity.get("types", []):
        at = timestamp(opportunity.get("at"))
        if at and state["banked"] < at <= now:
            yield ("Banked Codex reset reported", *when(at)), {"banked": at}

    watch = active_watch(data, now)
    seen = state.get("watches", [])
    if watch and watch not in seen:
        other = [old for old in seen if old["id"] != watch["id"]]
        yield announcement(watch), {"watches": [*other[-15:], watch]}


def fetch():
    request = Request(FEED, headers={"User-Agent": AGENT, "Accept": "application/json"})
    with urlopen(request, timeout=8) as response:
        return json.loads(response.read(256 * 1024))


def retry_after(value, now):
    if value.isdigit():
        return now + int(value)
    try:
        return parsedate_to_datetime(value).timestamp()
    except (TypeError, ValueError, OverflowError):
        return now + 300


def save(path, state):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state) + "\n")
    temp.replace(path)


def check(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(path.read_text()) if path.exists() else {}
        now = time.time()
        if now < state.get("next_check", 0):
            return
        # The public API permits at most one poll per minute, including wakes.
        state["next_check"] = now + 60
        save(path, state)
        try:
            data = fetch()
        except HTTPError as exc:
            if exc.code == 429:
                delay = retry_after(exc.headers.get("Retry-After", ""), time.time())
                state["next_check"] = max(state["next_check"], delay)
                save(path, state)
            raise
        for message, change in updates(data, state, time.time()):
            if not show(message):
                break
            state.update(change)
            state["last_shown"] = message
            save(path, state)
        state["checked"] = now
        save(path, state)


def draw(cr, width, height, message, preview):
    import cairo

    title, clock, date = message
    confirmed = title.endswith("confirmed")
    accent = (0.57, 0.94, 0.78) if confirmed else (0.55, 0.85, 1)
    cr.translate(width / 2, height / 2)
    scale = min(height / 870, width / 1130)
    cr.scale(scale, scale)
    # A translucent wash with a darker center for legibility over light apps.
    shade = cairo.RadialGradient(0, 0, 135, 0, 0, 670)
    shade.add_color_stop_rgba(0, 0.045, 0.072, 0.12, 0.95)
    shade.add_color_stop_rgba(1, 0.07, 0.12, 0.19, 0.68)
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source(shade)
    cr.paint()
    cr.set_operator(cairo.OPERATOR_OVER)

    def label(text, y, size, color, bold=False):
        weight = cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL
        cr.select_font_face("Adwaita Sans", cairo.FONT_SLANT_NORMAL, weight)
        cr.set_font_size(size)
        extent = cr.text_extents(text)
        if extent.width > 960:
            cr.set_font_size(size * 960 / extent.width)
            extent = cr.text_extents(text)
        cr.move_to(-extent.x_bearing - extent.width / 2, y - extent.y_bearing - extent.height / 2)
        cr.set_source_rgb(*color)
        cr.show_text(text)

    cr.save()
    cr.translate(0, -180)
    cr.set_source_rgba(*accent, 0.11)
    cr.arc(0, 0, 46, 0, math.tau)
    cr.fill()
    cr.set_line_width(4)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_source_rgb(*accent)
    cr.arc(0, 0, 27, 0, math.tau)
    if confirmed:
        cr.new_sub_path()
        cr.move_to(-12, 0)
        cr.rel_line_to(8, 8)
        cr.rel_line_to(16, -17)
    else:
        cr.move_to(0, -14)
        cr.line_to(0, 0)
        cr.line_to(11, 6)
    cr.stroke()
    cr.restore()

    label(title, -79, 43, accent, bold=True)
    label(clock, 22, 118, (1, 1, 1), bold=True)
    label(date, 119, 30, (0.88, 0.92, 0.98))
    source = "PREVIEW" if preview else "codex-reset.com"
    label(f"{source}    ·    Super + comma to dismiss", 213, 19, (0.75, 0.82, 0.90))


def visible_output():
    def read(*args):
        return subprocess.check_output(args, timeout=2, text=True)

    info = read("loginctl", "show-session", "auto", "-p", "Active", "-p", "LockedHint")
    if "Active=yes" not in info or "LockedHint=no" not in info:
        return None
    if "do-not-disturb" in read("makoctl", "mode").splitlines():
        return None
    monitors = json.loads(read("hyprctl", "-j", "monitors"))
    active = [m for m in monitors if m["name"] != "idle" and m["dpmsStatus"]]
    return next((m for m in active if m["focused"]), active[0] if active else None)


def address():
    return str(Path(os.environ["XDG_RUNTIME_DIR"]) / "codex-reset.sock")


def dismiss():
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
        try:
            sender.sendto(b"dismiss", address())
            return True
        except (FileNotFoundError, ConnectionRefusedError):
            return False


def show(message, preview=False):
    output = visible_output()
    if not output:
        return False

    import cairo
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    gi.require_version("GtkLayerShell", "0.1")
    from gi.repository import Gdk, GLib, Gtk, GtkLayerShell as Layer

    display = Gdk.Display.get_default()
    monitor = display.get_monitor_at_point(output["x"] + 1, output["y"] + 1)
    window = Gtk.Window()
    window.set_app_paintable(True)
    window.set_visual(window.get_screen().get_rgba_visual())
    window.set_accept_focus(False)
    Layer.init_for_window(window)
    Layer.set_namespace(window, "codex-reset")
    Layer.set_monitor(window, monitor)
    Layer.set_layer(window, Layer.Layer.OVERLAY)
    Layer.set_keyboard_mode(window, Layer.KeyboardMode.NONE)
    Layer.set_exclusive_zone(window, -1)
    for edge in (Layer.Edge.TOP, Layer.Edge.BOTTOM, Layer.Edge.LEFT, Layer.Edge.RIGHT):
        Layer.set_anchor(window, edge, True)
    window.connect("realize", lambda w: w.get_window().input_shape_combine_region(
        cairo.Region(), 0, 0
    ))
    painted = False

    def render(widget, cr):
        nonlocal painted
        draw(cr, widget.get_allocated_width(), widget.get_allocated_height(), message, preview)
        painted = True
        return True

    def finish(*_):
        Gtk.main_quit()
        return GLib.SOURCE_CONTINUE

    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as listener:
        path = Path(address())
        path.unlink(missing_ok=True)
        listener.bind(str(path))
        watch = GLib.io_add_watch(listener.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN, finish)
        timeout = GLib.timeout_add(DISPLAY_MS, finish)
        try:
            window.connect("draw", render)
            window.show_all()
            Gtk.main()
        finally:
            GLib.source_remove(timeout)
            GLib.source_remove(watch)
            window.destroy()
            path.unlink(missing_ok=True)
    return painted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "dismiss", "preview", "status"])
    command = parser.parse_args().command
    root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    path = root / "codex-reset" / "state.json"
    if command == "dismiss":
        return 0 if dismiss() else 1
    if command == "preview":
        return 0 if show(("Codex reset preview", "By 20:00", "Example announcement"), True) else 1
    if command == "status":
        state = json.loads(path.read_text()) if path.exists() else {}
        for key, label in [("checked", "Last check"), ("reset", "Last confirmed reset")]:
            value = state.get(key)
            print(label, local_time(value).strftime("%Y-%m-%d %H:%M:%S %Z") if value else "unknown")
        if state.get("last_shown"):
            print("Last alert", " · ".join(state["last_shown"]))
        return 0
    check(path)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, URLError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(f"Codex reset check failed: {error}")
