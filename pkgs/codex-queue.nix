{callPackage}: let
  # Pin committed application source; reuse its runtime dependencies and checks.
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/codex-queue";
    rev = "126de28f978030d8211dacdd072678c677019626";
  };
in
  callPackage (src + "/package.nix") {inherit src;}
