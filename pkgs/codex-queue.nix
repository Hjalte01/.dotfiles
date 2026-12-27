{callPackage}: let
  # Pin committed application source; reuse its runtime dependencies and checks.
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/codex-queue";
    rev = "f4fe76f145aadff4a56e855a7c332d97aa80d90a";
  };
in
  callPackage (src + "/package.nix") {inherit src;}
