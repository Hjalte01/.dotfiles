{ pkgs }:
pkgs.writeShellApplication {
  name = "lps-cmd";
  runtimeInputs = with pkgs; [ coreutils fzf tmux ];
  text = ''
    # shellcheck source=/dev/null
    source ${../bash/clipboard.sh}
    catalog=${../data/lps-commands.tsv}
  '' + builtins.readFile ../scripts/lps-cmd;
}
