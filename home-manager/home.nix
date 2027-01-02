{
  config,
  lib,
  pkgs,
  ...
}: let
  # ⚠️ THE MASTER SWITCH ⚠️
  devMode = false;

  # Helper function to automatically pick the right link type
  makeLink = stringPath: nixPath:
    if devMode
    then config.lib.file.mkOutOfStoreSymlink "${config.home.homeDirectory}/.dotfiles/${stringPath}"
    else nixPath;

  steamRunLibraryPath = pkgs.lib.makeLibraryPath [
    pkgs.libxmu
    pkgs.libGLU
    pkgs.libGL
  ];

  lutrisWithWineMediaLibs = pkgs.lutris.override {
    extraLibraries = pkgs': with pkgs'; [
      at-spi2-core
      fontconfig
      libgudev
      libtheora
      libvdpau
      openal
      speex
      xz
    ];
  };

  prismLauncherWithJava = pkgs.prismlauncher.override {
    jdks = with pkgs; [
      jdk25
      jdk21
      jdk17
      jdk8
    ];
  };

  kobberfaldClientClean = pkgs.writeShellApplication {
    name = "kobberfald-client-clean";
    text = ''
      exec ${prismLauncherWithJava}/bin/prismlauncher \
        --launch kobberfald-clean-26.1.2 \
        --server localhost \
        "$@"
    '';
  };

  kobberfaldClientPlay = pkgs.writeShellApplication {
    name = "kobberfald-client-play";
    text = ''
      exec ${prismLauncherWithJava}/bin/prismlauncher \
        --launch kobberfald-play-26.1.2 \
        --server localhost \
        "$@"
    '';
  };

  entmax = pkgs.python313Packages.buildPythonPackage rec {
    pname = "entmax";
    version = "1.3";
    format = "wheel";

    src = pkgs.fetchurl {
      url = "https://files.pythonhosted.org/packages/06/a0/71747f0d98e441d0670b06205afd24d832e88c0ee62129ca47ce88505304/${pname}-${version}-py3-none-any.whl";
      hash = "sha256-Qbse29SXobU7Hw/IC+/VQ0mdxwS05UNt32xXKKLQBUY=";
    };

    propagatedBuildInputs = with pkgs.python313Packages; [
      torch
    ];

    buildPhase = ''
      runHook preBuild
      runHook postBuild
    '';
    doCheck = false;
  };

  xTransformers = pkgs.python313Packages.buildPythonPackage rec {
    pname = "x-transformers";
    version = "0.15.0";
    format = "wheel";

    src = pkgs.fetchurl {
      url = "https://files.pythonhosted.org/packages/be/52/62fd9d73f4c3f56442c590bc020f25597df5ba37db789f7861922b991e5c/x_transformers-${version}-py3-none-any.whl";
      hash = "sha256-f+788y9GAFwrkUHX3AsIoKRy5Kf06h+V6ejdTnkicwk=";
    };

    propagatedBuildInputs = with pkgs.python313Packages; [
      einops
      torch
      entmax
    ];

    buildPhase = ''
      runHook preBuild
      runHook postBuild
    '';
    doCheck = false;
  };

  timm = pkgs.python313Packages.buildPythonPackage rec {
    pname = "timm";
    version = "0.5.4";
    format = "wheel";

    src = pkgs.fetchurl {
      url = "https://files.pythonhosted.org/packages/49/65/a83208746dc9c0d70feff7874b49780ff110810feb528df4b0ecadcbee60/${pname}-${version}-py3-none-any.whl";
      hash = "sha256-BZLI/S1G0HacC36VSz2s6pN2nu5A2rtL1/KsuFJDtYg=";
    };

    propagatedBuildInputs = with pkgs.python313Packages; [
      torch
      torchvision
    ];

    buildPhase = ''
      runHook preBuild
      runHook postBuild
    '';
    doCheck = false;
  };

  pix2tex = pkgs.python313Packages.buildPythonApplication rec {
    pname = "pix2tex";
    version = "0.1.4";
    format = "wheel";

    src = pkgs.fetchurl {
      url = "https://files.pythonhosted.org/packages/12/b8/673667ace0a131169502420810aa9dfca69aad960d5af88da68ddd46c7f0/${pname}-${version}-py3-none-any.whl";
      hash = "sha256-oCQwlQj8PopM5SQeCVJ2Ym0JjfU+YJQQAT8uw1pLdhI=";
    };

    weights = pkgs.fetchurl {
      url = "https://github.com/lukas-blecher/LaTeX-OCR/releases/download/v0.0.1/weights.pth";
      sha256 = "1anzl6am328gvkmph3jy2j1y5jym7gc8nnpvhav6q9ixqm0r2gd6";
    };

    imageResizer = pkgs.fetchurl {
      url = "https://github.com/lukas-blecher/LaTeX-OCR/releases/download/v0.0.1/image_resizer.pth";
      sha256 = "0n44f69adbfx7cdmjwr0miv735rxq8jvp434a8mi9bc5k5jj0f0w";
    };

    nativeBuildInputs = [
      pkgs.ninja
      pkgs.python313Packages.pythonRelaxDepsHook
    ];

    pythonRelaxDeps = [
      "albumentations"
    ];
    pythonRemoveDeps = [
      "opencv-python-headless"
    ];

    propagatedBuildInputs = with pkgs.python313Packages; [
      albumentations
      einops
      munch
      numpy
      opencv4
      pandas
      pillow
      pyyaml
      requests
      timm
      tokenizers
      torch
      tqdm
      transformers
      xTransformers
    ];

    buildPhase = ''
      runHook preBuild
      runHook postBuild
    '';
    postInstall = ''
      transforms_file="$out/${pkgs.python313.sitePackages}/pix2tex/dataset/transforms.py"
      substituteInPlace "$transforms_file" \
        --replace-fail "value=[255, 255, 255]" "fill=[255, 255, 255]" \
        --replace-fail "alb.GaussNoise(10, p=.2)" "alb.GaussNoise(std_range=(0.0, 10.0 / 255.0), p=.2)" \
        --replace-fail "alb.ImageCompression(95, p=.3)" "alb.ImageCompression(quality_range=(95, 100), p=.3)" \
        --replace-fail "alb.ToGray(always_apply=True)" "alb.ToGray(p=1.0)"

      checkpoint_dir="$out/${pkgs.python313.sitePackages}/pix2tex/model/checkpoints"
      install -Dm644 "$weights" "$checkpoint_dir/weights.pth"
      install -Dm644 "$imageResizer" "$checkpoint_dir/image_resizer.pth"
    '';

    doCheck = false;
  };

  swayosdOveramplified = pkgs.swayosd.overrideAttrs (oldAttrs: {
    patches = (oldAttrs.patches or []) ++ [
      ../patches/swayosd-overamplified-css.patch
    ];
  });

  micPriorityPython = pkgs.python313.withPackages (pythonPackages: [
    pythonPackages.textual
  ]);

  micPriority = pkgs.writeShellApplication {
    name = "mic-priority";
    runtimeInputs = [
      pkgs.pulseaudio
      pkgs.systemd
    ];
    text = ''
      exec ${micPriorityPython}/bin/python3 "$HOME/.local/libexec/mic-priority.py" "$@"
    '';
  };

  windowOverview = pkgs.callPackage ../pkgs/window-overview.nix {};
  desktopWhichKey = pkgs.callPackage ../pkgs/desktop-which-key.nix {};
  glance = pkgs.callPackage ../pkgs/glance.nix {};
  monitorLayout = pkgs.callPackage ../pkgs/monitor-layout.nix {};
  appLauncher = pkgs.callPackage ../pkgs/app-launcher.nix {};
  imagepick = pkgs.callPackage ../pkgs/imagepick.nix {};

  outputPriority = pkgs.writeShellApplication {
    name = "output-priority";
    runtimeInputs = [
      pkgs.pulseaudio
      pkgs.systemd
    ];
    text = ''
      exec ${micPriorityPython}/bin/python3 "$HOME/.local/libexec/output-priority.py" "$@"
    '';
  };

  talonCommunity = pkgs.fetchFromGitHub {
    owner = "talonhub";
    repo = "community";
    rev = "641a0852752ad1ef2af1a4334aabda8e87d550f7";
    sha256 = "043g8gzp40a2y3438biszs5xzxflddix27plr4mv5avr1djv13w1";
  };
