{ pkgs, config, ... }:
let
  source = ../pkgs/photo-books;
  python = pkgs.python3.withPackages (ps: with ps; [
    flask waitress argon2-cffi pillow pillow-heif reportlab babel pypdf
  ]);
  world = pkgs.fetchurl {
    url = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_50m_admin_0_countries.geojson";
    hash = "sha256-PkWPwDatCmZBHywebKxJxde/uByxEjvFE7IlEaK3/es=";
  };
  origin = "https://mobile-dev.tail55f864.ts.net:10443";
  state = "/var/lib/photo-books";
  environment = {
    PHOTO_STATE = state;
    PHOTO_ORIGIN = origin;
    PHOTO_WORLD = "${world}";
    PHOTO_FONTS = "${pkgs.dejavu_fonts}/share/fonts/truetype";
    PYTHONDONTWRITEBYTECODE = "1";
  };
  server = "${python}/bin/python3 -B ${source}/server.py";
  sandbox = {
    User = "photo-books";
    Group = "nginx";
    StateDirectory = "photo-books";
    StateDirectoryMode = "0700";
    UMask = "0077";
    PrivateDevices = true;
    ProtectSystem = "strict";
    ProtectHome = true;
    PrivateTmp = true;
    NoNewPrivileges = true;
    PrivateNetwork = true;
    RestrictAddressFamilies = [ "AF_UNIX" ];
    ProtectKernelTunables = true;
    ProtectKernelModules = true;
    ProtectControlGroups = true;
    CapabilityBoundingSet = "";
    MemoryMax = "4G";
    TasksMax = 128;
  };
  proxy = "http://unix:/run/photo-books/service.sock";
in {
  users.users.photo-books = {
    isSystemUser = true;
    group = "nginx";
  };

  systemd.services.photo-books = {
    description = "Folio private photo library";
    wantedBy = [ "multi-user.target" ];
    inherit environment;
    path = [ pkgs.ffmpeg ];
    serviceConfig = sandbox // {
      ExecStart = server;
      RuntimeDirectory = "photo-books";
      RuntimeDirectoryMode = "0750";
      Restart = "on-failure";
      RestartSec = 3;
    };
  };
  systemd.services.photo-books-expiry = {
    description = "Remove photos after 30 days in Recently deleted";
    inherit environment;
    serviceConfig = sandbox // {
      Type = "oneshot";
      ExecStart = "${server} --purge";
    };
  };
  systemd.timers.photo-books-expiry = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = "hourly";
      Persistent = true;
    };
  };

  # A separate browser origin keeps other Hub apps outside the photo session.
  services.nginx.virtualHosts."photo-books" = {
    listen = [{ addr = "127.0.0.1"; port = 8086; }];
    locations."= /api/device" = {
      proxyPass = proxy;
      extraConfig = ''
        access_log off;
        client_max_body_size 4k;
        proxy_set_header X-Album-Login $http_tailscale_user_login;
        proxy_set_header X-Album-Owner $roblox_review_owner;
        proxy_set_header Authorization "";
      '';
    };
    locations."/" = {
      proxyPass = proxy;
      extraConfig = ''
        access_log off;
        client_max_body_size 1024m;
        proxy_request_buffering off;
        proxy_buffering off;
        proxy_http_version 1.1;
        proxy_read_timeout 20m;
        proxy_send_timeout 20m;
        proxy_set_header X-Album-Login $http_tailscale_user_login;
        proxy_set_header X-Album-Owner $roblox_review_owner;
        proxy_set_header Cookie "";
        proxy_set_header Authorization "";
      '';
    };
  };
  services.nginx.virtualHosts."vps-hub".locations = {
    "= /photos" = { return = "302 ${origin}/"; };
    "= /photos/" = { return = "302 ${origin}/"; };
    "= /photos/icon.svg" = {
      alias = "${source}/public/icon.svg";
      extraConfig = "default_type image/svg+xml;";
    };
    "= /photos/healthz" = {
      proxyPass = "${proxy}:/healthz";
      extraConfig = ''
        proxy_set_header Cookie "";
        proxy_set_header Authorization "";
      '';
    };
  };
  systemd.services.tailscale-serve-photo-books = {
    description = "Serve Folio over private tailnet HTTPS";
    wantedBy = [ "multi-user.target" ];
    after = [ "tailscaled.service" "nginx.service" "photo-books.service" ];
    wants = [ "tailscaled.service" "nginx.service" "photo-books.service" ];
    path = [ config.services.tailscale.package ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      TimeoutStartSec = "20s";
      Restart = "on-failure";
      RestartSec = "15s";
    };
    script = ''
      tailscale serve --bg --yes --https=10443 http://127.0.0.1:8086
    '';
    preStop = ''
      tailscale serve --https=10443 off
    '';
  };

  # Run integration checks at build time using only temporary fixture images.
  system.extraDependencies = [
    (pkgs.runCommand "folio-checked" (environment // {
      nativeBuildInputs = [ python pkgs.nodejs ];
    }) ''
      cd ${source}
      node --check public/app.js
      python3 -B -m unittest -v test_folio
      touch "$out"
    '')
  ];
}
