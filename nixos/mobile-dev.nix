{
  config,
  lib,
  modulesPath,
  pkgs,
  isVpsGuest ? true,
  ...
}: let
  codex = pkgs.callPackage ../pkgs/codex-cli.nix {};
  codexQueue = pkgs.callPackage ../pkgs/codex-queue.nix {};
  gameFactoryGallery = pkgs.callPackage ../pkgs/game-factory-gallery.nix {};
  thesisLearning = pkgs.callPackage ../pkgs/thesis-learning.nix {};
  cookbook = pkgs.callPackage ../pkgs/cookbook.nix {};
  aiConcepts = pkgs.callPackage ../pkgs/ai-concepts.nix {};
  atdlLearning = pkgs.callPackage ../pkgs/atdl-learning.nix {};
  photoCalendar = pkgs.callPackage ../pkgs/photo-calendar.nix {};
  vpsHub = pkgs.callPackage ../pkgs/vps-hub.nix {
    mediaPage = if isVpsGuest then null else ../pkgs/vps-hub-media.html;
    extraApps = lib.optionals (!isVpsGuest) [
      {
        id = "photo-books";
        category = "Personal";
        title = "Folio · Photos";
        description = "Browse family photos and videos, collect trips in books and print them.";
        icon = "/photos/icon.svg";
        route = "/photos/";
        health = "/photos/healthz";
        host = "LPS";
      }
      {
        id = "photo-calendar";
        category = "Personal";
        title = "Photo Calendar";
        description = "Make a printable family calendar with monthly photos, birthdays and events.";
        icon = "/calendar/icon.svg";
        route = "/calendar/";
        health = "/calendar/";
        host = "LPS";
      }
      {
        id = "playtests";
        category = "Roblox";
        title = "Playtest recordings";
        description = "Upload a narrated Roblox playtest to start a fresh Codex implementation on the LPS.";
        icon = "/playtests/icon.svg";
        route = "/playtests/";
        health = "/playtests/healthz";
        host = "LPS";
      }
      {
        id = "media";
        category = "Media";
        title = "Media";
        description = "Open Youtarr, Jellyfin, Radarr, qBittorrent, and Prowlarr.";
        icon = "/youtarr/icon.png";
        route = "/media/";
        health = "/media/";
        host = "LPS";
      }
      {
        id = "downloads";
        category = "Media";
        title = "Downloads";
        description = "Temporary video links you can download directly in VLC.";
        icon = "/icons/downloads.svg";
        route = "/downloads/";
        health = "/downloads/";
        host = "LPS";
      }
    ];
  };
  robloxDesignDashboard = pkgs.callPackage ../pkgs/roblox-design-dashboard.nix {};
  robloxAssetStudio = pkgs.callPackage ../pkgs/roblox-asset-studio.nix {};
  # Use the upstream security release until the pinned nixpkgs catches up.
  tailscaleVersion = "1.104.7";
  tailscalePackage =
    if lib.versionAtLeast pkgs.tailscale.version tailscaleVersion
    then pkgs.tailscale
    else pkgs.stdenvNoCC.mkDerivation {
      pname = "tailscale";
      version = tailscaleVersion;
      src = pkgs.fetchurl {
        url = "https://pkgs.tailscale.com/stable/tailscale_${tailscaleVersion}_amd64.tgz";
        hash = "sha256-5WaT/3SmTyWRt+gZwoBjWhAKrh3fsO8Fj80FK3zY0Ww=";
      };
      nativeBuildInputs = [pkgs.installShellFiles pkgs.makeWrapper];
      dontBuild = true;
      dontStrip = true;
      installPhase = ''
        runHook preInstall

        install -D -m755 -t "$out/bin" tailscale tailscaled
        wrapProgram "$out/bin/tailscaled" \
          --prefix PATH : ${lib.makeBinPath (with pkgs; [getent iproute2 iptables shadow])} \
          --suffix PATH : ${lib.makeBinPath [pkgs.procps]}
        sed -e "s#/usr/sbin/tailscaled#$out/bin/tailscaled#g" -e '/^EnvironmentFile=/d' \
          systemd/tailscaled.service > tailscaled.service
        install -D -m444 tailscaled.service "$out/lib/systemd/system/tailscaled.service"
        installShellCompletion --cmd tailscale \
          --bash <("$out/bin/tailscale" completion bash) \
          --fish <("$out/bin/tailscale" completion fish) \
          --zsh <("$out/bin/tailscale" completion zsh)

        runHook postInstall
      '';
      meta.mainProgram = "tailscale";
    };
  # Read versions from the exact sources activated alongside these routes.
  hubVersions = pkgs.writeText "vps-hub-versions.json" (builtins.toJSON
    ((lib.mapAttrs (_: app: {
      number = app.src.revCount;
      revision = app.src.rev;
    }) ({
      home = vpsHub;
      manga-shelf = vpsHub;
      roblox-studio = robloxDesignDashboard;
      roblox-design = robloxDesignDashboard;
      roblox-assets = robloxAssetStudio;
      codex-queue = codexQueue;
      game-factory = gameFactoryGallery;
      thesis-learning = thesisLearning;
      ai-concepts = aiConcepts;
      atdl-learning = atdlLearning;
      cookbook = cookbook;
    } // lib.optionalAttrs (!isVpsGuest) {
      photo-calendar = photoCalendar;
    })) // { system = { number = 0; revision = config.system.configurationRevision; }; }));
in {
  imports = lib.optional isVpsGuest "${modulesPath}/profiles/qemu-guest.nix" ++ [
    ./obsidian-webdav.nix
    ./manga-shelf.nix
    ./vps-hub-downloads.nix
    ./roblox-design-dashboard.nix
    ./roblox-opportunities.nix
    ./roblox-asset-studio.nix
    ./roblox-map-worker.nix
  ];

  nix.settings = {
    experimental-features = ["nix-command" "flakes"];
    # Reclaim unreferenced store paths before site builds exhaust the VPS disk.
    min-free = 2 * 1024 * 1024 * 1024;
    max-free = 4 * 1024 * 1024 * 1024;
  };
  nixpkgs.config.allowUnfree = true;

  networking.hostName = lib.mkDefault "mobile-dev";
  networking.useDHCP = lib.mkDefault true;

  time.timeZone = "Europe/Copenhagen";
  i18n.defaultLocale = "en_DK.UTF-8";

  boot.loader.grub = lib.mkIf isVpsGuest {
    enable = true;
    efiSupport = true;
    efiInstallAsRemovable = true;
    device = "nodev";
  };

  disko.devices = lib.mkIf isVpsGuest {
    disk.main = {
      type = "disk";
      # Hetzner Cloud usually exposes the boot disk as /dev/sda.
      # Change this before installing if your provider uses another path.
      device = "/dev/sda";
      content = {
        type = "gpt";
        partitions = {
          boot = {
            size = "1M";
            type = "EF02";
          };
          ESP = {
            size = "512M";
            type = "EF00";
            content = {
              type = "filesystem";
              format = "vfat";
              mountpoint = "/boot";
              mountOptions = ["umask=0077"];
            };
          };
          root = {
            size = "100%";
            content = {
              type = "filesystem";
              format = "ext4";
              mountpoint = "/";
            };
          };
        };
      };
    };
  };

  users.users.hjalte = {
    isNormalUser = true;
    description = "Hjalte";
    extraGroups = ["wheel"];
    openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGFobE7CbB7HXxan6i+xkDc6p7m6MZwoRjRA7CBFYsq0 hjalte@bjoernstrup.net"
    ];
  };

  security.sudo.wheelNeedsPassword = false;

  services.openssh = {
    enable = true;
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "prohibit-password";
    };
  };

  services.tailscale = {
    enable = true;
    package = tailscalePackage;
  };
  services.cron.enable = true;

  services.nginx = {
    enable = true;
    recommendedGzipSettings = true;
    recommendedOptimisation = true;
    recommendedProxySettings = true;
    recommendedTlsSettings = true;
    appendHttpConfig = ''
      # Tailscale Serve supplies the verified identity to this loopback-only vhost.
      map $http_tailscale_user_login $roblox_review_owner {
        default 0;
        include /var/lib/roblox-review-hub/[o]wner.map;
      }
      map $http_x_forwarded_proto $vps_hub_forwarded_proto {
        default $http_x_forwarded_proto;
        "" $scheme;
      }
    '';
    virtualHosts."vps-hub" = {
      default = true;
      listen = [
        {
          addr = "127.0.0.1";
          port = 8080;
        }
      ];
      # Add shared navigation to HTML only; app CSP headers remain intact.
      # The script skips nested frames so game embeds do not get extra controls.
      extraConfig = ''
        sub_filter '</body>' '<script defer src="/navigation.js"></script><script defer src="/hub-history.js"></script></body>';
        sub_filter_once on;
      '';
      locations = {
        "= /hub-history.js" = {
          alias = "${../pkgs/hub-history/views.js}";
          extraConfig = ''
            default_type application/javascript;
            add_header Cache-Control "no-cache" always;
          '';
        };
        "= /app-versions.json" = {
          alias = hubVersions;
          extraConfig = ''
            default_type application/json;
            add_header Cache-Control "no-store" always;
          '';
        };
        "= /api/hub-preferences" = {
          proxyPass = "http://unix:/run/vps-hub-preferences/api.sock";
          extraConfig = ''
            proxy_set_header X-Hub-Identity $http_tailscale_user_login;
            proxy_set_header Host $host;
            proxy_set_header Cookie "";
            proxy_set_header Authorization "";
            client_max_body_size 16k;
          '';
        };
        "= /healthz" = {
          return = "200 '{\"status\":\"ok\"}'";
          extraConfig = ''
            default_type application/json;
            add_header Cache-Control "no-store" always;
          '';
        };
        "= /roblox-review" = { return = "308 /roblox-review/"; extraConfig = "absolute_redirect off;"; };
        "^~ /roblox-review/" = {
          proxyPass = if isVpsGuest then "http://100.96.180.98:18765" else "http://127.0.0.1:18765";
          extraConfig = ''
            if ($roblox_review_owner = 0) { return 403; }
            set $roblox_review_auth "";
            include /var/lib/roblox-review-hub/[u]pstream.auth;
            proxy_set_header Authorization $roblox_review_auth;
            proxy_set_header Host $host;
            proxy_set_header Accept-Encoding "";
            proxy_set_header Cookie "";
            proxy_connect_timeout 1s;
            proxy_read_timeout 60s;
            proxy_next_upstream off;
            client_max_body_size 18m;
            proxy_intercept_errors on;
            error_page 502 504 =503 /_roblox_review_offline;
          '';
        };
        "= /_roblox_review_offline" = {
          extraConfig = ''
            internal;
            default_type text/html;
            add_header Cache-Control "no-store" always;
            return 503 '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Roblox Review offline</title><style>:root{color-scheme:light dark;font:100%/1.5 system-ui}main{max-width:32rem;margin:12vh auto;padding:1rem}h1{font-size:1.45rem}a{color:inherit}</style><main><h1>Roblox Review is offline</h1>${if isVpsGuest then "<p>On the main PC, run <code>roblox-review-share on</code>, then refresh this page.</p>" else "<p>The Review service is unavailable. Try again shortly.</p>"}<a href="/">VPS Hub</a></main></html>';
          '';
        };
        "= /roblox-opportunities" = { return = "308 /roblox-opportunities/"; extraConfig = "absolute_redirect off;"; };
        "/roblox-opportunities/" = {
          # This app uses relative URLs; strip the prefix and preserve the Host
          # header so same-origin board edits pass its Origin validation.
          proxyPass = "http://127.0.0.1:8786/";
          extraConfig = ''
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-Host $host;
            proxy_set_header X-Forwarded-Proto $vps_hub_forwarded_proto;
            proxy_set_header Accept-Encoding "";
            client_max_body_size 12m;
            proxy_read_timeout 300s;
            add_header Cache-Control "no-cache" always;
          '';
        };
        "= /roblox" = { return = "308 /roblox/"; extraConfig = "absolute_redirect off;"; };
        "= /roblox/design/boards" = { return = "308 /roblox/design/boards/"; extraConfig = "absolute_redirect off;"; };
        "/roblox/design/boards/" = {
          proxyPass = "http://127.0.0.1:8765";
          proxyWebsockets = true;
          extraConfig = ''
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-Host $host;
            proxy_set_header X-Forwarded-Proto $vps_hub_forwarded_proto;
            proxy_set_header Accept-Encoding "";
            client_max_body_size 18m;
            proxy_read_timeout 300s;
          '';
        };
        "= /roblox/assets" = { return = "308 /roblox/assets/"; extraConfig = "absolute_redirect off;"; };
        "/roblox/assets/" = {
          proxyPass = "http://127.0.0.1:8766";
          extraConfig = ''
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-Host $host;
            proxy_set_header X-Forwarded-Proto $vps_hub_forwarded_proto;
            proxy_set_header Accept-Encoding "";
            client_max_body_size 18m;
          '';
        };
        "/roblox/" = {
          proxyPass = "http://127.0.0.1:8765";
          extraConfig = ''
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-Host $host;
            proxy_set_header X-Forwarded-Proto $vps_hub_forwarded_proto;
            proxy_set_header Accept-Encoding "";
            client_max_body_size 18m;
          '';
        };
        "= /roblox-assets" = { return = "308 /roblox/assets/"; extraConfig = "absolute_redirect off;"; };
        "= /roblox-assets/" = { return = "308 /roblox/assets/"; extraConfig = "absolute_redirect off;"; };
        "/roblox-assets/" = {
          proxyPass = "http://127.0.0.1:8766/roblox/assets/";
          extraConfig = ''
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-Host $host;
            proxy_set_header X-Forwarded-Proto $vps_hub_forwarded_proto;
            proxy_set_header Accept-Encoding "";
            client_max_body_size 18m;
          '';
        };
        "= /roblox-design" = { return = "308 /roblox/design/"; extraConfig = "absolute_redirect off;"; };
        "= /roblox-design/" = { return = "308 /roblox/design/"; extraConfig = "absolute_redirect off;"; };
        "/roblox-design/" = {
          proxyPass = "http://127.0.0.1:8765/roblox/";
          extraConfig = ''
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-Host $host;
            proxy_set_header X-Forwarded-Proto $vps_hub_forwarded_proto;
            proxy_set_header Accept-Encoding "";
            client_max_body_size 18m;
          '';
        };
        "= /codex".return = "308 /codex/";
        "/codex/" = {
          proxyPass = "http://127.0.0.1:8787/";
          extraConfig = ''
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-Host $host;
            proxy_set_header X-Forwarded-Proto $vps_hub_forwarded_proto;
            proxy_set_header X-Forwarded-Prefix /codex;
            # Let sub_filter see uncompressed HTML before nginx gzip runs.
            proxy_set_header Accept-Encoding "";
          '';
        };
        "= /cookbook" = {
          return = "308 /cookbook/";
          extraConfig = "absolute_redirect off;";
        };
        "/cookbook/" = {
          alias = "${cookbook}/share/cookbook/";
          tryFiles = "$uri $uri/ /cookbook/index.html";
          extraConfig = "index index.html;";
        };
        "= /reels" = {
          return = "308 /reels/";
          extraConfig = "absolute_redirect off;";
        };
        "= /reels/" = {
          alias = "/run/nginx-reels/";
          extraConfig = ''
            autoindex on;
            autoindex_exact_size off;
            autoindex_localtime on;
            limit_except GET { deny all; }
          '';
        };
        "/reels/" = {
          alias = "/run/nginx-reels/";
          extraConfig = ''
            disable_symlinks on;
            limit_except GET { deny all; }
            add_header Content-Disposition "attachment";
            add_header X-Content-Type-Options "nosniff" always;
          '';
        };
        # Hide dotfiles and prevent browsing subdirectories of the download folder.
        "~ ^/reels/(?:[.]|.*/)" = {
          return = "404";
        };
        "= /games".return = "308 /games/";
        "/games/" = {
          alias = "${gameFactoryGallery}/share/game-factory-gallery/";
          extraConfig = ''
            index index.html;
          '';
        };
        "= /thesis" = {
          return = "308 /thesis/";
          extraConfig = "absolute_redirect off;";
        };
        "/thesis/" = {
          alias = "${thesisLearning}/share/thesis-learning/";
          tryFiles = "$uri $uri/index.html =404";
          extraConfig = ''
            index index.html;
          '';
        };
        "= /atdl" = {
          return = "308 /atdl/";
          extraConfig = "absolute_redirect off;";
        };
        "/atdl/" = {
          alias = "${atdlLearning}/share/atdl-learning/";
          tryFiles = "$uri $uri/index.html =404";
          extraConfig = ''
            index index.html;
            add_header Cache-Control "no-cache" always;
          '';
        };
        "= /concepts" = {
          return = "308 /concepts/";
          extraConfig = "absolute_redirect off;";
        };
        "/concepts/" = {
          alias = "${aiConcepts}/share/ai-concepts/";
          extraConfig = ''
            index index.html;
          '';
        };
        "= /obsidian".return = "308 /obsidian/";
        "/obsidian/" = {
          proxyPass = "http://127.0.0.1:8686";
          extraConfig = ''
            # Vaults may contain large PDFs and images. Stream both directions
            # instead of buffering entire WebDAV requests on the proxy.
            client_max_body_size 0;
            proxy_request_buffering off;
            proxy_buffering off;
            proxy_read_timeout 1h;
            proxy_send_timeout 1h;
          '';
        };
        "/" = {
          root = "${vpsHub}/share/vps-hub";
          extraConfig = ''add_header Cache-Control "no-cache" always;'';
          tryFiles = "$uri $uri/ =404";
        };
      } // lib.optionalAttrs (!isVpsGuest) {
        "= /calendar" = {
          return = "308 /calendar/";
          extraConfig = "absolute_redirect off;";
        };
        "/calendar/" = {
          alias = "${photoCalendar}/share/photo-calendar/";
          extraConfig = ''
            index index.html;
            add_header Cache-Control "no-cache" always;
            add_header Referrer-Policy "no-referrer" always;
            add_header X-Content-Type-Options "nosniff" always;
          '';
        };
        "= /calendar/import-ics" = {
          proxyPass = "http://127.0.0.1:18742";
          extraConfig = ''
            access_log off;
            client_max_body_size 8k;
            proxy_read_timeout 16s;
            proxy_set_header Cookie "";
            proxy_set_header Authorization "";
            proxy_buffering off;
          '';
        };
      };
    };
  };

  # Only the iCloud import helper needs a process. Personal projects stay
  # in the browser. Serve just the static editor under the Hub prefix.
  systemd.services.photo-calendar-import = lib.mkIf (!isVpsGuest) {
    description = "Import published iCloud feeds for the private Photo Calendar";
    wantedBy = ["multi-user.target"];
    after = ["network.target"];
    serviceConfig = {
      ExecStart = "${pkgs.nodejs_22}/bin/node ${photoCalendar}/lib/photo-calendar/icloud.js";
      DynamicUser = true;
      Restart = "on-failure";
      NoNewPrivileges = true;
      PrivateTmp = true;
      PrivateDevices = true;
      ProtectHome = true;
      ProtectSystem = "strict";
      RestrictAddressFamilies = ["AF_INET" "AF_INET6" "AF_UNIX"];
      MemoryMax = "256M";
    };
  };

  systemd.services.vps-hub-preferences = {
    description = "Private cross-device VPS Hub app preferences";
    wantedBy = ["multi-user.target"];
    before = ["nginx.service"];
    serviceConfig = {
      ExecStart = "${pkgs.python3}/bin/python3 -B ${vpsHub}/lib/vps-hub/preferences.py --manifest ${vpsHub}/share/vps-hub/apps.json --database /var/lib/vps-hub-preferences/layouts.sqlite3 --socket /run/vps-hub-preferences/api.sock";
      DynamicUser = true;
      Group = "nginx";
      StateDirectory = "vps-hub-preferences";
      StateDirectoryMode = "0700";
      RuntimeDirectory = "vps-hub-preferences";
      RuntimeDirectoryMode = "0750";
      UMask = "0077";
      Restart = "on-failure";
      NoNewPrivileges = true;
      ProtectHome = true;
      RestrictAddressFamilies = ["AF_UNIX"];
    };
  };

  # Expose only this folder inside nginx's namespace; ProtectHome stays enabled.
  systemd.services.nginx.serviceConfig.BindReadOnlyPaths = [
    "/home/hjalte/Music/reels:/run/nginx-reels"
  ];
  systemd.tmpfiles.rules = [
    "d /home/hjalte/Music/reels 0755 hjalte users -"
  ];

  networking.firewall = {
    enable = true;
    # Nginx and Codex Queue bind to loopback. Tailscale Serve is the only HTTPS
    # entry point, and no web port is opened on the VPS's public interface.
    trustedInterfaces = ["tailscale0"];
    allowedTCPPorts = [22];
  };

  systemd.services.codex-queue = {
    description = "Tailnet dashboard for unattended Codex tasks";
    wantedBy = ["multi-user.target"];
    after = ["network-online.target" "tailscaled.service"];
    wants = ["network-online.target"];
    path = with pkgs; [
      bash
      bubblewrap
      coreutils
      curl
      findutils
      git
      git-lfs
      gnugrep
      gnused
      jq
      nix
      nodejs_22
      python3
      ripgrep
    ];

    environment = {
      CODEX_HOME = "/home/hjalte/.codex";
      CODEX_QUEUE_CODEX = lib.getExe' codex "codex";
      CODEX_QUEUE_HOST = "127.0.0.1";
      CODEX_QUEUE_PORT = "8787";
      CODEX_QUEUE_REVISION = codexQueue.src.rev;
      CODEX_QUEUE_SESSION_COOKIE_SECURE = "true";
      CODEX_QUEUE_AUTO_GIT_SYNC = "1";
      CODEX_QUEUE_STATE_DIR = "/var/lib/codex-queue";
      CODEX_QUEUE_DEPLOYMENTS = "/etc/codex-queue/deployments.json";
      HOME = "/home/hjalte";
    };

    serviceConfig = {
      Type = "simple";
      User = "hjalte";
      Group = "users";
      ExecStart = lib.getExe codexQueue;
      Restart = "on-failure";
      RestartSec = 5;
      StateDirectory = "codex-queue";
      StateDirectoryMode = "0700";
      WorkingDirectory = "/var/lib/codex-queue";

      # Codex Queue discovers current and future Git worktrees beneath the home
      # directory. Codex's workspace sandbox still restricts each run to the
      # repository selected for that task.
      ProtectSystem = "strict";
      ProtectHome = "read-only";
      ReadWritePaths = [
        "/var/lib/codex-queue"
        "/home/hjalte"
      ];
      PrivateTmp = true;
      PrivateDevices = true;
      NoNewPrivileges = true;
      CapabilityBoundingSet = "";
      RemoveIPC = true;
      ProtectClock = true;
      ProtectControlGroups = true;
      ProtectHostname = true;
      ProtectKernelLogs = true;
      ProtectKernelModules = true;
      ProtectKernelTunables = true;
      ProtectProc = "invisible";
      # Bubblewrap needs NETLINK_ROUTE to configure its sandbox's loopback device.
      RestrictAddressFamilies = ["AF_UNIX" "AF_INET" "AF_INET6" "AF_NETLINK"];
      RestrictNamespaces = false; # Codex's workspace sandbox uses user/mount namespaces.
      RestrictRealtime = true;
      RestrictSUIDSGID = true;
      SystemCallArchitectures = "native";
      LockPersonality = true;
      UMask = "0077";
    };
  };

  environment.etc."codex-queue/deployments.json".source = ./data/queue-deployments.json;

  # Run outside the queue service's sandbox/cgroup: nxb may restart the queue.
  systemd.services.codex-queue-deploy = {
    description = "Apply successful queue changes to live mobile-dev apps";
    after = ["network-online.target"];
    wants = ["network-online.target"];
    restartIfChanged = false;
    stopIfChanged = false;
    path = with pkgs; [bash coreutils git openssh nh nix systemd];
    environment = {
      HOME = "/home/hjalte";
      CODEX_QUEUE_STATE_DIR = "/var/lib/codex-queue";
      CODEX_QUEUE_DEPLOYMENTS = "/etc/codex-queue/deployments.json";
    };
    script = ''
      export PATH=/run/wrappers/bin:$PATH
      exec ${codexQueue}/bin/codex-queue-deploy
    '';
    serviceConfig = {
      Type = "oneshot";
      User = "hjalte";
      Group = "users";
      WorkingDirectory = "/home/hjalte/.dotfiles";
      TimeoutStartSec = "70min";
      UMask = "0077";
    };
  };
  systemd.paths.codex-queue-deploy = {
    wantedBy = ["multi-user.target"];
    pathConfig = {
      PathChanged = "/var/lib/codex-queue/deployment-request";
      Unit = "codex-queue-deploy.service";
    };
  };
  systemd.timers.codex-queue-deploy = {
    wantedBy = ["timers.target"];
    timerConfig = {
      OnBootSec = "15s";
      OnUnitInactiveSec = "10s";
      AccuracySec = "2s";
    };
  };

  systemd.services.tailscale-serve-vps-hub = {
    description = "Persist Tailscale Serve HTTPS forwarding for the VPS Hub";
    after = ["tailscaled.service" "network-online.target" "nginx.service"];
    wants = ["network-online.target"];
    requires = ["tailscaled.service" "nginx.service"];
    path = [pkgs.coreutils config.services.tailscale.package];
    script = ''
      set +e
      timeout 15s tailscale serve --bg --yes --https=443 http://127.0.0.1:8080
      status=$?
      if [[ $status -eq 124 ]]; then
        echo "Tailscale Serve is not enabled yet; the timer will retry."
        exit 0
      fi
      exit "$status"
    '';
    serviceConfig = {
      Type = "oneshot";
    };
  };

  systemd.timers.tailscale-serve-vps-hub = {
    description = "Retry Tailscale Serve setup for the VPS Hub";
    wantedBy = ["timers.target"];
    timerConfig = {
      OnBootSec = "30s";
      OnUnitInactiveSec = "1min";
      Persistent = true;
      Unit = "tailscale-serve-vps-hub.service";
    };
  };

  environment.systemPackages = with pkgs; [
    cacert
    git
    python3
    vim
    codexQueue
    gameFactoryGallery
    vpsHub
  ];

  system.stateVersion = "25.11";
}
