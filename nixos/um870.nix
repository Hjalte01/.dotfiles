{ pkgs, lib, um870KernelPkgs, handyPackage, ... }:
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
  imports = [ ./um870-studio.nix ];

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
  console.keyMap = "dk";
  users.users.hjalte = {
    uid = 1000;
    extraGroups = [ "networkmanager" ];
    openssh.authorizedKeys.keys = [ (lib.trim (builtins.readFile ./um870-desktop.pub)) ];
  };
  services.openssh.settings.PermitRootLogin = lib.mkForce "no";
  environment.systemPackages = [ pkgs.pciutils pkgs.rsync ];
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
