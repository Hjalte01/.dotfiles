{callPackage}: let
  # Pin committed application source; reuse its runtime dependencies and checks.
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/codex-queue";
    rev = "6a13f32790e524ac0fe063bacec3becaf3c8793f";
  };
in
  callPackage (src + "/package.nix") {inherit src;}
