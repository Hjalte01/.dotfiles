{ config, pkgs, um870MediaPkgs, ... }:

let
  sunshine = um870MediaPkgs.sunshine;
  games = pkgs.callPackage ../pkgs/lps-games.nix {};
  streamUser = "hjalte";
  runtime = "/run/lps-roblox";
  userRuntime = "/run/user/1000";
  saveSession = pkgs.writeShellScript "lps-roblox-session" ''
    set -eu
    printf 'WAYLAND_DISPLAY=%s\nSWAYSOCK=%s\n' "$WAYLAND_DISPLAY" "$SWAYSOCK" > ${runtime}/session.tmp
    if [ -n "''${DISPLAY:-}" ]; then
      printf 'DISPLAY=%s\n' "$DISPLAY" >> ${runtime}/session.tmp
    fi
    mv ${runtime}/session.tmp ${runtime}/session
  '';
  swayConfig = pkgs.writeText "lps-roblox.sway" ''
    xwayland enable
    output HEADLESS-1 resolution 1280x800
    output HEADLESS-1 bg "#10151c" solid_color
    workspace 10 output HEADLESS-1
    workspace 10
    input type:keyboard xkb_layout dk
    default_border none
    for_window [app_id="^org\\.vinegarhq\\.Sober$"] fullscreen enable
    exec ${saveSession}
  '';
  playerService = "${pkgs.systemd}/bin/systemctl --user --no-block";
  apps = pkgs.writeText "lps-roblox-apps.json" (builtins.toJSON {
    env = {};
    apps = [
      {
        name = "Roblox";
        "prep-cmd" = [{
          do = "${playerService} start lps-roblox-player.service";
          undo = "${playerService} stop lps-roblox-player.service";
        }];
      }
      { name = "Desktop"; }
      {
        name = "Games";
        "prep-cmd" = [{
          do = "${playerService} start lps-games.service";
          undo = "${playerService} stop lps-games.service";
        }];
      }
    ];
  });
  sunshineConfig = pkgs.writeText "lps-sunshine.conf" ''
    sunshine_name = LPS Roblox
    system_tray = disabled
    capture = wlr
    encoder = vaapi
    adapter_name = /dev/dri/renderD128
    output_name = 0
    audio_sink = lps_roblox
    upnp = disabled
    origin_web_ui_allowed = pc
    lan_encryption_mode = 1
    wan_encryption_mode = 2
    file_apps = ${apps}
    log_path = /home/${streamUser}/.config/lps-sunshine/sunshine.log
    file_state = /home/${streamUser}/.config/lps-sunshine/sunshine_state.json
    credentials_file = /home/${streamUser}/.config/lps-sunshine/sunshine_credentials.json
    pkey = /home/${streamUser}/.config/lps-sunshine/cakey.pem
    cert = /home/${streamUser}/.config/lps-sunshine/cacert.pem
  '';
  sessionEnvironment = {
    HOME = "/home/${streamUser}";
    XDG_RUNTIME_DIR = userRuntime;
    DBUS_SESSION_BUS_ADDRESS = "unix:path=${userRuntime}/bus";
    XDG_SESSION_TYPE = "wayland";
    XDG_CURRENT_DESKTOP = "sway";
    XDG_DATA_DIRS = "/run/current-system/sw/share:/etc/profiles/per-user/${streamUser}/share";
  };
