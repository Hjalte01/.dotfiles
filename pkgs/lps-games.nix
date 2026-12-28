{ pkgs }:
let
  python = pkgs.python3.withPackages (ps: [ ps.pygobject3 ]);
in pkgs.stdenvNoCC.mkDerivation {
  pname = "lps-games";
  version = "1";
  dontUnpack = true;
  nativeBuildInputs = [ pkgs.gobject-introspection pkgs.wrapGAppsHook3 ];
  buildInputs = [ pkgs.gtk3 ];
  installPhase = ''
    runHook preInstall
    install -Dm755 ${../scripts/lps_games.py} "$out/bin/lps-games"
    substituteInPlace "$out/bin/lps-games" \
      --replace-fail '#!/usr/bin/env python3' '#!${python}/bin/python3'
    runHook postInstall
  '';
}
