{ config, pkgs, lib, um870KernelPkgs, um870MediaPkgs, handyPackage, openCodeApi, ... }:
let
  owner = "hjalte";
  home = "/home/${owner}";
  reviewRepo = "${home}/Documents/other/side_projects/roblox_gamemodes";
  reviewState = "${home}/.local/state/roblox-design-dashboard";
  codex = pkgs.callPackage ../pkgs/codex-cli.nix {};
  reviewDesktop = pkgs.writeShellScript "run-roblox-review-worker" ''
    set -eu
    ${pkgs.systemd}/bin/systemctl --user start studio-desktop.service
    session="$XDG_RUNTIME_DIR/studio-desktop/review-session"
    for i in {1..30}; do
      test -s "$session" && break
      sleep 1
    done
    mapfile -t desktop < "$session"
    export HYPRLAND_INSTANCE_SIGNATURE="''${desktop[0]}"
    export WAYLAND_DISPLAY="''${desktop[1]}"
    export DISPLAY="''${desktop[2]}"
    ${pkgs.hyprland}/bin/hyprctl -j monitors > /dev/null
    exec ${pkgs.python3}/bin/python3 -B ${reviewRepo}/website/review_worker.py \
      --repo ${reviewRepo} --state ${reviewState} --run "$@"
  '';
  dictation = pkgs.callPackage ../pkgs/dictation.nix {};
  dictationLive = pkgs.callPackage ../pkgs/dictation-live.nix {
    inherit dictation;
    handy = handyPackage;
    model = pkgs.fetchurl {
      url = "https://huggingface.co/handy-computer/parakeet-ultra-gguf/resolve/39eeb55181f0d354fd934f06e92fd8d5037fed8e/parakeet-ultra-Q8_0.gguf";
      hash = "sha256-AHpZdh6SWHefGJ3zlrUNErg7tbeeZt9LlVwjDS8qClk=";
    };
  };
  reviewWorker = {
    description = "On-demand Roblox Review prompt worker";
    after = [ "roblox-review-coordinator.service" "user@1000.service" ];
    wants = [ "roblox-review-coordinator.service" "user@1000.service" ];
    path = [ codex um870KernelPkgs.vinegar ] ++ (with pkgs; [ bash binutils blender bubblewrap ffmpeg gamescope gcc git hyprland nix openssh procps pulseaudio rsync util-linux wine64 xauth xdotool ]);
    environment = {
      HOME = home;
      XDG_RUNTIME_DIR = "/run/user/1000";
      DBUS_SESSION_BUS_ADDRESS = "unix:path=/run/user/1000/bus";
      XDG_DATA_DIRS = "/run/current-system/sw/share";
    };
    serviceConfig = {
      User = owner;
      Group = "users";
      WorkingDirectory = reviewRepo;
      ExecStartPre = "${codex}/bin/codex app-server daemon start";
      ExecStart = "${reviewDesktop}";
      UMask = "0077";
    };
  };
  reviewService = port: extraArgs: {
    after = [ "network.target" ];
    wantedBy = [ "multi-user.target" ];
    unitConfig.ConditionPathExists = "${reviewRepo}/website/app.py";
    path = [ pkgs.ffmpeg pkgs.git dictationLive ];
    environment.HOME = home;
    serviceConfig = {
      User = owner;
      Group = "users";
      WorkingDirectory = reviewRepo;
      ExecStart = lib.escapeShellArgs ([
        "${pkgs.python3}/bin/python3" "-B" "${reviewRepo}/website/app.py"
        "--host" "127.0.0.1" "--port" (toString port)
        "--repo" reviewRepo "--state" reviewState
      ] ++ extraArgs);
      Restart = "on-failure";
      RestartSec = 5;
      UMask = "0077";
    };
  };
