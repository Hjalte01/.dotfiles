{ pkgs }:
let
  picker = pkgs.callPackage ./lps-cmd.nix {};
in pkgs.makeDesktopItem {
  name = "lps-cmd";
  desktopName = "lps-cmd";
  genericName = "LPS Commands";
  comment = "Find and copy PC and LPS commands for editing";
  exec = "${picker}/bin/lps-cmd";
  terminal = true;
  icon = "utilities-terminal";
  categories = [ "Utility" ];
  keywords = [ "LPS" "Commands" "Clipboard" "Games" "SSH" ];
}
