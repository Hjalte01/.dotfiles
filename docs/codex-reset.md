# Codex reset alerts on the PC

The desktop shows a five-second, click-through overlay for a new Codex reset
announcement, a revised time, or a confirmed global reset. **Super+,** closes
the overlay first. **Super+Shift+,** also dismisses the regular notifications.
Use `codex-reset preview` to try it without changing the saved history.
Run `codex-reset status` to see the last check, confirmed reset and last alert.

Times use the PC's local timezone. “By” marks a deadline and “Around” marks
an approximate target. A range is the announced window. If the time is still
unknown, the alert says so. A banked reset reported in the combined outlook
is labeled separately. Check your account to see whether you received it.

The source is the [Codex Reset public API](https://codex-reset.com/developers).
The watcher reads `/api/forecast` without any account credentials. It ignores
probabilities, historical peak hours, countdown ticks and unrelated posts.
It cannot see your personal weekly rollover or confirm an individual balance.

Hyprland starts the watcher at login. It pauses after 45 seconds of inactivity
and checks on return, unlock or wake, subject to the site's one-minute minimum
between requests and any rate limit. While active, it checks about once a
minute. Locked or sleeping displays, the virtual `idle` output and Mako's
Do Not Disturb mode defer delivery until a visible check. When you return,
the watcher uses the latest confirmation and any still-active announcement.

The first successful check records the existing reset silently and shows
an active announcement, if present. State is kept in
`${XDG_STATE_HOME:-~/.local/state}/codex-reset/state.json` across logins.
Use `journalctl --user -u codex-reset.service -u codex-reset-session.service`
to inspect failed requests and session events.
