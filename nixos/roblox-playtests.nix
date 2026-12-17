{ codex, dictationLive }:
{ config, pkgs, ... }:
let
  repo = "/home/hjalte/documents/roblox-gamemodes";
  app = "${repo}/website/playtests";
  state = "/var/lib/roblox-playtests";
  socket = "/run/roblox-playtests/api.sock";
  common = {
    wantedBy = [ "multi-user.target" ];
    unitConfig.ConditionPathExists = "${app}/worker.py";
    serviceConfig = {
      User = "hjalte";
      WorkingDirectory = app;
      Restart = "on-failure";
      RestartSec = 5;
      UMask = "0077";
      NoNewPrivileges = true;
      ProtectSystem = "strict";
      ProtectHome = "read-only";
      ReadWritePaths = [ state ];
      RestrictAddressFamilies = [ "AF_UNIX" ];
      MemoryMax = "5G";
      TasksMax = 128;
    };
  };
in {
  systemd.tmpfiles.rules = [ "d ${state} 0700 hjalte users -" ];
  services.nginx.virtualHosts."vps-hub".locations = {
    "= /playtests" = { return = "308 /playtests/"; extraConfig = "absolute_redirect off;"; };
    "^~ /playtests/" = {
      proxyPass = "http://unix:${socket}";
      extraConfig = ''
        if ($roblox_review_owner = 0) { return 403; }
        limit_except GET POST { deny all; }
        proxy_set_header Cookie "";
        proxy_set_header Authorization "";
        proxy_set_header Tailscale-User-Login "";
        proxy_set_header Accept-Encoding "";
        proxy_next_upstream off;
        client_max_body_size 1m;
        proxy_read_timeout 45s;
        access_log off;
      '';
    };
  };
  systemd.services.roblox-playtests = common // {
    description = "Private VPS Hub playtest uploads";
    serviceConfig = common.serviceConfig // {
      Group = config.services.nginx.group;
      RuntimeDirectory = "roblox-playtests";
      RuntimeDirectoryMode = "0750";
      PrivateTmp = true;
      PrivateDevices = true;
      InaccessiblePaths = [ "-/home/hjalte/.codex" "-/home/hjalte/.ssh" "-/home/hjalte/.config" ];
      ExecStart = "${pkgs.python3}/bin/python3 -B ${app}/serve.py --state ${state} --socket ${socket} --origin https://mobile-dev.tail55f864.ts.net";
    };
  };
  # Leave the shared app server outside the upload worker's sandbox and lifecycle.
  systemd.user.services.roblox-playtest-codex = {
    description = "Make the local Codex daemon available to playtest uploads";
    wantedBy = [ "default.target" ];
    unitConfig.ConditionUser = "hjalte";
    restartIfChanged = false;
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "${codex}/bin/codex app-server daemon start";
    };
  };
  systemd.services.roblox-playtest-worker = common // {
    description = "Transcribe playtests and follow fresh LPS Codex threads";
    after = [ "user@1000.service" ];
    wants = [ "user@1000.service" ];
    path = [ pkgs.ffmpeg dictationLive ];
    environment = {
      HOME = "/home/hjalte";
      XDG_RUNTIME_DIR = "/run/user/1000";
      XDG_CACHE_HOME = "${state}/cache";
    };
    serviceConfig = common.serviceConfig // {
      Group = "users";
      Nice = 5;
      ExecStart = "${pkgs.python3}/bin/python3 -B ${app}/worker.py --state ${state} --repo ${repo}";
    };
  };
}
