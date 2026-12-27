{buildNpmPackage}:
buildNpmPackage {
  pname = "cookbook";
  version = "1.0.0";
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/hjaltes-cookbook";
    rev = "d03bae8ce836e519f5b6e2e44ef4daa5d75b0c42";
  };
  patches = [ ./hub-history/cookbook.patch ];
  npmDepsFetcherVersion = 2;
  npmDepsHash = "sha256-liUJ/0E2FXW0VwijuzrRJANZA2obqzzAcFLEEkSv2TY=";
  VITE_BASE_PATH = "/cookbook/";
  installPhase = ''
    runHook preInstall
    mkdir -p $out/share/cookbook
    cp -R dist/. $out/share/cookbook/
    runHook postInstall
  '';
}