in {
  environment.systemPackages = [ games pkgs.steam-run ];

  services.flatpak.enable = true;

  services.seatd.enable = true;
  systemd.services.seatd.environment.SEATD_VTBOUND = "0";

  services.udev.extraRules = ''
    SUBSYSTEM=="misc", KERNEL=="uinput", OWNER="${streamUser}", MODE="0600", OPTIONS+="static_node=uinput"
    SUBSYSTEM=="misc", KERNEL=="uhid", OWNER="${streamUser}", MODE="0600", OPTIONS+="static_node=uhid"
    SUBSYSTEM=="input", KERNEL=="event[0-9]*|js[0-9]*", ENV{ID_INPUT_JOYSTICK}=="1", ATTRS{name}=="Sunshine (libvirtualhid) *", OWNER="${streamUser}", MODE="0600"
  '';
  boot.kernelModules = [ "uinput" "uhid" ];

  systemd.services.lps-roblox-install = {
    description = "Install Sober from Flathub for the LPS streaming user";
    after = [ "network-online.target" "user@1000.service" ];
    wants = [ "network-online.target" ];
    requires = [ "user@1000.service" ];
    environment = sessionEnvironment;
    path = [ pkgs.flatpak ];
    script = ''
      if ! flatpak info --user org.vinegarhq.Sober >/dev/null 2>&1; then
        flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
        flatpak install --user --noninteractive --assumeyes flathub org.vinegarhq.Sober
      fi
      flatpak override --user --device=input org.vinegarhq.Sober
    '';
    serviceConfig = {
      User = streamUser;
      Type = "oneshot";
      RemainAfterExit = true;
      TimeoutStartSec = "12min";
    };
  };

  systemd.services.lps-roblox-desktop = {
    description = "Private virtual desktop for Roblox Player";
    after = [ "user@1000.service" "seatd.service" ];
    requires = [ "user@1000.service" "seatd.service" ];
    partOf = [ "lps-roblox-stream.service" ];
    environment = sessionEnvironment // {
      WLR_BACKENDS = "headless,libinput";
      WLR_LIBINPUT_NO_DEVICES = "1";
      WLR_RENDER_DRM_DEVICE = "/dev/dri/renderD128";
      LIBSEAT_BACKEND = "seatd";
    };
    path = with pkgs; [ bashInteractive swaybg pulseaudio systemd ];
    preStart = ''
      # The render node can appear after user@1000 starts on cold boot.
      # Without it Sway and all its game clients fall back to software.
      for _ in {1..80}; do
        if [ -w "$WLR_RENDER_DRM_DEVICE" ]; then break; fi
        sleep 0.25
      done
      for _ in {1..20}; do
        if [ -S "$XDG_RUNTIME_DIR/pulse/native" ]; then break; fi
        sleep 0.25
      done
      pactl load-module module-null-sink sink_name=lps_roblox sink_properties=device.description=LPS-Roblox > ${runtime}/pulse-module
    '';
    script = ''
      exec /run/current-system/sw/bin/sway --config ${swayConfig}
    '';
    postStop = ''
      systemctl --user --no-block stop lps-roblox-player.service lps-games.service || true
      if [ -s ${runtime}/pulse-module ]; then
        pactl unload-module "$(cat ${runtime}/pulse-module)" || true
      fi
    '';
    serviceConfig = {
      User = streamUser;
      SupplementaryGroups = [ config.services.seatd.group ];
      RuntimeDirectory = "lps-roblox";
      RuntimeDirectoryMode = "0700";
      UMask = "0077";
    };
  };

  systemd.user.services.lps-roblox-player = {
    description = "Roblox Player on the LPS virtual display";
    environment = sessionEnvironment // { PULSE_SINK = "lps_roblox"; };
    path = [ pkgs.flatpak pkgs.xdg-utils pkgs.firefox ];
    script = ''
      exec flatpak run --user --socket=wayland --die-with-parent --instance-id-fd=3 org.vinegarhq.Sober \
        3>"$RUNTIME_DIRECTORY/instance"
    '';
    postStop = ''
      # Flatpak starts the game in a separate user scope.
      instance=$(cat "$RUNTIME_DIRECTORY/instance" 2>/dev/null || true)
      if [[ "$instance" =~ ^[0-9]+$ ]]; then
        flatpak kill "$instance" || true
      fi
    '';
    serviceConfig = {
      EnvironmentFile = "${runtime}/session";
      RuntimeDirectory = "lps-roblox-player";
      RuntimeDirectoryMode = "0700";
      UMask = "0077";
    };
  };

  systemd.user.services.lps-games = {
    description = "Game library on the private Moonlight desktop";
    environment = sessionEnvironment // {
      PULSE_SINK = "lps_roblox";
      SDL_AUDIODRIVER = "pulseaudio";
      SDL_AUDIO_DRIVER = "pulseaudio";
      SDL_VIDEODRIVER = "wayland,x11";
      SDL_VIDEO_DRIVER = "wayland,x11";
    };
    path = with pkgs; [ bash coreutils pulseaudio python3 steam-run ];
    script = ''
      /run/current-system/sw/bin/swaymsg workspace 11
      export PATH="$PATH:/run/current-system/sw/bin:/etc/profiles/per-user/${streamUser}/bin"
      exec ${games}/bin/lps-games library
    '';
    postStop = ''
      /run/current-system/sw/bin/swaymsg workspace 10 || true
    '';
    serviceConfig = {
      EnvironmentFile = "${runtime}/session";
      UMask = "0077";
      NoNewPrivileges = true;
      TimeoutStopSec = "10s";
    };
  };

  systemd.services.lps-roblox-stream = {
    description = "Private Moonlight streaming for LPS Roblox";
    wantedBy = [ "multi-user.target" ];
    after = [ "lps-roblox-desktop.service" "tailscaled.service" ];
    wants = [ "tailscaled.service" "lps-roblox-install.service" ];
    bindsTo = [ "lps-roblox-desktop.service" ];
    environment = sessionEnvironment // {
      LIBVA_DRIVER_NAME = "radeonsi";
      XDG_CONFIG_HOME = "/home/${streamUser}/.config/lps-sunshine";
    };
    path = [ pkgs.systemd ];
    script = ''
      for _ in {1..40}; do
        if [ -s ${runtime}/session ]; then
          set -a
          . ${runtime}/session
          set +a
          if [ -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ]; then
            exec ${sunshine}/bin/sunshine ${sunshineConfig}
          fi
        fi
        sleep 0.25
      done
      echo "The Roblox desktop did not publish its Wayland socket" >&2
      exit 1
    '';
    preStart = ''
      mkdir -m 0700 -p "$XDG_CONFIG_HOME"
    '';
    serviceConfig = {
      User = streamUser;
      UMask = "0077";
      Restart = "on-failure";
      RestartSec = "3s";
      IPAddressDeny = "any";
      # Only the owner's iPad, iPhone, and main PC may access Sunshine.
      IPAddressAllow = [ "localhost" "100.64.239.73/32" "100.84.143.14/32" "100.96.180.98/32" ];
    };
  };
}
