{ pkgs, config, ... }:
let
  source = ../pkgs/photo-books;
  python = pkgs.python3.withPackages (ps: with ps; [
    flask waitress argon2-cffi pillow pillow-heif reportlab babel pypdf numpy opencv4 onnxruntime tokenizers
  ]);
  world = pkgs.fetchurl {
    url = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_50m_admin_0_countries.geojson";
    hash = "sha256-PkWPwDatCmZBHywebKxJxde/uByxEjvFE7IlEaK3/es=";
  };
  # Public model artifacts only. The indexer and the web process have no IP network.
  weights = {
    vision = pkgs.fetchurl {
      url = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/6b7c523703ae26e39be4b03774966f8571c7f523/onnx/vision_model_quantized.onnx";
      hash = "sha256-WD/REQpRRmeBL+59aElSqvgqmblZdgyNfcp+CrmDkpk=";
    };
    text = pkgs.fetchurl {
      url = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/6b7c523703ae26e39be4b03774966f8571c7f523/onnx/text_model_quantized.onnx";
      hash = "sha256-c7qrhV1AYZDan6pJjP7fZfFc8wn0zHOFt7Ay5tCOXDo=";
    };
    tokenizer = pkgs.fetchurl {
      url = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/6b7c523703ae26e39be4b03774966f8571c7f523/tokenizer.json";
      hash = "sha256-9/O3rxF9RntYN0eXaRpkONPmuenO+ADf1dztf2l6kM0=";
    };
    detector = pkgs.fetchurl {
      url = "https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_detection_yunet/face_detection_yunet_2023mar.onnx";
      hash = "sha256-jyOD5N08+7RVPqhxgQf8BCMhDclk+fQoBgSATtJVL6Q=";
    };
    recognizer = pkgs.fetchurl {
      url = "https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_recognition_sface/face_recognition_sface_2021dec.onnx";
      hash = "sha256-C6n7+gG1JwyWYnxO94TahZkx4C8EQZyCnoNIQIfDTnk=";
    };
  };
  models = pkgs.linkFarm "folio-models" [
    { name = "vision"; path = weights.vision; }
    { name = "text"; path = weights.text; }
    { name = "tokenizer"; path = weights.tokenizer; }
    { name = "detector.onnx"; path = weights.detector; }
    { name = "recognizer.onnx"; path = weights.recognizer; }
  ];
  origin = "https://mobile-dev.tail55f864.ts.net:10443";
  state = "/var/lib/photo-books";
  environment = {
    PHOTO_STATE = state;
    PHOTO_MODELS = "${models}";
    OPENBLAS_NUM_THREADS = "1";
    OMP_NUM_THREADS = "2";
    TOKENIZERS_PARALLELISM = "false";
    HF_HUB_OFFLINE = "1";
    PHOTO_ORIGIN = origin;
    PHOTO_WORLD = "${world}";
    PHOTO_FONTS = "${pkgs.dejavu_fonts}/share/fonts/truetype";
    PYTHONDONTWRITEBYTECODE = "1";
  };
  server = "${python}/bin/python3 -B ${source}/server.py";
  sandbox = {
    User = "photo-books";
    Group = "nginx";
    StateDirectory = "photo-books";
    StateDirectoryMode = "0700";
    UMask = "0077";
    PrivateDevices = true;
    ProtectSystem = "strict";
    ProtectHome = true;
    PrivateTmp = true;
    NoNewPrivileges = true;
    PrivateNetwork = true;
    RestrictAddressFamilies = [ "AF_UNIX" ];
    ProtectKernelTunables = true;
    ProtectKernelModules = true;
    ProtectControlGroups = true;
    CapabilityBoundingSet = "";
    MemoryMax = "4G";
    TasksMax = 128;
  };
  proxy = "http://unix:/run/photo-books/service.sock";
