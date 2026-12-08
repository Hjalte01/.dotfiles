{stdenvNoCC, zip, lib, jq, extraApps ? [], mediaPage ? null}:
stdenvNoCC.mkDerivation {
  pname = "vps-hub";
  version = "0.1.0";

  # Keep deployment source tied to a reviewed commit, never a dirty worktree.
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/vps-hub";
    rev = "2ea207dd8c52b0605069a40dd96d281b0c128928";
  };

  nativeBuildInputs = [zip] ++ lib.optional (extraApps != []) jq;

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
    install -Dm644 preferences.py $out/lib/vps-hub/preferences.py
    mkdir -p $out/share/manga-shelf
    cp -R manga/server.py manga/sources.py manga/public $out/share/manga-shelf/
    (cd manga/ipad && zip -X -qr "$out/share/manga-shelf/public/manga-shelf-reader.zip" "Manga Shelf Reader.swiftpm")
    runHook postInstall
  '';
}
