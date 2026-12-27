{callPackage}: let
  # Pin committed application source; reuse its runtime dependencies and checks.
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/codex-queue";
    rev = "126de28f978030d8211dacdd072678c677019626";
  };
  queue = callPackage (src + "/package.nix") {inherit src;};
in
  queue.overrideAttrs (old: {
    patches = (old.patches or []) ++ [ ./codex-queue-projects.patch ];
    postPatch = (old.postPatch or "") + ''
      cp ${./test-queue-projects.py} tests/test_registered_projects.py
    '';
  })
