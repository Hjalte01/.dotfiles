{ pkgs }:

pkgs.writeShellScriptBin "roblox-cloud" ''
  exec ${pkgs.python3}/bin/python3 ${../scripts/roblox-cloud.py} "$@"
''
