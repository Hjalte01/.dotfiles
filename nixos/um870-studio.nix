{ pkgs, um870KernelPkgs, ... }:

let
  vinegar = um870KernelPkgs.vinegar;
  # Aquamarine 0.11 requests xdg-shell v6 even from a host advertising v5.
  reviewHyprland = pkgs.hyprland.override {
    aquamarine = pkgs.aquamarine.overrideAttrs (old: {
      postPatch = (old.postPatch or "") + ''
        substituteInPlace src/backend/Wayland.cpp \
          --replace-fail '&xdg_wm_base_interface, 6)' '&xdg_wm_base_interface, std::min(version, 6u))'
      '';
    });
  };
  studioProfile = pkgs.writeShellScript "studio-review-profile" ''
    set -eu
    umask 077
    profile="$HOME/.local/state/codex/roblox-gamemodes/runtimes/um870-review/agent"
    if [ "$1" = second ]; then
      profile="$HOME/.local/state/codex/roblox-gamemodes/runtimes/um870-review-second/agent"
    fi
    export XDG_DATA_HOME="$profile/data"
    export XDG_CONFIG_HOME="$profile/config"
    export XDG_CACHE_HOME="$profile/cache"
    mkdir -p "$XDG_DATA_HOME" "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME"
    ${pkgs.xdg-utils}/bin/xdg-mime default firefox.desktop x-scheme-handler/http x-scheme-handler/https
    ${pkgs.xdg-utils}/bin/xdg-mime default org.vinegarhq.Vinegar.desktop x-scheme-handler/roblox-studio-auth x-scheme-handler/roblox-studio
    exec ${pkgs.util-linux}/bin/flock -n --close "$profile/studio.lock" ${vinegar}/bin/vinegar
  '';
  launchReviewDesktop = pkgs.writeShellScript "launch-review-desktop" ''
    set -eu
    ${reviewHyprland}/bin/Hyprland --config /etc/studio-review.hypr.conf &
    compositor=$!
    for i in {1..20}; do
      instance=$(${reviewHyprland}/bin/hyprctl instances -j | ${pkgs.jq}/bin/jq -r --argjson pid "$compositor" '.[] | select(.pid == $pid) | .instance' 2>/dev/null || true)
      if [ -n "$instance" ] && ${reviewHyprland}/bin/hyprctl -i "$instance" output create headless idle | grep -qx ok; then
        break
      fi
      sleep 1
    done
    wait "$compositor"
  '';
  recordReviewDesktop = pkgs.writeShellScript "record-review-desktop" ''
    set -e
    umask 077
    ${reviewHyprland}/bin/hyprctl dispatch workspace name:10
    file="$XDG_RUNTIME_DIR/studio-desktop/review-session"
    printf '%s\n' "$HYPRLAND_INSTANCE_SIGNATURE" "$WAYLAND_DISPLAY" "$DISPLAY" > "$file.tmp"
    ${pkgs.coreutils}/bin/mv "$file.tmp" "$file"
  '';
in {
  boot.kernelModules = [ "ntsync" ];
  hardware.graphics = {
    enable = true;
    enable32Bit = true;
  };

  programs.sway = {
    enable = true;
    extraPackages = [ ];
  };
  services.pipewire = {
    enable = true;
    pulse.enable = true;
    extraConfig.pipewire-pulse."90-um870-headless-audio"."pulse.cmd" = [
      {
        cmd = "load-module";
        args = "module-null-sink sink_name=um870_headless_default sink_properties=device.description=UM870_Headless_Audio";
        flags = [ ];
      }
    ];
  };
  environment.systemPackages = [ vinegar ] ++ (with pkgs; [ blender firefox foot gamescope grim reviewHyprland pulseaudio vulkan-tools xauth xdotool ]);

  environment.etc."studio-desktop.sway".text = ''
    xwayland enable
    output HEADLESS-1 resolution 1600x900
    input type:keyboard xkb_layout dk
    bindsym Mod4+Return exec ${pkgs.foot}/bin/foot
    bindsym Mod4+s exec ${studioProfile} main
    bindsym Mod4+Shift+s exec ${studioProfile} second
    bindsym Mod4+b exec ${pkgs.blender}/bin/blender
    exec ${pkgs.wayvnc}/bin/wayvnc 127.0.0.1 5901
    exec ${launchReviewDesktop}
  '';

  environment.etc."studio-review.hypr.conf".text = ''
    env = PATH,/run/current-system/sw/bin:/etc/profiles/per-user/hjalte/bin
    monitor = , preferred, auto, 1
    monitor = idle, 1920x1080@60, 1600x0, 1
    workspace = name:10, monitor:idle, default:true, persistent:true
    misc {
      disable_hyprland_logo = true
      disable_splash_rendering = true
    }
    exec-once = ${recordReviewDesktop}
  '';

  systemd.user.services.studio-desktop = {
    description = "On-demand private desktop for Roblox Studio";
    path = [ vinegar ] ++ (with pkgs; [ bash blender firefox foot gamescope reviewHyprland pulseaudio util-linux xauth xdg-utils xdotool ]);
    environment = {
      BROWSER = "${pkgs.firefox}/bin/firefox";
      XDG_CURRENT_DESKTOP = "sway";
      WLR_BACKENDS = "headless";
      WLR_RENDER_DRM_DEVICE = "/dev/dri/renderD128";
      XDG_DATA_DIRS = "/run/current-system/sw/share:/etc/profiles/per-user/hjalte/share";
    };
    serviceConfig = {
      ExecStart = "${pkgs.dbus}/bin/dbus-run-session --dbus-daemon=${pkgs.dbus}/bin/dbus-daemon -- /run/current-system/sw/bin/sway --config /etc/studio-desktop.sway";
      RuntimeDirectory = "studio-desktop";
    };
  };
}
