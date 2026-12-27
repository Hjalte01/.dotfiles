{pkgs, ...}: {
  # Share the tool between Linux hosts. Credentials are entered locally at
  # runtime and must never be supplied through a Nix option or home.file.
  home.packages = [(pkgs.callPackage ../pkgs/roblox-cloud.nix {})];

  home.file.".local/share/roblox-cloud/README.md".source = ../docs/roblox-cloud.md;
  home.file.".codex/skills/roblox-test-hub".source = ../skills/roblox-test-hub;
}