in {
  imports = [ ./photo-books.nix ./um870-studio.nix ./um870-roblox.nix ./um870-youtarr.nix ./um870-torrents.nix ./roblox-sites.nix
    (import ./roblox-playtests.nix { inherit codex dictationLive; })
  ];

  boot = {
    kernelPackages = um870KernelPkgs.linuxPackages_latest;
    initrd.availableKernelModules = [ "nvme" "xhci_pci" "uas" "usb_storage" ];
    loader.systemd-boot.enable = true;
    loader.efi.canTouchEfiVariables = true;
    supportedFilesystems.zfs = false;
  };
  fileSystems = {
    "/" = { device = "/dev/disk/by-label/UM870ROOT"; fsType = "ext4"; };
    "/boot" = { device = "/dev/disk/by-label/UM870BOOT"; fsType = "vfat"; options = [ "umask=0077" ]; };
  };
  hardware.firmware = [ um870KernelPkgs.linux-firmware ];
  hardware.cpu.amd.updateMicrocode = true;
  networking.hostName = "um870";
  networking.networkmanager.enable = true;
  networking.networkmanager.wifi.powersave = false;

  # The MT7902 can stall on 5 GHz despite a strong signal. Keep the saved
  # profile dual-band and roam only after repeated stalls to the local router.
  systemd.services.um870-wifi = {
    description = "Check UM870 home Wi-Fi latency and select a responsive band";
    after = [ "NetworkManager.service" ];
    unitConfig.ConditionPathExists = "/sys/class/net/wlp3s0";
    path = [ config.networking.networkmanager.package pkgs.iproute2 pkgs.iputils pkgs.systemd ];
    environment.LC_ALL = "C";
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${pkgs.python3}/bin/python3 -I ${./um870-wifi.py}";
      TimeoutStartSec = "90s";
      RuntimeDirectory = "um870-wifi";
      RuntimeDirectoryPreserve = "yes";
      RuntimeDirectoryMode = "0700";
      ProtectHome = true;
      ProtectSystem = "strict";
      NoNewPrivileges = true;
      CapabilityBoundingSet = [ "CAP_NET_RAW" ];
    };
  };
  systemd.timers.um870-wifi = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnBootSec = "45s";
      OnUnitInactiveSec = "30s";
      AccuracySec = "2s";
    };
  };
  console.keyMap = "dk";
  users.users.hjalte = {
    uid = 1000;
    extraGroups = [ "networkmanager" ];
    openssh.authorizedKeys.keys = [ (lib.trim (builtins.readFile ./um870-desktop.pub)) ];
  };
  services.openssh.settings.PermitRootLogin = lib.mkForce "no";
  environment.systemPackages = [ pkgs.pciutils pkgs.rsync ];

  services.jellyfin = {
    enable = true;
    package = um870MediaPkgs.jellyfin;
    transcoding.enableHardwareEncoding = true;
    openFirewall = false;
    hardwareAcceleration = {
      enable = true;
      type = "vaapi";
      device = "/dev/dri/renderD128";
    };
  };
  systemd.services.jellyfin = {
    environment.LIBVA_DRIVER_NAME = "radeonsi";
    preStart = lib.mkAfter ''
      if [ ! -e "${config.services.jellyfin.configDir}/network.xml" ]; then
        install -m 0600 ${pkgs.writeText "jellyfin-network.xml" ''
          <NetworkConfiguration>
            <LocalNetworkAddresses><string>127.0.0.1</string></LocalNetworkAddresses>
            <KnownProxies><string>127.0.0.1</string></KnownProxies>
            <EnableIPv4>true</EnableIPv4>
            <EnableIPv6>false</EnableIPv6>
            <AutoDiscovery>false</AutoDiscovery>
            <EnableUPnP>false</EnableUPnP>
          </NetworkConfiguration>
        ''} "${config.services.jellyfin.configDir}/network.xml"
      fi
    '';
    serviceConfig.SupplementaryGroups = [ "render" ];
  };
  hardware.graphics.enable = true;

  systemd.services.tailscale-serve-jellyfin = {
    description = "Serve Jellyfin over tailnet HTTPS";
    wantedBy = [ "multi-user.target" ];
    after = [ "tailscaled.service" "jellyfin.service" ];
    wants = [ "tailscaled.service" "jellyfin.service" ];
    unitConfig.ConditionPathExists = "${config.services.jellyfin.dataDir}/.setup-complete";
    path = [ config.services.tailscale.package ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      TimeoutStartSec = "20s";
      Restart = "on-failure";
      RestartSec = "15s";
    };
    script = ''
      tailscale serve --bg --yes --https=8443 http://127.0.0.1:8096
    '';
    preStop = ''
      tailscale serve --https=8443 off
    '';
  };

  systemd.tmpfiles.rules = [
    "d /srv/media 2750 hjalte jellyfin -"
    "d /srv/media/movies 2750 hjalte jellyfin -"
    "d /srv/media/lectures 2750 hjalte jellyfin -"
    "d /srv/media/music 2750 hjalte jellyfin -"
    "d /srv/media/podcasts 2750 hjalte jellyfin -"
  ];
  services.samba = {
    enable = true;
    openFirewall = false;
    nmbd.enable = false;
    settings = {
      global = {
        "disable netbios" = "yes";
        "smb ports" = "445";
        "hosts allow" = "127.0.0.1 ::1 100.64.0.0/10 fd7a:115c:a1e0::/48";
      };
      Media = {
        path = "/srv/media";
        "valid users" = "hjalte";
        "guest ok" = "no";
        "read only" = "no";
        "force group" = "jellyfin";
        "create mask" = "0640";
        "force create mode" = "0640";
        "directory mask" = "0750";
        "force directory mode" = "0750";
      };
    };
  };

  # Queue workers have a separate PATH from the user's login shell.
  home-manager.extraSpecialArgs = { inherit openCodeApi; };
  systemd.services.codex-queue.path = [ openCodeApi ];

  # The deployment-request watcher handles new work immediately.
  systemd.timers.codex-queue-deploy.timerConfig.OnUnitInactiveSec = lib.mkForce "60s";

  # The old VPS owns scheduled work until its final data snapshot is installed.
  systemd.services.codex-queue.unitConfig.ConditionPathExists = "/var/lib/um870-migration/ready";
  systemd.services.codex-queue-deploy.unitConfig.ConditionPathExists = "/var/lib/um870-migration/ready";
  systemd.services.roblox-design-worker.unitConfig.ConditionPathExists = "/var/lib/um870-migration/ready";
  systemd.services.roblox-asset-worker.unitConfig.ConditionPathExists = "/var/lib/um870-migration/ready";
  systemd.services.roblox-map-worker.unitConfig.ConditionPathExists = "/var/lib/um870-migration/ready";
  systemd.services.cron.unitConfig.ConditionPathExists = "/var/lib/um870-migration/ready";

  systemd.services.roblox-review-coordinator = reviewService 18766 [] // {
    description = "Roblox Review coordinator on the UM870";
  };
  systemd.services.roblox-review-worker = reviewWorker;
  systemd.services."roblox-review-run@" = lib.recursiveUpdate reviewWorker {
    description = "Run one Roblox Review job on the UM870";
    serviceConfig.ExecStart = "${reviewDesktop} --once --job-id %i";
  };

  systemd.services.roblox-review-monitor = lib.recursiveUpdate reviewWorker {
    description = "Run the enabled Roblox Review queue monitor on the UM870";
    serviceConfig = {
      ExecCondition = lib.escapeShellArgs [
        "${pkgs.util-linux}/bin/flock" "-n" "${reviewState}/review/worker.lock"
        "${pkgs.python3}/bin/python3" "-B" "${reviewRepo}/website/review_worker.py"
        "--repo" reviewRepo "--state" reviewState "--monitor-enabled"
      ];
      ExecStart = "${reviewDesktop} --monitor";
    };
  };
  systemd.timers.roblox-review-monitor = {
    description = "Start the Roblox Review monitor when requested from the board";
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnBootSec = "15s";
      OnCalendar = "*-*-* *:*:00,30";
      AccuracySec = "1s";
    };
  };

  systemd.services.roblox-review-share = lib.recursiveUpdate (reviewService 18765 [ "--review-only" ]) {
    description = "Authenticated Roblox Review listener for the private Hub";
    after = [ "network.target" "roblox-review-coordinator.service" ];
    wants = [ "roblox-review-coordinator.service" ];
    environment.DASHBOARD_ALLOWED_HOSTS = "mobile-dev.tail55f864.ts.net";
    serviceConfig.EnvironmentFile = "${home}/.config/roblox-review/hub.env";
  };
}
