# Games on the LPS

Connect the iPad to Tailscale, open Moonlight, then choose **LPS Roblox → Games**.
Select **Play**. Use touch as a mouse for games that expect clicks. Quit in the
game to return to the library. Disconnecting the client leaves the session
available to resume. Save before quitting the app from Moonlight, which stops
the whole Games session. One Moonlight app can be active on this host at a time.

## Add a game

Copy each trusted Linux game as one folder directly under `~/Games/` on the LPS.
For example, from the PC on the home network, run the following for a new folder.

```sh
rsync -a --safe-links "/path/to/My Game" lps-lan:Games/
```

Tap **Refresh**. A single top-level `.sh` takes priority over `.py`. The library
runs the script with steam-run, using Bash for a non-executable shell script
and Python 3 for a Python script. For multiple scripts of the same preferred type,
tap **Launcher** and pick one. **Automatic** clears the saved choice.

Run these commands on the LPS to inspect or override the command. Supply a
foreground program and literal arguments. The working directory is the game folder.

```sh
lps-games list
lps-games set "My Game" steam-run ./bin/game --fullscreen
lps-games reset "My Game"
```

The launcher stores choices under `~/.config/lps-games/`. It runs as your LPS
account. Only launch code you trust. No game files or settings go into the flake.
For Ren'Py, copy the matching `~/.renpy/<game-id>/` as well as the game folder.
Keep signing keys on their original host. Confirm imported saves only if you
recognize them. Saves on the two machines are independent.

## Troubleshooting

Use `journalctl --user -u lps-games -n 50` for launch errors.
The Games tile starts `lps-games.service` on workspace 11 of the existing
private Sway desktop. It uses the display from `/run/lps-roblox/session`.
Check that the stream is idle before restarting the desktop or changing the
Sunshine configuration. Restarting it interrupts active games.
