{
  stdenv,
  nodejs_22,
  rustc,
  lld,
}:
stdenv.mkDerivation {
  pname = "photo-calendar";
  version = "1.1.0";
  src = builtins.fetchGit {
    url = "file:///home/hjalte/documents/calender";
    rev = "52cc8648737ebd6b6e92bbebd3577d1a64a3e624";
  };
  nativeBuildInputs = [rustc lld];
  nativeCheckInputs = [nodejs_22];
  buildPhase = ''
    runHook preBuild
    bash build-engine.sh
    runHook postBuild
  '';
  doCheck = true;
  checkPhase = ''
    runHook preCheck
    rustc --edition 2021 --test calendar.rs -o calendar-test
    ./calendar-test
    for script in app.js project.js scenery.js renderer.js calendar-wasm.js icloud.js; do
      node --check "$script"
    done
    node --test test/icloud.test.js
    runHook postCheck
  '';
  installPhase = ''
    runHook preInstall
    install -Dm644 -t "$out/share/photo-calendar" index.html icon.svg styles.css app.js project.js scenery.js renderer.js calendar-wasm.js
    install -Dm644 icloud.js "$out/lib/photo-calendar/icloud.js"
    runHook postInstall
  '';
}
