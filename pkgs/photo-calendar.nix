{stdenvNoCC, nodejs_22}:
stdenvNoCC.mkDerivation {
  pname = "photo-calendar";
  version = "1.0.0";
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/calender";
    rev = "0138bf73be4a17af6d2a7caa27804e31193083c8";
  };
  nativeCheckInputs = [nodejs_22];
  doCheck = true;
  checkPhase = ''
    runHook preCheck
    for script in app.js project.js scenery.js icloud.js; do
      node --check "$script"
    done
    node --test test/icloud.test.js
    runHook postCheck
  '';
  installPhase = ''
    runHook preInstall
    install -Dm644 -t "$out/share/photo-calendar" index.html icon.svg styles.css app.js project.js scenery.js
    install -Dm644 icloud.js "$out/lib/photo-calendar/icloud.js"
    runHook postInstall
  '';
}
