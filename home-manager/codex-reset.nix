{
  lib,
  pkgs,
  ...
}: let
  python = pkgs.python3.withPackages (p: [p.pygobject3 p.pycairo]);
  alert = pkgs.writeShellApplication {
    name = "codex-reset";
    runtimeInputs = [pkgs.hyprland pkgs.systemd pkgs.mako];
    text = ''
      # Ordinary notification dismissals need no Python or GTK startup.
      if [[ "''${1:-}" == dismiss && ! -S "$XDG_RUNTIME_DIR/codex-reset.sock" ]]; then
        exit 1
      fi
      export GDK_BACKEND=wayland
      export NO_AT_BRIDGE=1
      export GI_TYPELIB_PATH="${lib.makeSearchPath "lib/girepository-1.0" (map lib.getLib [pkgs.glib pkgs.gobject-introspection pkgs.gtk3 pkgs.atk pkgs.pango pkgs.gdk-pixbuf pkgs.harfbuzz pkgs.gtk-layer-shell])}''${GI_TYPELIB_PATH:+:$GI_TYPELIB_PATH}"
      exec ${python}/bin/python3 ${../scripts/codex-reset.py} "$@"
    '';
  };
  timer = "codex-reset.timer";
  session = "codex-reset-session.service";
  control = "${pkgs.systemd}/bin/systemctl --user --no-block";
  resume = "'${control} restart ${timer}'";
in
  lib.mkIf pkgs.stdenv.hostPlatform.isx86_64 {
    home.packages = [alert];

    # Hyprland starts this after importing its Wayland environment. Pausing the
    # timer also stops an in-flight check before it can acknowledge an unseen alert.
    systemd.user.services.codex-reset-session = {
      Unit = {
        Description = "Check for Codex resets while present at the desktop";
        PartOf = ["graphical-session.target"];
        Wants = [timer];
      };
      Service = {
        ExecStart = lib.concatStringsSep " " [
          "${pkgs.swayidle}/bin/swayidle -w"
          "timeout 45 '${control} stop ${timer}' resume ${resume}"
          "before-sleep '${control} stop ${timer}' after-resume ${resume}"
          "lock '${control} stop ${timer}' unlock ${resume}"
        ];
        Restart = "on-failure";
        RestartSec = 5;
      };
    };

    systemd.user.timers.codex-reset = {
      Unit = {
        Description = "Poll Codex Reset on arrival and once a minute";
        BindsTo = [session];
        After = [session];
      };
      Timer = {
        OnActiveSec = "2s";
        OnUnitInactiveSec = "1min";
        AccuracySec = "1s";
      };
    };

    systemd.user.services.codex-reset = {
      Unit = {
        Description = "Notify about new Codex reset announcements and confirmations";
        PartOf = [timer];
      };
      Service = {
        Type = "oneshot";
        ExecStart = "${alert}/bin/codex-reset check";
        TimeoutStartSec = "30s";
        UMask = "0077";
      };
    };
  }
