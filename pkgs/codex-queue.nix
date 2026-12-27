{callPackage}: let
  # Pin committed application source; reuse its runtime dependencies and checks.
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/codex-queue";
    rev = "0594d9c0a9d6408e0e42bf93d847ea9b19106dd3";
  };
  queue = callPackage (src + "/package.nix") {inherit src;};
in
  queue.overrideAttrs (old: {
    patches = (old.patches or []) ++ [ ./codex-queue-projects.patch ];
    postPatch = (old.postPatch or "") + ''
      cp ${./test-queue-projects.py} tests/test_registered_projects.py
    '';
  })
