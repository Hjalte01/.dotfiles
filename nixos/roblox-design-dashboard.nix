# VPS-only visual reviews. Studio and provider workers remain separate.
{ pkgs, ... }:
let
  dashboard = pkgs.callPackage ../pkgs/roblox-design-dashboard.nix {};
  source = "/srv/roblox-design-source";
  repository = "/home/hjalte/documents/roblox-gamemodes";
in {
  users.groups.roblox-design-dashboard = {};
  users.users.roblox-design-dashboard = {
    isSystemUser = true;
    group = "roblox-design-dashboard";
    home = "/var/lib/roblox-design-dashboard";
  };
  systemd.tmpfiles.rules = [
    "d ${source} 0755 root root -"
    "d /home/hjalte/documents/roblox-design-candidates 0700 hjalte users -"
  ] ++ map (file:
    # Private checkouts can leave these sources at 0600. The dashboard hashes them.
    "a+ ${repository}/games/awakened_miner/${file} - - - - u:roblox-design-dashboard:r--"
  ) [
    "concept/README.md"
    "game/art/passes/README.md"
    "game/src/Client/FilmCast.luau"
    "game/src/Client/FilmOverlay.luau"
    "game/src/Client/Storyboard.luau"
    "game/src/Shared/Passes.luau"
    "game/tests/films.luau"
  ];
  systemd.services.roblox-design-dashboard = {
    description = "Private Roblox visual design reviews";
    wantedBy = [ "multi-user.target" ];
    after = [ "network.target" ];
    path = [ pkgs.git ];
    environment = {
      PYTHONDONTWRITEBYTECODE = "1";
      PYTHONUNBUFFERED = "1";
      DASHBOARD_REPO = source;
      # Keep game registrations with the read-only checkout they describe.
      DASHBOARD_CONFIG_DIR = "${source}/website/config";
      DASHBOARD_STATE = "/var/lib/roblox-design-dashboard";
      CAPTURE_ROOT = "/var/lib/roblox-design-dashboard/gallery/current";
      DASHBOARD_HOST = "127.0.0.1";
      DASHBOARD_PORT = "8765";
      DASHBOARD_DISCOVER_GAMES = "1";
      DASHBOARD_BASE_PATH = "/roblox";
      ASSET_STUDIO_URL = "http://127.0.0.1:8766/roblox/assets";
      ROBLOX_ASSET_BUNDLES = "/run/roblox-approved-assets";
      MAP_STUDIO_WORKER_ROOT = "/var/lib/roblox-asset-studio/jobs/maps";
      MAP_STUDIO_ARTIFACT_ROOT = "/run/roblox-map-jobs";
      DASHBOARD_ALLOWED_HOSTS = "mobile-dev.tail55f864.ts.net,mobile-dev";
      DASHBOARD_REVISION = dashboard.src.rev;
      GIT_OPTIONAL_LOCKS = "0";
      GIT_CONFIG_COUNT = "1";
      GIT_CONFIG_KEY_0 = "safe.directory";
      GIT_CONFIG_VALUE_0 = source;
    };
    serviceConfig = {
      User = "roblox-design-dashboard";
      Group = "roblox-design-dashboard";
      ExecStart = "${dashboard}/bin/roblox-design-dashboard";
      WorkingDirectory = "/var/lib/roblox-design-dashboard";
      StateDirectory = "roblox-design-dashboard";
      StateDirectoryMode = "0700";
      EnvironmentFile = "-/var/lib/roblox-design-dashboard/worker.env";
      Restart = "on-failure";
      RestartSec = 3;
      UMask = "0077";
      NoNewPrivileges = true;
      PrivateTmp = true;
      PrivateDevices = true;
      ProtectHome = true;
      ProtectSystem = "strict";
      # Preserve the actual Git source identity, mounted read-only despite ProtectHome.
      BindReadOnlyPaths = [
        "${repository}:${source}"
        "/var/lib/roblox-asset-studio/bundles:/run/roblox-approved-assets"
        "/var/lib/roblox-asset-studio/jobs/maps:/run/roblox-map-jobs"
      ];
      SupplementaryGroups = [ "users" ];
      ProtectKernelTunables = true;
      ProtectControlGroups = true;
      RestrictSUIDSGID = true;
      RestrictAddressFamilies = [ "AF_UNIX" "AF_INET" "AF_INET6" ];
      MemoryMax = "768M";
    };
  };
  # Released design/implementation jobs reuse the signed-in serial queue; dispatch defaults paused.
  systemd.services.roblox-design-worker = let
    queue = pkgs.callPackage ../pkgs/codex-queue.nix {};
    python = pkgs.python3.withPackages (p: [ p.flask p.pywebpush p.cryptography ]);
    # Ordering alone does not wait for the initial gallery import to open HTTP.
    readiness = pkgs.writeText "roblox-design-worker-ready.py" ''
      import json,time,urllib.request,urllib.error
      for attempt in range(45):
          try:
              with urllib.request.urlopen("http://127.0.0.1:8765/roblox/api/health", timeout=1) as response:
                  state = json.loads(response.read(8192))
              if state.get("ok") is True and state.get("revision") == "${dashboard.src.rev}":
                  break
          except (OSError, ValueError, urllib.error.URLError):
              pass
          time.sleep(0.5)
      else:
          raise SystemExit("Dashboard did not become ready at the expected revision; retrying safely.")
    '';
    workerConfig = pkgs.writeText "roblox-design-worker.json" (builtins.toJSON {
      # Only advertise explicitly enabled games that are still registered.
      games = [ "era_mining" ];
      resources = [ "codex:serial" ];
      timeoutSeconds = 86400;
      commands.implement = [ "${python}/bin/python3" "-B" "${dashboard}/share/roblox-design-dashboard/website/implementation_adapter.py" ];
      commands.generate = [ "${python}/bin/python3" "-B" "${dashboard}/share/roblox-design-dashboard/website/codex_queue_adapter.py" ];
    });
  in {
    description = "Roblox design and isolated implementation worker";
    path = [ pkgs.git pkgs.openssh ];
    wantedBy = [ "multi-user.target" ];
    after = [ "roblox-design-dashboard.service" "codex-queue.service" ];
    wants = [ "roblox-design-dashboard.service" "codex-queue.service" ];
    environment = {
      PYTHONUNBUFFERED = "1";
      PYTHONDONTWRITEBYTECODE = "1";
      PYTHONPATH = "${queue}/${pkgs.python3.sitePackages}";
      CODEX_HOME = "/home/hjalte/.codex";
      DASHBOARD_QUEUE_DB = "/var/lib/codex-queue/queue.sqlite3";
      DASHBOARD_QUEUE_REPOSITORY = repository;
      DASHBOARD_QUEUE_LINKS = "/var/lib/roblox-design-worker/queue-links";
      DASHBOARD_IMPLEMENTATION_ENABLED = "1";
      DASHBOARD_IMPLEMENTATION_CONFIG_DIR = "${repository}/website/config";
      DASHBOARD_IMPLEMENTATION_WORKTREES = "/home/hjalte/documents/roblox-design-candidates";
      DASHBOARD_IMPLEMENTATION_LINKS = "/var/lib/roblox-design-worker/implementation-links";
      DASHBOARD_GENERATED_IMAGES = "/home/hjalte/.codex/generated_images";
    };
    serviceConfig = {
      User = "hjalte";
      Group = "users";
      TimeoutStartSec = 90;
      ExecStartPre = "${python}/bin/python3 -B ${readiness}";
      ExecStart = "${python}/bin/python3 -B ${dashboard}/share/roblox-design-dashboard/website/worker.py --server http://127.0.0.1:8765/roblox --config ${workerConfig} --worker-id mobile-dev-design --work-dir /var/lib/roblox-design-worker/jobs";
      StateDirectory = "roblox-design-worker";
      StateDirectoryMode = "0700";
      WorkingDirectory = "/var/lib/roblox-design-worker";
      EnvironmentFile = "/var/lib/roblox-design-dashboard/worker.env";
      Restart = "on-failure";
      RestartSec = 5;
      UMask = "0077";
      NoNewPrivileges = true;
      PrivateTmp = true;
      PrivateDevices = true;
      ProtectHome = "read-only";
      ProtectSystem = "strict";
      ReadWritePaths = [ "/var/lib/codex-queue" "/var/lib/roblox-design-worker" "/home/hjalte/documents/roblox-design-candidates" "${repository}/.git" ];
      ProtectKernelTunables = true;
      ProtectControlGroups = true;
      RestrictSUIDSGID = true;
      RestrictAddressFamilies = [ "AF_UNIX" "AF_INET" "AF_INET6" ];
      MemoryMax = "256M";
    };
  };
}
