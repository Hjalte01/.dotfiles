#!/usr/bin/env python3
"""Local game shelf for the private Moonlight desktop. No network listener."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

LIBRARY = Path.home() / "Games"
CONFIG = Path.home() / ".config/lps-games"


def folders():
    LIBRARY.mkdir(mode=0o700, exist_ok=True)
    return sorted((p for p in LIBRARY.iterdir()
                   if not p.name.startswith(".") and not p.is_symlink() and p.is_dir()),
                  key=lambda p: p.name.casefold())


def scripts(folder):
    choices = []
    for path in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
        if path.name.startswith(".") or path.is_symlink() or not path.is_file():
            continue
        if path.suffix == ".sh":
            interpreter = [] if os.access(path, os.X_OK) else ["bash"]
        elif path.suffix == ".py":
            interpreter = ["python3"]
        else:
            continue
        choices.append(["steam-run", *interpreter, "./" + path.name])
    return choices


def preference(folder):
    return CONFIG / (folder.name + ".json")


def save(folder, argv):
    if not argv:
        preference(folder).unlink(missing_ok=True)
        return
    CONFIG.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=CONFIG, delete=False) as tmp:
        json.dump(argv, tmp)
    os.replace(tmp.name, preference(folder))


def resolve(folder):
    """Return argv and status. An explicit but invalid choice must never fall back."""
    try:
        if preference(folder).exists():
            args = json.loads(preference(folder).read_text())
            if (isinstance(args, list) and args and args[0]
                    and all(isinstance(s, str) and "\0" not in s for s in args)):
                return args, "Custom"
            return None, "Invalid command"
        choices = scripts(folder)
    except (ValueError, OSError):
        return None, "Check settings"
    # Ren'Py bundles both a shell wrapper and a same-named Python bootstrap.
    for suffix in (".sh", ".py"):
        matches = [args for args in choices if args[-1].endswith(suffix)]
        if len(matches) == 1:
            return matches[0], "Automatic"
        if matches:
            return None, "Choose launcher"
    return None, "No launcher"


def main():
    parser = argparse.ArgumentParser(description="Manage Moonlight games in ~/Games")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list")
    commands.add_parser("library")
    for action in ("set", "reset"):
        command = commands.add_parser(action)
        command.add_argument("folder")
        if action == "set":
            command.add_argument("argv", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.action == "library":
        library()
    elif args.action == "list":
        for folder in folders():
            argv, status = resolve(folder)
            print(folder.name, shlex.join(argv) if argv else status, sep="\t")
    else:
        folder = LIBRARY / args.folder
        if args.folder != folder.name or folder not in folders():
            parser.error("Use a folder name from lps-games list")
        if args.action == "set" and (not args.argv or not args.argv[0]):
            parser.error("Supply a foreground command and its arguments")
        save(folder, args.argv if args.action == "set" else None)


def route_audio():
    # SDL can explicitly open the desktop default despite PULSE_SINK. When
    # Moonlight mutes host playback, Sunshine creates its own capture sink.
    def pactl(*args):
        return subprocess.check_output(["pactl", *args], text=True, timeout=2)

    try:
        default = pactl("get-default-sink").strip()
        target = default if default.startswith("sink-sunshine-") else os.environ["PULSE_SINK"]
        group = Path("/proc/self/cgroup").read_bytes()
        for stream in json.loads(pactl("-f", "json", "list", "sink-inputs")):
            props = stream["properties"]
            pid = str(props.get("application.process.id", ""))
            if not pid.isdecimal() or props.get("target.object") == target:
                continue
            try:
                if Path(f"/proc/{pid}/cgroup").read_bytes() == group:
                    pactl("move-sink-input", str(stream["index"]), target)
            except FileNotFoundError:
                pass  # The client just exited.
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Audio routing failed: {error}", flush=True)


CSS = b"""
window { background: #101623; color: #f1f5ff; font: 20px 'DejaVu Sans'; }
#heading { font-size: 41px; font-weight: bold; }
#eyebrow { color: #74e6cc; font-size: 16px; font-weight: bold; letter-spacing: 3px; }
#row { background: #1c273a; border: 1px solid #344260; border-radius: 20px; padding: 18px 24px; }
#title { font-size: 26px; font-weight: bold; }
#detail { color: #b0bed7; font-size: 18px; }
button { background: #293852; color: #edf2ff; border: none; box-shadow: none;
         border-radius: 14px; padding: 12px 24px; min-height: 36px;
         font-weight: bold; text-shadow: none; }
button:hover { background: #405576; }
button:active { background: #4a678e; }
button#play { background: #73e5ca; color: #0c2628; min-width: 105px; }
button#play:hover { background: #a6f5e1; }
button#play:active { background: #50c8ae; }
"""


def library():
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk, Pango

    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    window = Gtk.Window(title="LPS Games", decorated=False)
    window.connect("destroy", Gtk.main_quit)
    window.set_border_width(46)

    def label(text, style):
        widget = Gtk.Label(label=text, xalign=0, hexpand=True)
        widget.set_name(style)
        widget.set_ellipsize(Pango.EllipsizeMode.END)
        return widget

    def button(text, fn, primary=False):
        widget = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
        if primary:
            widget.set_name("play")
        widget.connect("clicked", lambda _: fn())
        return widget

    def launch(folder, argv):
        try:
            if folder not in folders():
                raise ValueError("Folder was removed")
            game = subprocess.Popen(argv, cwd=folder)
        except (OSError, ValueError) as error:
            show(message=f"Could not start game. {error}")
            return
        window.hide()  # Give the game the whole tiled output.

        def finished(pid, status):
            code = os.waitstatus_to_exitcode(status)
            game.returncode = code
            show(message=f"Game exited with code {code}. Check the launcher." if code else "")

        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, game.pid, finished)
        GLib.timeout_add(1200, route_audio)
        GLib.timeout_add(4000, route_audio)

    def choose(folder, argv):
        try:
            save(folder, argv)
            show()
        except OSError as error:
            show(message=str(error))

    def show(folder=None, page=0, message=""):
        if window.get_child():
            window.get_child().destroy()
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        window.add(body)
        body.add(label("LPS     /     GAMES", "eyebrow"))
        header = Gtk.Box(spacing=16)
        header.add(label(folder.name if folder else "Game library", "heading"))
        header.add(button("Back" if folder else "Refresh", show))
        body.add(header)
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, vexpand=True)
        body.add(rows)

        def row(title, detail, *actions):
            card = Gtk.Box(spacing=16)
            card.set_name("row")
            lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            lines.add(label(title, "title"))
            lines.add(label(detail, "detail"))
            card.add(lines)
            for action in actions:
                card.add(action)
            rows.add(card)

        try:
            items = scripts(folder) if folder else folders()
        except OSError as error:
            items, message = [], str(error)
        if folder:
            items.insert(0, None)
        elif not items:
            rows.add(label("Copy a game folder to ~/Games on the LPS, then tap Refresh.", "detail"))
        page = min(page, max(0, (len(items) - 1) // 4))
        for item in items[4 * page:4 * page + 4]:
            if folder:
                row(Path(item[-1]).name if item else "Automatic",
                    shlex.join(item) if item else "Use the detected launcher",
                    button("Select", lambda argv=item: choose(folder, argv), True))
                continue
            argv, status = resolve(item)
            title = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", item.name.removesuffix("-pc"))
            title = re.sub(r"-v?(?=\d+\.)", "   ", title).replace("_", " ")
            actions = [button("Launcher", lambda path=item: show(path))]
            if argv:
                actions.append(button("▶  Play", lambda path=item, cmd=argv: launch(path, cmd), True))
            detail = shlex.join(argv) if argv and status == "Automatic" else status
            if status == "No launcher":
                detail = "No launcher found. Use lps-games set on the LPS."
            row(title, detail, *actions)
        footer = Gtk.Box(spacing=12)
        help_text = ("Choose a script or use lps-games set for a custom command."
                     if folder else "Quit in the game to return here. Disconnect in Moonlight to resume later.")
        footer.add(label(message or help_text, "detail"))
        if page:
            footer.add(button("Previous", lambda: show(folder, page - 1)))
        if len(items) > (page + 1) * 4:
            footer.add(button("Next", lambda: show(folder, page + 1)))
        body.add(footer)
        window.show_all()

    show()
    Gtk.main()


if __name__ == "__main__":
    main()