in {
  users.users.photo-books = {
    isSystemUser = true;
    group = "nginx";
  };

  systemd.services.photo-books = {
    description = "Folio private photo library";
    wantedBy = [ "multi-user.target" ];
    inherit environment;
    path = [ pkgs.ffmpeg pkgs.poppler-utils ];
    serviceConfig = sandbox // {
      ExecStart = server;
      RuntimeDirectory = "photo-books";
      RuntimeDirectoryMode = "0750";
      Restart = "on-failure";
      RestartSec = 3;
    };
  };
  systemd.services.photo-books-index = {
    description = "Index new Folio photos and video covers locally";
    after = [ "photo-books.service" ];
    inherit environment;
    serviceConfig = sandbox // {
      Type = "oneshot";
      ExecStart = "${python}/bin/python3 -B ${source}/discovery.py";
      Nice = 10;
      CPUQuota = "320%";
      TimeoutStartSec = "2h";
    };
  };
  systemd.timers.photo-books-index = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnBootSec = "90s";
      OnUnitInactiveSec = "3min";
      AccuracySec = "15s";
    };
  };
  systemd.services.photo-books-expiry = {
    description = "Remove photos after 30 days in Recently deleted";
    inherit environment;
    serviceConfig = sandbox // {
      Type = "oneshot";
      ExecStart = "${server} --purge";
    };
  };
  systemd.timers.photo-books-expiry = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = "hourly";
      Persistent = true;
    };
  };

  # A separate browser origin keeps other Hub apps outside the photo session.
  services.nginx.virtualHosts."photo-books" = {
    listen = [{ addr = "127.0.0.1"; port = 8086; }];
    locations."= /api/device" = {
      proxyPass = proxy;
      extraConfig = ''
        access_log off;
        client_max_body_size 4k;
        proxy_set_header X-Album-Login $http_tailscale_user_login;
        proxy_set_header X-Album-Owner $roblox_review_owner;
        proxy_set_header Authorization "";
      '';
    };
    locations."/" = {
      proxyPass = proxy;
      extraConfig = ''
        access_log off;
        client_max_body_size 1024m;
        proxy_request_buffering off;
        proxy_buffering off;
        proxy_http_version 1.1;
        proxy_read_timeout 20m;
        proxy_send_timeout 20m;
        proxy_set_header X-Album-Login $http_tailscale_user_login;
        proxy_set_header X-Album-Owner $roblox_review_owner;
        proxy_set_header Cookie "";
        proxy_set_header Authorization "";
      '';
    };
  };
  services.nginx.virtualHosts."vps-hub".locations = {
    "= /photos" = { return = "302 ${origin}/"; };
    "= /photos/" = { return = "302 ${origin}/"; };
    "= /photos/icon.svg" = {
      alias = "${source}/public/icon.svg";
      extraConfig = "default_type image/svg+xml;";
    };
    "= /photos/healthz" = {
      proxyPass = "${proxy}:/healthz";
      extraConfig = ''
        proxy_set_header Cookie "";
        proxy_set_header Authorization "";
      '';
    };
  };
  systemd.services.tailscale-serve-photo-books = {
    description = "Serve Folio over private tailnet HTTPS";
    wantedBy = [ "multi-user.target" ];
    after = [ "tailscaled.service" "nginx.service" "photo-books.service" ];
    wants = [ "tailscaled.service" "nginx.service" "photo-books.service" ];
    path = [ config.services.tailscale.package ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      TimeoutStartSec = "20s";
      Restart = "on-failure";
      RestartSec = "15s";
    };
    script = ''
      tailscale serve --bg --yes --https=10443 http://127.0.0.1:8086
    '';
    preStop = ''
      tailscale serve --https=10443 off
    '';
  };

  # Run integration checks at build time using only temporary fixture images.
  system.extraDependencies = [
    (pkgs.runCommand "folio-checked" (environment // {
      nativeBuildInputs = [ python pkgs.nodejs pkgs.poppler-utils ];
    }) ''
      cd ${source}
      node --check public/app.js
      python3 -B -m unittest -v test_folio
      touch "$out"
    '')
  ];
}
