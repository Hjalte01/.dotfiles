{stdenvNoCC, zip}:
stdenvNoCC.mkDerivation {
  pname = "vps-hub";
  version = "0.1.0";

  # Keep deployment source tied to a reviewed commit, never a dirty worktree.
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/vps-hub";
    rev = "ee02d30428dbe1956f93995bac1f4e716f6f653e";
  };

  nativeBuildInputs = [zip];

  installPhase = ''
    runHook preInstall
    mkdir -p $out/share/vps-hub
    cp -R public/. $out/share/vps-hub/
    mkdir -p $out/share/manga-shelf
    cp -R manga/server.py manga/sources.py manga/public $out/share/manga-shelf/
    (cd manga/ipad && zip -X -qr "$out/share/manga-shelf/public/manga-shelf-reader.zip" "Manga Shelf Reader.swiftpm")
    runHook postInstall
  '';
}
