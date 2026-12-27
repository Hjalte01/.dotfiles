# Hub browser navigation

Open [the private Hub](https://mobile-dev.tail55f864.ts.net/) and navigate normally. Back and Forward follow section and item changes, including closing and reopening linked panels. Copying an address opens the same view when the item still exists and the other device has access.

The Hub keeps its existing Tailscale identity and each app's sign-in rules. A link cannot unlock a profile. No passwords, draft text, file selections, or free-text searches are saved by the navigation code. A full reload can still clear an unsaved form. A new tab has its own study session.

## Coverage

| Site | Examples |
| --- | --- |
| Hub | Categories, inactive apps, Manage and Focus |
| Codex Queue | Compose, project picker, queue filters panel and run drawer. Existing links serve runs, settings and repositories. |
| Game Factory | Batches and existing game links |
| Roblox Studio | Game selection, maps, design routes, asset tabs, filters and review |
| Roblox Review | Project, tabs, settings, run and comparison |
| Roblox Sites | Game filter, result and selected model |
| Roblox Ideas & Trends | Ideas, editor, market snapshots and genres |
| Thesis Learning | Questions, topics, briefs, tour, study cards and existing page links |
| AI Concepts | Groups and existing lesson, path, map and source links |
| ATDL Learning | Topics, study cards and material filters |
| Cookbook | Categories and recipe links |
| Manga Shelf | Shelf tabs, status, source, sorting, expanded series and dialogs |
| Folio | Separate origin and existing profile-aware routes |
| Photo Calendar | Month or year, settings panel and image drawer |
| Playtests | Recording list, guide and recent session details |
| Media and Downloads | Native links. The linked services and players keep their own controls. |

## Maintenance

The LPS flake applies small source patches under `pkgs/hub-history/` to the pinned app packages. The Hub's HTML injection in `nixos/mobile-dev.nix` also loads `/hub-history.js`. Its adapters in `views.js` match specific top-level pages. They skip nested frames and other origins. Keep new actions such as saving, deleting, rating, or submitting out of history restoration.

For a new view, add a URL with a stable item ID or section, a way to restore it on load and traversal, and a case in `pkgs/hub-history/browser.cjs`. Check the patches when changing an app pin. Transient settings, slider movements, editor contents, and individual game inputs stay outside the navigation stack.

Run the browser checks from a connected device with Node, Playwright and Chromium available. Set `NODE_PATH` to an existing Playwright installation's node_modules directory if needed. Set `CHROMIUM` to use a specific Chromium executable.

```sh
timings run hub.browser -- node pkgs/hub-history/browser.cjs
TAP=1 VIEW_WIDTH=768 timings run hub.browser -- node pkgs/hub-history/browser.cjs
```

The checks use fresh browser contexts and the current Hub catalogue. They exercise Back, Forward, reloads and direct links. They use the signed-out Folio view and leave account settings and service credentials alone. Use `ONLY=calendar` to run a matching subset. Touch emulation in Chromium does not cover WebKit on iPad.
