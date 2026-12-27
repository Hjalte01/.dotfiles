{ config, pkgs, ... }:
let
  state = "/var/lib/roblox-sites";
  group = config.services.nginx.group;
  hubRoot = config.services.nginx.virtualHosts."vps-hub".locations."/".root;
  empty = pkgs.writeText "roblox-sites-empty.json" (builtins.toJSON { version = 1; results = []; });
  privateGet = ''
    if ($roblox_review_owner = 0) { return 403; }
    limit_except GET { deny all; }
    add_header Cache-Control "private, no-store" always;
    add_header X-Content-Type-Options nosniff always;
  '';
in {
  systemd.tmpfiles.rules = [
    "d ${state} 2750 hjalte ${group} -"
    "d ${state}/files 2750 hjalte ${group} -"
    "C ${state}/results.json 0640 hjalte ${group} - ${empty}"
  ];

  systemd.services.vps-hub-preferences.environment.ROBLOX_RESULTS_INDEX = "${state}/results.json";

  services.nginx.virtualHosts."vps-hub".locations = {
    "= /roblox-sites" = {
      return = "308 /roblox-sites/";
      extraConfig = "absolute_redirect off;";
    };
    "^~ /roblox-sites/" = {
      root = hubRoot;
      tryFiles = "$uri $uri/ =404";
      extraConfig = privateGet;
    };
    "= /roblox-sites/ratings" = {
      proxyPass = "http://unix:/run/vps-hub-preferences/api.sock";
      extraConfig = ''
        if ($roblox_review_owner = 0) { return 403; }
        limit_except GET POST { deny all; }
        proxy_set_header X-Hub-Identity $http_tailscale_user_login;
        proxy_set_header Host $host;
        proxy_set_header Cookie "";
        proxy_set_header Authorization "";
        client_max_body_size 4k;
      '';
    };
    "= /roblox-sites/results.json" = {
      alias = "${state}/results.json";
      extraConfig = ''
        ${privateGet}
        default_type application/json;
      '';
    };
    "^~ /roblox-sites/files/" = {
      alias = "${state}/files/";
      extraConfig = ''
        ${privateGet}
        if ($uri !~ "^/roblox-sites/files/[0-9a-f]{64}[.](png|jpg|jpeg|webp|gif|mp4|webm|pdf|md|txt)$") { return 404; }
        disable_symlinks on;
        types {
          image/png png;
          image/jpeg jpg jpeg;
          image/webp webp;
          image/gif gif;
          video/mp4 mp4;
          video/webm webm;
          application/pdf pdf;
          text/plain md txt;
        }
        add_header Content-Security-Policy "sandbox; default-src 'none'; frame-ancestors 'none'" always;
      '';
    };
  };
}