in {
  imports = [
    ./common.nix
    ./codex-reset.nix
    ./dictation.nix
  ];

  # Writable user state, intentionally separate from Home Manager's symlinks.
  # The source must exist even before the first layout has been saved.
  home.activation.monitorLayout = lib.hm.dag.entryAfter ["writeBoundary"] ''
    run mkdir -p "$HOME/.config/hypr"
    if [ ! -e "$HOME/.config/hypr/monitor-layout.conf" ]; then
      run touch "$HOME/.config/hypr/monitor-layout.conf"
    fi
    run ${monitorLayout}/bin/monitor-layout --migrate-saved-layout
  '';

  # Sober is distributed only through Flatpak. Ensure it is installed on this
  # desktop without downloading updates during every Home Manager activation.
  home.activation.installSober = lib.hm.dag.entryAfter ["writeBoundary"] ''
    if ! ${pkgs.flatpak}/bin/flatpak info --user org.vinegarhq.Sober >/dev/null 2>&1; then
      run ${pkgs.flatpak}/bin/flatpak remote-add --user --if-not-exists \
        flathub https://flathub.org/repo/flathub.flatpakrepo
      run ${pkgs.flatpak}/bin/flatpak install --user --noninteractive --assumeyes \
        flathub org.vinegarhq.Sober
    fi
  '';

  dotfiles.theme.desktop.enable = true;
  dotfiles.theme.desktop.swayosdPackage = swayosdOveramplified;

  services.easyeffects.enable = true;
  services.swayosd = {
    enable = true;
    package = swayosdOveramplified;
  };

  # Packages you want installed just for your user
  home.packages = with pkgs; [
    (pkgs.callPackage ../pkgs/hendrix-vpn.nix {})
    stdenv.cc.cc.lib # Runtime libstdc++ for Python ML wheels
    zlib # Runtime zlib for Python ML wheels
    wl-clipboard # Clipboard support
    dragon-drop # Drag filepick selections into browser upload areas
    wtype # Wayland text insertion for Handy dictation
    cliphist # Clipboard history
    file # Detect text/image types for Codex clipboard history captures
    imv # billedeviser til wayland
    mpv # videoafspilere
    zathura # PDF/document viewer
    blender
    freecad
    inkscape
    libnotify # beskeder om ting virker?
    mako # notification daemon for notify-send popups on Wayland
    yt-dlp # Download youtube vid
    ffmpeg # Handle the downloade video

    steam-run # Run games in Nix
    lutrisWithWineMediaLibs # Native Lutris with extra Wine-GE media/runtime libs
    protonup-rs # Manage Wine-GE/Proton-GE runners for Lutris/Steam
    vulkan-tools # Provides vulkaninfo for checking gaming driver setup
    mangohud # In-game performance/temperature overlay
    ouch # Extract archives from Nautilus
    unrar # unzip rar files
    prismLauncherWithJava # Isolated Minecraft development instances
    kobberfaldClientClean
    kobberfaldClientPlay

    vinegar # Roblox Studio in its own Wine prefix (Scenario Lab)
    wineWow64Packages.stable
    winetricks

    tor-browser
    (pkgs.callPackage ../pkgs/talon.nix {})

    ghostty # Terminal
    (python313.withPackages (ps: [ps.torch])) # Python runtime and Pyright share PyTorch
    pix2tex # Math OCR without runtime pip installs
    xdg-utils # Provides xdg-open for the open alias
    glib # Provides gio for the fuzzy "Open with" launcher
    man-pages # C library/API man pages, e.g. man 3 printf
    man-pages-posix

    # --- hypr window-manager ---
    waybar
    rofi
    appLauncher
    (pkgs.callPackage ../pkgs/lps-cmd-desktop.nix {})
    desktopWhichKey
    windowOverview
    hyprsunset

    # For your custom scripts
    ydotool # Wayland input helper for the autoclicker

    # For your app keybinds
    nautilus # Your preferred file manager
    obsidian # Markdown notes and knowledge base
    spotify # Your music player
    lazydocker # Your docker manager
    wlr-randr # Useful for manual display checks
    blueman # A standard Bluetooth manager GUI (since you are missing omarchy-bluetooth)
    solaar # Logitech Unifying/Bolt receiver manager for devices like Ergo K860

    # For Fn-keys
    keyd # Keyboard event monitor/remapping CLI
    brightnessctl # briightness
    playerctl #
    pavucontrol # sound/audio
    pulseaudio # Provides pactl for muting per-app PipeWire playback streams
    easyeffects # PipeWire microphone/speaker effects
    swayosdOveramplified # brightness/audio graphics
    micPriority # Automatic microphone hierarchy and interactive TUI
    outputPriority # Automatic speaker hierarchy and interactive TUI
    monitorLayout # Arrange physical screens and pointer crossover edges
    imagepick # Preview, crop, and annotate recent screenshots or copied images

    grim # takes the picture
    slurp # Drags the captured picture
    wf-recorder # Record the Wayland screen

    # --- Nvim nix packages instead of Mason ---
    vscode-langservers-extracted
    python311Packages.flake8 # Adds flake8 to your PATH correctly
    vtsls
    pyright
    stylua
    lua-language-server
    jdt-language-server
    glibc.dev # The core C standard library headers (<stdio.h>, <stdlib.h>)

    clang-tools
    online-judge-tools
  ];

  # ==========================================
  # SYMLINKING DOTFILES
  # ==========================================
  home.file = {
    # 2. Waybar (Directory - needs recursive)
    ".talon/user/community" = {
      source = talonCommunity;
      recursive = true;
    };

    ".talon/user/local/microphone-selection-key.talon".text = ''
      key(ctrl-alt-.): user.microphone_selection_toggle()
    '';

    ".talon/user/local/escape-cancel.talon".text = ''
      key(escape):
          user.cancel_current_phrase()
          key(escape)
    '';

    ".config/waybar" = {
      source = makeLink "waybar/.config/waybar" ../waybar/.config/waybar;
      recursive = true;
    };

    # 3. Rofi (Single File)
    ".config/rofi/config.rasi".source = makeLink "rofi/config.rasi" ../rofi/config.rasi;

    # 4. Mako notifications
    ".config/mako/base.conf".source = makeLink "mako/config" ../mako/config;

    ".config/swayosd/config.toml".source = makeLink "swayosd/config.toml" ../swayosd/config.toml;
    ".config/swayosd/style.css".source = makeLink "swayosd/style.css" ../swayosd/style.css;

    # 5. Custom scripts
    ".local/bin/custom-keybinds" = {
      source = makeLink "scripts/custom-keybinds" ../scripts/custom-keybinds;
      executable = true;
    };

    ".local/bin/keybind-data" = {
      source = makeLink "scripts/keybind-data" ../scripts/keybind-data;
      executable = true;
    };

    ".local/bin/desktop-which-key" = {
      source = "${desktopWhichKey}/bin/desktop-which-key";
    };

    ".local/bin/keybind-group" = {
      source = makeLink "scripts/keybind-group" ../scripts/keybind-group;
      executable = true;
    };

    ".local/bin/web-shortcuts" = {
      source = makeLink "scripts/web-shortcuts" ../scripts/web-shortcuts;
      executable = true;
    };

    ".local/bin/latest-download" = {
      source = makeLink "scripts/latest-download" ../scripts/latest-download;
      executable = true;
    };

    ".local/bin/rofi-menu" = {
      source = makeLink "scripts/rofi-menu" ../scripts/rofi-menu;
      executable = true;
    };

    ".local/bin/app-launcher".source = "${appLauncher}/bin/app-launcher";

    ".local/bin/window-overview" = {
      source = "${windowOverview}/bin/window-overview";
    };

    ".local/bin/audio-shortcuts" = {
      source = makeLink "scripts/audio-shortcuts" ../scripts/audio-shortcuts;
      executable = true;
    };

    ".local/bin/desktop-reload" = {
      source = makeLink "scripts/desktop-reload" ../scripts/desktop-reload;
      executable = true;
    };

    ".local/bin/battery-alert" = {
      source = makeLink "scripts/battery-alert" ../scripts/battery-alert;
      executable = true;
    };

    ".local/bin/glance".source = "${glance}/bin/glance";

    ".local/bin/imagepick".source = "${imagepick}/bin/imagepick";
    ".local/bin/imagepick-menu".source = "${imagepick}/bin/imagepick-menu";

    ".local/bin/waybar-toggle" = {
      source = makeLink "scripts/waybar-toggle" ../scripts/waybar-toggle;
      executable = true;
    };

    ".local/bin/nightlight" = {
      source = makeLink "scripts/nightlight" ../scripts/nightlight;
      executable = true;
    };

    ".local/bin/display-menu" = {
      source = makeLink "scripts/display-menu" ../scripts/display-menu;
      executable = true;
    };

    ".local/bin/monitor-layout".source = "${monitorLayout}/bin/monitor-layout";

    ".local/bin/idle-monitor-toggle" = {
      source = makeLink "scripts/idle-monitor-toggle" ../scripts/idle-monitor-toggle;
      executable = true;
    };

    ".local/bin/idle-workspace-status" = {
      source = makeLink "scripts/idle-workspace-status" ../scripts/idle-workspace-status;
      executable = true;
    };

    ".local/bin/workspace-dispatch" = {
      source = makeLink "scripts/workspace-dispatch" ../scripts/workspace-dispatch;
      executable = true;
    };

    ".local/bin/workspace-set" = {
      source = makeLink "scripts/workspace-set" ../scripts/workspace-set;
      executable = true;
    };

    ".local/bin/system-menu" = {
      source = makeLink "scripts/system-menu" ../scripts/system-menu;
      executable = true;
    };

    ".local/bin/autoclicker" = {
      source = makeLink "scripts/autoclicker" ../scripts/autoclicker;
      executable = true;
    };

    ".local/bin/autoscroll" = {
      source = makeLink "scripts/autoscroll" ../scripts/autoscroll;
      executable = true;
    };

    ".local/bin/cursor-circle" = {
      source = makeLink "scripts/cursor-circle" ../scripts/cursor-circle;
      executable = true;
    };

    ".local/bin/math-ocr" = {
      source = makeLink "scripts/math-ocr" ../scripts/math-ocr;
      executable = true;
    };

    ".local/bin/easyeffects-start-bypassed" = {
      source = makeLink "scripts/easyeffects-start-bypassed" ../scripts/easyeffects-start-bypassed;
      executable = true;
    };

    ".local/bin/app-audio-mute" = {
      source = makeLink "scripts/app-audio-mute" ../scripts/app-audio-mute;
      executable = true;
    };

    ".local/bin/talon-microphone-menu" = {
      text = ''
        #!/bin/sh
        set -eu

        if [ ! -S "$HOME/.talon/.sys/repl.sock" ]; then
          ${pkgs.libnotify}/bin/notify-send "Talon is not running" "Start Talon before opening the microphone picker."
          exit 1
        fi

        if ! printf '%s\n' \
          'from talon import actions' \
          'actions.user.microphone_selection_toggle()' \
          | "$HOME/.talon/.venv/bin/repl" >/tmp/talon-microphone-menu.log 2>&1; then
          ${pkgs.libnotify}/bin/notify-send "Talon microphone picker failed" "See /tmp/talon-microphone-menu.log"
          exit 1
        fi
      '';
      executable = true;
    };

    ".local/libexec/mic-priority.py" = {
      source = makeLink "scripts/mic-priority" ../scripts/mic-priority;
    };

    ".local/libexec/output-priority.py" = {
      source = makeLink "scripts/output-priority" ../scripts/output-priority;
    };

    ".local/bin/notification-popups" = {
      source = makeLink "scripts/notification-popups" ../scripts/notification-popups;
      executable = true;
    };

    ".local/bin/clipboard-history" = {
      source = makeLink "scripts/clipboard-history" ../scripts/clipboard-history;
      executable = true;
    };

    ".local/bin/filepick-menu" = {
      source = makeLink "scripts/filepick-menu" ../scripts/filepick-menu;
      executable = true;
    };

    ".local/bin/pdfpick-menu" = {
      source = makeLink "scripts/pdfpick-menu" ../scripts/pdfpick-menu;
      executable = true;
    };

    ".local/bin/codex-capture" = {
      source = makeLink "scripts/codex-capture" ../scripts/codex-capture;
      executable = true;
    };

    ".local/bin/codeforces-session" = {
      source = makeLink "scripts/codeforces-session" ../scripts/codeforces-session;
      executable = true;
    };

    ".local/bin/codeforces-auto-pull" = {
      source = makeLink "scripts/codeforces-auto-pull" ../scripts/codeforces-auto-pull;
      executable = true;
    };

    ".local/bin/notification-history" = {
      source = makeLink "scripts/notification-history" ../scripts/notification-history;
      executable = true;
    };

    ".local/bin/extract-archive" = {
      source = makeLink "scripts/extract-archive" ../scripts/extract-archive;
      executable = true;
    };

    ".local/bin/screenshot-focused-output" = {
      source = makeLink "scripts/screenshot-focused-output" ../scripts/screenshot-focused-output;
      executable = true;
    };

    ".local/bin/touchscreen-toggle" = {
      source = makeLink "scripts/touchscreen-toggle" ../scripts/touchscreen-toggle;
      executable = true;
    };

    ".local/bin/steam-run" = {
      text = ''
        #!/bin/sh
        export LD_LIBRARY_PATH="${steamRunLibraryPath}:''${LD_LIBRARY_PATH:-}"
        exec ${pkgs.steam-run}/bin/steam-run "$@"
      '';
      executable = true;
    };

    ".local/bin/geforce-now" = {
      text = ''
        #!/bin/sh
        exec ${pkgs.flatpak}/bin/flatpak run com.nvidia.geforcenow "$@"
      '';
      executable = true;
    };

    ".local/bin/roblox" = {
      text = ''
        #!/bin/sh
        exec ${pkgs.flatpak}/bin/flatpak run org.vinegarhq.Sober "$@"
      '';
      executable = true;
    };

    ".local/bin/ubisoft-connect" = {
      text = ''
        #!/bin/sh
        export WINEPREFIX="${config.home.homeDirectory}/Games/ubisoft-connect"
        exec ${pkgs.wineWow64Packages.stable}/bin/wine "$WINEPREFIX/drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe" "$@"
      '';
      executable = true;
    };

    ".local/bin/far-cry-3" = {
      text = ''
        #!/bin/sh
        export WINEPREFIX="${config.home.homeDirectory}/Games/ubisoft-connect"
        exec ${pkgs.wineWow64Packages.stable}/bin/wine "$WINEPREFIX/drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe" "uplay://launch/46"
      '';
      executable = true;
    };

    ".local/share/applications/ubisoft-connect.desktop".text = ''
      [Desktop Entry]
      Name=Ubisoft Connect
      GenericName=Game Launcher
      Comment=Launch Ubisoft Connect through Wine
      Exec=${config.home.homeDirectory}/.local/bin/ubisoft-connect
      Icon=F24A_UbisoftConnect.0
      Type=Application
      Terminal=false
      Categories=Game;
      StartupWMClass=ubisoftconnect.exe
    '';

    ".local/share/applications/far-cry-3.desktop".text = ''
      [Desktop Entry]
      Name=Far Cry 3
      GenericName=Game
      Comment=Launch Far Cry 3 through Ubisoft Connect
      Exec=${config.home.homeDirectory}/.local/bin/far-cry-3
      Icon=F46_FarCry3.0
      Type=Application
      Terminal=false
      Categories=Game;
      StartupWMClass=farcry3.exe
    '';

    ".local/bin/geforcenow" = {
      text = ''
        #!/bin/sh
        exec ${config.home.homeDirectory}/.local/bin/geforce-now "$@"
      '';
      executable = true;
    };

    ".local/bin/gfn" = {
      text = ''
        #!/bin/sh
        exec ${config.home.homeDirectory}/.local/bin/geforce-now "$@"
      '';
      executable = true;
    };

    # 7. Bash (Single File)
    ".mybashrc.sh".source = makeLink "bash/.mybashrc.sh" ../bash/.mybashrc.sh;
    ".bash_desktop.sh".source = makeLink "bash/desktop.sh" ../bash/desktop.sh;

    # 8. Hyprland (Single File)
    ".config/hypr/hyprland.conf".source = makeLink "hypr/hyprland.conf" ../hypr/hyprland.conf;
    ".config/hypr/hyprsunset.conf".source = makeLink "hypr/hyprsunset.conf" ../hypr/hyprsunset.conf;

    # 9. Waybar Dev Badge Trigger
    ".cache/dev-mode-status".text =
      if devMode
      then "[ DEV ]"
      else "";

    # Ghostty (Directory - needs recursive)
    ".config/ghostty" = {
      source = makeLink "ghostty/.config/ghostty" ../ghostty/.config/ghostty;
      recursive = true;
    };

    # Zathura
    ".config/zathura/zathurarc".source = makeLink "zathura/zathurarc" ../zathura/zathurarc;
  };

  systemd.user.services.waybar = {
    Unit = {
      Description = "Waybar status bar";
      PartOf = ["graphical-session.target"];
      After = ["graphical-session.target"];
    };

    Service = {
      ExecStart = "${pkgs.waybar}/bin/waybar";
      Restart = "always";
      RestartSec = 2;
    };
  };

  systemd.user.services.mic-priority = {
    Unit = {
      Description = "Automatic microphone priority manager";
      After = ["pipewire-pulse.service"];
      Wants = ["pipewire-pulse.service"];
    };

    Service = {
      ExecStart = "${micPriority}/bin/mic-priority daemon";
      Restart = "always";
      RestartSec = 2;
    };

    Install.WantedBy = ["default.target"];
  };

  systemd.user.services.output-priority = {
    Unit = {
      Description = "Automatic speaker priority manager";
      After = ["pipewire-pulse.service"];
      Wants = ["pipewire-pulse.service"];
    };

    Service = {
      ExecStart = "${outputPriority}/bin/output-priority daemon";
      Restart = "always";
      RestartSec = 2;
    };

    Install.WantedBy = ["default.target"];
  };

  systemd.user.services.window-overview = {
    Unit = {
      Description = "Native Rust workspace and window overview";
      PartOf = ["graphical-session.target"];
      After = ["graphical-session.target"];
    };
    Service = {
      ExecStart = "${windowOverview}/bin/window-overview --daemon";
      Restart = "on-failure";
      RestartSec = 1;
    };
    Install.WantedBy = ["graphical-session.target"];
  };

  systemd.user.services.keybind-hints = {
    Unit = {
      Description = "Rust desktop which-key overlay";
      PartOf = ["graphical-session.target"];
      After = ["graphical-session.target"];
    };

    Service = {
      ExecStart = "${desktopWhichKey}/bin/desktop-which-key --daemon";
      Restart = "on-failure";
      RestartSec = 1;
    };

    Install.WantedBy = ["graphical-session.target"];
  };

  systemd.user.services.battery-alert = {
    Unit = {
      Description = "Battery threshold notifications";
      PartOf = ["graphical-session.target"];
      After = ["graphical-session.target"];
    };

    Service = {
      ExecStart = "%h/.local/bin/battery-alert";
      Restart = "always";
      RestartSec = 2;
    };

    Install.WantedBy = ["graphical-session.target"];
  };

  systemd.user.services.hyprsunset = {
    Unit = {
      Description = "Hyprland blue-light filter";
      PartOf = ["graphical-session.target"];
      After = ["graphical-session.target"];
    };

    Service = {
      ExecStart = "%h/.local/bin/nightlight daemon ${pkgs.hyprsunset}/bin/hyprsunset";
      Restart = "always";
      RestartSec = 2;
    };

    Install.WantedBy = ["graphical-session.target"];
  };

  systemd.user.services.codeforces-auto-pull = {
    Unit = {
      Description = "Automatically pull Codeforces samples from Firefox history";
      PartOf = ["graphical-session.target"];
      After = ["graphical-session.target"];
    };

    Service = {
      ExecStart = "${pkgs.python313}/bin/python3 %h/.local/bin/codeforces-auto-pull";
      Restart = "always";
      RestartSec = 5;
    };

    Install.WantedBy = ["graphical-session.target" "default.target"];
  };

  systemd.user.services.cliphist-text = {
    Unit = {
      Description = "Clipboard history watcher for text";
      PartOf = ["graphical-session.target"];
      After = ["graphical-session.target"];
    };

    Service = {
      ExecStart = "${pkgs.wl-clipboard}/bin/wl-paste --type text --watch ${pkgs.cliphist}/bin/cliphist store";
      Restart = "always";
      RestartSec = 2;
    };

    Install.WantedBy = ["graphical-session.target"];
  };

  systemd.user.services.cliphist-image = {
    Unit = {
      Description = "Clipboard history watcher for images";
      PartOf = ["graphical-session.target"];
      After = ["graphical-session.target"];
    };

    Service = {
      ExecStart = "${pkgs.wl-clipboard}/bin/wl-paste --type image --watch ${pkgs.cliphist}/bin/cliphist store";
      Restart = "always";
      RestartSec = 2;
    };

    Install.WantedBy = ["graphical-session.target"];
  };

  xdg.desktopEntries."steam-run" = {
    name = "Steam Run";
    genericName = "Compatibility Runtime";
    comment = "Run executable files through the Steam runtime";
    exec = "${config.home.homeDirectory}/.local/bin/steam-run %f";
    icon = "steam";
    terminal = false;
    noDisplay = true;
    mimeType = [
      "application/x-executable"
      "application/x-sharedlib"
      "application/x-shellscript"
      "text/x-shellscript"
    ];
    categories = ["Utility"];
  };

  xdg.desktopEntries."roblox" = {
    name = "Roblox (Sober)";
    genericName = "Roblox Player";
    comment = "Play Roblox through Sober";
    exec = "${config.home.homeDirectory}/.local/bin/roblox %u";
    icon = "org.vinegarhq.Sober";
    terminal = false;
    categories = ["Game"];
    settings.Keywords = "Roblox;Sober;";
  };

  # Override Vinegar's entry so the app launcher lists Studio by its own name.
  xdg.desktopEntries."org.vinegarhq.Vinegar" = {
    name = "Roblox Studio";
    genericName = "Roblox Game Editor";
    comment = "Create Roblox experiences through Vinegar";
    exec = "${pkgs.vinegar}/bin/vinegar %u";
    icon = "org.vinegarhq.Vinegar";
    terminal = false;
    categories = ["Development" "Game"];
    mimeType = [
      "application/x-roblox-place"
      "application/x-roblox-model"
      "x-scheme-handler/roblox-studio"
      "x-scheme-handler/roblox-studio-auth"
    ];
    settings.Keywords = "Roblox;Studio;Vinegar;";
    actions.manage = {
      name = "Manage Vinegar";
      exec = "${pkgs.vinegar}/bin/vinegar manage";
    };
  };

  xdg.desktopEntries."geforce-now" = {
    name = "GeForce Now";
    genericName = "Cloud Gaming";
    comment = "Launch GeForce Now";
    exec = "${config.home.homeDirectory}/.local/bin/geforce-now";
    icon = "com.nvidia.geforcenow";
    terminal = false;
    categories = ["Game"];
  };

  xdg.desktopEntries."extract-archive" = {
    name = "Extract Archive";
    genericName = "Archive Extractor";
    comment = "Extract archives next to the selected file";
    exec = "${config.home.homeDirectory}/.local/bin/extract-archive %f";
    icon = "package-x-generic";
    terminal = false;
    noDisplay = true;
    mimeType = [
      "application/gzip"
      "application/vnd.rar"
      "application/x-7z-compressed"
      "application/x-bzip"
      "application/x-bzip-compressed-tar"
      "application/x-compressed-tar"
      "application/x-gtar"
      "application/x-rar"
      "application/x-tar"
      "application/x-xz"
      "application/x-xz-compressed-tar"
      "application/zip"
    ];
    categories = ["Utility"];
  };

  # ==========================================
  # NATIVE BASH CONFIGURATION
  # ==========================================
  programs.bash = {
    enable = true;
    initExtra = ''
      if [ -f ~/.bash_desktop.sh ]; then
        source ~/.bash_desktop.sh
      fi
    '';
  };

  programs.qutebrowser = {
    # enable = true;
    enable = false;

    searchEngines = {
      DEFAULT = "https://www.google.com/search?q={}";
      g = "https://www.google.com/search?q={}";
      ddg = "https://duckduckgo.com/?q={}";
      nw = "https://wiki.nixos.org/index.php?search={}";
      aw = "https://wiki.archlinux.org/?search={}";
    };

    settings = {
      tabs.show = "multiple";
      tabs.position = "top";
      qt.args = ["enable-smooth-scrolling"];
      scrolling.smooth = true;
      content.autoplay = false;
      downloads.location.directory = "~/Downloads";
    };

    keyBindings.normal = {
      ",m" = "hint links spawn mpv {hint-url}";
      ",M" = "spawn mpv {url}";
    };

    quickmarks = {
      google = "https://google.com";
      youtube = "https://youtube.com";
      nixos = "https://wiki.nixos.org";
    };
  };

  # Enforce a global cursor theme to fix sizing/shape issues
  home.pointerCursor = {
    gtk.enable = true;
    x11.enable = true;
    name = "Adwaita";
    package = pkgs.adwaita-icon-theme;
    size = 24;
  };
}
