{callPackage}: let
  # Pin committed application source; reuse its runtime dependencies and checks.
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/codex-queue";
    rev = "0410e9dce9f8cd50d7624e6cddc9f7982f5747d0";
  };
in
  callPackage (src + "/package.nix") {inherit src;}
