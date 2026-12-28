{stdenvNoCC, zip, lib, jq, python3, extraApps ? [], mediaPage ? null}:
stdenvNoCC.mkDerivation {
  pname = "vps-hub";
  version = "0.1.0";

  # Keep deployment source tied to a reviewed commit, never a dirty worktree.
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/vps-hub";
    rev = "44f55485b4a48f3d0fb2c74a28dcce2d8e78b6fd";
  };

  # Vortex embeds the full catalog separately from its newest 25 visible links.
  patches = [ ./hub-history/hub.patch ./manga-shelf/vortex-chapters.patch ];
  nativeBuildInputs = [zip] ++ lib.optional (extraApps != []) jq;
  nativeCheckInputs = [ (python3.withPackages (ps: [ ps.pillow ])) ];
  doCheck = true;
  checkPhase = ''
    runHook preCheck
    python3 -B -m unittest discover -s test
    PYTHONPATH=manga python3 -B ${./manga-shelf/test_vortex.py}
    runHook postCheck
  '';

  installPhase = ''
    runHook preInstall
    mkdir -p $out/share/vps-hub
    cp -R public/. $out/share/vps-hub/
    ${lib.optionalString (extraApps != []) ''
      jq --argjson extraApps ${lib.escapeShellArg (builtins.toJSON extraApps)} \
        '.apps += $extraApps' public/apps.json > "$out/share/vps-hub/apps.json"
    ''}
    ${lib.optionalString (mediaPage != null) ''
      install -Dm644 ${mediaPage} "$out/share/vps-hub/media/index.html"
    ''}
    install -Dm755 publish_roblox_result.py "$out/bin/roblox-site-result"
    substituteInPlace "$out/bin/roblox-site-result" --replace-fail '#!/usr/bin/env python3' '#!${python3}/bin/python3'
    install -Dm644 preferences.py $out/lib/vps-hub/preferences.py
    mkdir -p $out/share/manga-shelf
    cp -R manga/server.py manga/sources.py manga/public $out/share/manga-shelf/
    (cd manga/ipad && zip -X -qr "$out/share/manga-shelf/public/manga-shelf-reader.zip" "Manga Shelf Reader.swiftpm")
    runHook postInstall
  '';
}
