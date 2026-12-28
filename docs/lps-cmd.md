# LPS command picker

On the PC, press **Super+Space** and search for `lps-cmd` to open the picker in Ghostty.

Run `lps-cmd` on the PC or the LPS. Type a few words to filter the list,
or start with a search such as `lps-cmd games`, `lps-cmd saves` or
`lps-cmd connect`. The preview shows the full command. Click a row or press
Enter to copy it. Escape cancels without changing the last selection.

Paste into the shell on the indicated machine. Replace example paths, names
and options before pressing Enter. **Both** means the command works on
either machine. The picker never runs the selected command.

- In tmux, press **Ctrl+A**, release, then **]** to paste. This works even
  when the SSH client blocks clipboard updates.
- Outside tmux, use your terminal's paste shortcut. Remote clipboard updates
  require OSC 52 support in the SSH client.
- `lps-cmd --last` copies the last selection on this machine again.
- `lps-cmd --list` prints all templates without touching the clipboard.

The save transfer templates skip existing files to avoid replacing progress.
For game setup see [Games on the LPS](lps-games.md).

Add shared entries to `data/lps-commands.tsv` as four tab-separated fields
for machine, category, label and command, then rebuild. Use placeholders for
personal paths. Keep secrets out of the catalog. Only the most recent row is
saved locally under `$XDG_STATE_HOME/lps-cmd/last`, normally
`~/.local/state/lps-cmd/last`.
