{ config, lib, pkgs, um870MediaPkgs, ... }:
let
  downloadDir = "/srv/downloads/torrents";
  movieDir = "/srv/media/movies/Radarr";
  torrentPort = 8081;
  radarrPort = config.services.radarr.settings.server.port;
  prowlarrPort = config.services.prowlarr.settings.server.port;
  qbitConfigPath = "${config.services.qbittorrent.profileDir}/qBittorrent/config/qBittorrent.conf";
  qbitInitialConfig = pkgs.writeText "lps-qbittorrent.conf" ''
    [LegalNotice]
    Accepted=true

    [Preferences]
    WebUI\Address=127.0.0.1
    WebUI\LocalHostAuth=false
    WebUI\ServerDomains=localhost
    WebUI\ReverseProxySupportEnabled=true
    WebUI\TrustedReverseProxiesList=127.0.0.1
    WebUI\UseUPnP=false

    [BitTorrent]
    Session\DefaultSavePath=${downloadDir}
    Session\TempPath=${downloadDir}/incomplete
    Session\TempPathEnabled=true

    [Network]
    PortForwardingEnabled=false
  '';
  arrSettings = base: {
    server = {
      bindAddress = "127.0.0.1";
      urlBase = base;
    };
    auth.method = "External";
    log.analyticsEnabled = false;
  };
  privateProxy = upstream: upstreamHost: {
    proxyPass = upstream;
    proxyWebsockets = true;
    recommendedProxySettings = false;
    extraConfig = ''
      if ($roblox_review_owner = 0) { return 403; }
      if ($lps_youtarr_origin_allowed = 0) { return 403; }

      proxy_set_header Host ${upstreamHost};
      proxy_set_header X-Forwarded-For "";
      proxy_set_header X-Forwarded-Host mobile-dev.tail55f864.ts.net:9443;
      proxy_set_header X-Forwarded-Proto https;
      proxy_read_timeout 180s;
    '';
  };
  addSlash = path: {
    return = "308 ${path}/";
    extraConfig = "absolute_redirect off;";
  };
in
{
  services.prowlarr = {
    enable = true;
    package = um870MediaPkgs.prowlarr;
    settings = arrSettings "/prowlarr";
  };

  services.radarr = {
    enable = true;
    package = um870MediaPkgs.radarr;
    group = "jellyfin";
    settings = arrSettings "/radarr";
  };
  systemd.services.radarr.serviceConfig.UMask = lib.mkForce "0007";

  services.qbittorrent = {
    enable = true;
    package = um870MediaPkgs.qbittorrent-nox;
    group = "jellyfin";
    webuiPort = torrentPort;
  };
  systemd.services.qbittorrent = {
    preStart = ''
      if [ ! -e "${qbitConfigPath}" ]; then
        ${pkgs.coreutils}/bin/install -m 0600 ${qbitInitialConfig} "${qbitConfigPath}"
      fi
    '';
    serviceConfig.UMask = "0007";
  };

  systemd.tmpfiles.rules = [
    "d /srv/downloads 2750 root jellyfin -"
    "d ${downloadDir} 2750 qbittorrent jellyfin -"
    "d ${downloadDir}/incomplete 2750 qbittorrent jellyfin -"
    "d ${movieDir} 2750 radarr jellyfin -"
  ];

  services.nginx.virtualHosts."lps-youtarr".locations = {
    "= /prowlarr" = addSlash "/prowlarr";
    "/prowlarr/" = privateProxy "http://127.0.0.1:${toString prowlarrPort}" "mobile-dev.tail55f864.ts.net:9443";
    "= /radarr" = addSlash "/radarr";
    "/radarr/" = privateProxy "http://127.0.0.1:${toString radarrPort}" "mobile-dev.tail55f864.ts.net:9443";
    "= /torrents" = addSlash "/torrents";
    "/torrents/" = privateProxy "http://127.0.0.1:${toString torrentPort}/" "127.0.0.1:${toString torrentPort}";
  };
}
