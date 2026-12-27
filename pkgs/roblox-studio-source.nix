# Both Roblox website services use the same verified source revision.
builtins.fetchGit {
  url = "file:///home/hjalte/documents/roblox-gamemodes";
  rev = "c9ac475460d4b38a0350443a64651fe303a1580f";
}
