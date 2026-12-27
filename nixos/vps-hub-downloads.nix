{
  lib,
  pkgs,
  isVpsGuest ? true,
  ...
}: let
  directory = "/var/lib/vps-hub-downloads";
  page = pkgs.runCommand "vps-hub-downloads-page" {} ''
    mkdir -p "$out"
    cp ${../pkgs/vps-hub-downloads/index.html} "$out/index.html"
    cp ${../pkgs/vps-hub-downloads/downloads.css} "$out/downloads.css"
    cp ${../pkgs/vps-hub-downloads/downloads.js} "$out/downloads.js"
  '';
  ownerOnly = ''
    # Use the Hub's existing Tailscale owner check for every download endpoint.
    if ($roblox_review_owner = 0) { return 403; }
    limit_except GET { deny all; }
    add_header Cache-Control "private, no-store" always;
    add_header X-Content-Type-Options "nosniff" always;
  '';
  addDownload = pkgs.writeShellApplication {
    name = "hub-download";
    runtimeInputs = [pkgs.coreutils pkgs.diffutils pkgs.util-linux];
    text = ''
      if [[ $# -lt 1 || $# -gt 2 || ! -f $1 ]]; then
        printf 'Usage: hub-download FILE [DISPLAY_FILENAME]\n' >&2
        exit 2
      fi
      source_file=$1
      filename=''${2:-$(basename -- "$source_file")}
      if [[ $filename == .* || $filename == */* || $filename == *[[:cntrl:]]* ]]; then
        printf 'Use a visible filename without slashes or control characters.\n' >&2
        exit 2
      fi

      directory=${directory}
      (
        flock --exclusive 9
        staged_file=$(mktemp "$directory/.incoming.XXXXXXXX")
        trap 'rm -f -- "$staged_file"' EXIT
        install -m 0640 -- "$source_file" "$staged_file"
        destination="$directory/$filename"
        if ! ln -T -- "$staged_file" "$destination" 2>/dev/null; then
          if ! cmp -s -- "$staged_file" "$destination"; then
            printf 'A different file already uses that name on the Hub.\n' >&2
            exit 1
          fi
          touch -- "$destination"
        fi
      ) 9>"$directory/.lock"
      printf 'Available on VPS Hub → Downloads for 24 hours: %s\n' "$filename"
    '';
  };
  expireDownloads = pkgs.writeShellApplication {
    name = "expire-hub-downloads";
    runtimeInputs = [pkgs.findutils pkgs.util-linux];
    text = ''
      directory=${directory}
      (
        flock --exclusive 9
        find "$directory" -mindepth 1 -maxdepth 1 -type f ! -name '.lock' -mmin +1439 -delete
      ) 9>"$directory/.lock"
    '';
  };
in {
  config = lib.mkIf (!isVpsGuest) {
    environment.systemPackages = [addDownload];

    systemd.tmpfiles.rules = [
      "d ${directory} 2750 hjalte nginx -"
    ];
    systemd.services.expire-hub-downloads = {
      description = "Remove expired VPS Hub download copies";
      serviceConfig = {
        Type = "oneshot";
        User = "hjalte";
        Group = "nginx";
        ExecStart = lib.getExe expireDownloads;
        NoNewPrivileges = true;
        ProtectHome = true;
        ProtectSystem = "strict";
        ReadWritePaths = [directory];
      };
    };
    systemd.timers.expire-hub-downloads = {
      wantedBy = ["timers.target"];
      timerConfig = {
        OnCalendar = "*:0/5";
        Persistent = true;
      };
    };

    services.nginx.virtualHosts."vps-hub".locations = {
      "= /downloads" = {
        return = "308 /downloads/";
        extraConfig = "absolute_redirect off;";
      };
      "/downloads/" = {
        alias = "${page}/";
        extraConfig = ownerOnly + "index index.html;";
      };
      "= /downloads/files/" = {
        alias = "${directory}/";
        extraConfig = ownerOnly + ''
          index .no-index;
          autoindex on;
          autoindex_format json;
        '';
      };
      "/downloads/files/" = {
        alias = "${directory}/";
        extraConfig = ownerOnly + ''
          disable_symlinks on from=${directory};
          types {
            video/mp4 mp4;
            video/webm webm;
            video/quicktime mov;
            video/x-matroska mkv;
          }
          default_type application/octet-stream;
          add_header Content-Disposition "attachment";
        '';
      };
      "~ ^/downloads/files/(?:[.]|.*/)" = {
        return = "404";
      };
    };
  };
}
