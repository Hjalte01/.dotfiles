{ config, pkgs, ... }:
let
  stateDir = "/var/lib/lps-youtarr";
  libraryDir = "/srv/media/youtube/Youtarr";
  audioDir = "/srv/media/youtube-audio";
  composeFile = pkgs.writeText "lps-youtarr-compose.json" (builtins.toJSON {
    services.db = {
      image = "mariadb:10.11@sha256:aed943ea1f5904cc600bc1459fb25fe09b1a4cf76b6c1ef9a65af57a8b9f1738";
      restart = "unless-stopped";
      command = [ "--character-set-server=utf8mb4" "--collation-server=utf8mb4_unicode_ci" ];
      environment = {
        MARIADB_DATABASE = "youtarr";
        MARIADB_USER = "youtarr";
        MARIADB_PASSWORD = "\${DB_PASSWORD:?required}";
        MARIADB_ROOT_PASSWORD = "\${DB_ROOT_PASSWORD:?required}";
      };
      volumes = [ "database:/var/lib/mysql" ];
      networks = [ "database" ];
      healthcheck = {
        test = [ "CMD" "healthcheck.sh" "--connect" "--innodb_initialized" ];
        interval = "5s";
        timeout = "4s";
        retries = 24;
        start_period = "15s";
      };
    };
    services.youtarr = {
      image = "dialmaster/youtarr:v1.97.2@sha256:6467cdd6cfb186a539d2c103bc3c0ab7001550af99319dbca904af2cab5954c5";
      restart = "unless-stopped";
      user = "1000:\${YOUTARR_GID:?required}";
      entrypoint = [ "/bin/sh" "-c" "umask 027; exec /usr/local/bin/docker-entrypoint.sh" ];
      depends_on.db.condition = "service_healthy";
      environment = {
        AUTH_ENABLED = "false";
        EXTERNAL_API_ENABLED = "false";
        DB_HOST = "db";
        DB_NAME = "youtarr";
        DB_PORT = "3306";
        DB_USER = "youtarr";
        DB_PASSWORD = "\${DB_PASSWORD:?required}";
        TZ = "Europe/Copenhagen";
        YOUTUBE_OUTPUT_DIR = libraryDir;
      };
      volumes = [
        "${libraryDir}:/usr/src/app/data"
        "${stateDir}/config:/app/config"
        "${stateDir}/jobs:/app/jobs"
        "${stateDir}/images:/app/server/images"
      ];
      networks = [ "default" "database" ];
      ports = [ "127.0.0.1:3087:3011" ];
      security_opt = [ "no-new-privileges:true" ];
      cap_drop = [ "ALL" ];
    };
    networks.database.internal = true;
    volumes.database = {};
  });
  compose = "${pkgs.docker-compose}/bin/docker-compose --project-name lps-youtarr --env-file ${stateDir}/compose.env --file ${composeFile}";
in
{
  systemd.tmpfiles.rules = [
    "d /srv/media/youtube 2750 hjalte jellyfin -"
    "d ${libraryDir} 2750 hjalte jellyfin -"
    "d ${audioDir} 2750 hjalte jellyfin -"
    "d ${stateDir} 0700 root root -"
    "d ${stateDir}/config 0750 hjalte jellyfin -"
    "d ${stateDir}/jobs 0750 hjalte jellyfin -"
    "d ${stateDir}/images 0750 hjalte jellyfin -"
  ];

  systemd.services.lps-youtarr = {
    description = "Youtarr YouTube downloader for Jellyfin";
    wantedBy = [ "multi-user.target" ];
    after = [ "docker.service" "systemd-tmpfiles-setup.service" "network-online.target" ];
    requires = [ "docker.service" ];
    wants = [ "network-online.target" ];
    path = [ pkgs.coreutils pkgs.getent pkgs.openssl ];
    preStart = ''
      if [ ! -s ${stateDir}/compose.env ]; then
        umask 077
        secrets=$(mktemp ${stateDir}/compose.env.XXXXXX)
        trap 'rm -f "$secrets"' EXIT
        db_password=$(openssl rand -hex 32)
        db_root_password=$(openssl rand -hex 32)
        printf 'DB_PASSWORD=%s\nDB_ROOT_PASSWORD=%s\n' "$db_password" "$db_root_password" > "$secrets"
        mv "$secrets" ${stateDir}/compose.env
      fi
    '';
    script = ''
      export YOUTARR_GID="$(getent group jellyfin | cut -d: -f3)"
      exec ${compose} up -d --wait --wait-timeout 150
    '';
    preStop = ''
      export YOUTARR_GID="$(getent group jellyfin | cut -d: -f3)"
      ${compose} stop
    '';
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      TimeoutStartSec = "5min";
      Restart = "on-failure";
      RestartSec = "15s";
    };
  };

  systemd.services.lps-youtarr-audio = {
    description = "Publish Youtarr MP3s to the Jellyfin music library";
    after = [ "systemd-tmpfiles-setup.service" ];
    serviceConfig = {
      Type = "oneshot";
      User = "hjalte";
      Group = "jellyfin";
      UMask = "0027";
      ProtectHome = true;
      NoNewPrivileges = true;
      ExecStart = "${pkgs.python3}/bin/python3 ${./um870-youtarr-audio.py} ${libraryDir} ${audioDir}";
    };
  };
  systemd.timers.lps-youtarr-audio = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnBootSec = "15s";
      OnUnitActiveSec = "30s";
      AccuracySec = "5s";
    };
  };

  services.nginx.appendHttpConfig = ''
    map $http_origin $lps_youtarr_origin_allowed {
      default 0;
      "" 1;
      "https://mobile-dev.tail55f864.ts.net:9443" 1;
    }
  '';
  services.nginx.virtualHosts."vps-hub".locations."= /youtarr/icon.png".proxyPass =
    "http://127.0.0.1:3087/logo192.png";
  services.nginx.virtualHosts."lps-youtarr" = {
    listen = [{ addr = "127.0.0.1"; port = 3086; }];
    locations."/" = {
      proxyPass = "http://127.0.0.1:3087";
      proxyWebsockets = true;
      recommendedProxySettings = false;
      extraConfig = ''
        # Use the same verified Tailscale owner as the private Hub.
        if ($roblox_review_owner = 0) { return 403; }
        if ($lps_youtarr_origin_allowed = 0) { return 403; }

        proxy_set_header Host mobile-dev.tail55f864.ts.net:9443;
        proxy_set_header X-Forwarded-Host mobile-dev.tail55f864.ts.net:9443;
        proxy_set_header X-Forwarded-Proto https;
        proxy_read_timeout 180s;
      '';
    };
  };

  systemd.services.tailscale-serve-youtarr = {
    description = "Serve Youtarr to the LPS owner over tailnet HTTPS";
    wantedBy = [ "multi-user.target" ];
    after = [ "tailscaled.service" "nginx.service" ];
    requires = [ "tailscaled.service" "nginx.service" ];
    path = [ config.services.tailscale.package ];
    script = "tailscale serve --bg --yes --https=9443 http://127.0.0.1:3086";
    preStop = "tailscale serve --https=9443 off";
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      TimeoutStartSec = "20s";
      Restart = "on-failure";
      RestartSec = "15s";
    };
  };
}
