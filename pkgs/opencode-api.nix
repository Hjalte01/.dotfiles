{
  writeShellScriptBin,
  opencode,
  jq,
  coreutils,
}: let
  # The bundled catalog predates both PC defaults. Declare their capabilities
  # so a fresh or offline model cache can still resolve them.
  model = name: extraInputs: {
    inherit name;
    reasoning = true;
    attachment = true;
    tool_call = true;
    temperature = false;
    modalities = {
      input = ["text" "image" "pdf"] ++ extraInputs;
      output = ["text"];
    };
    limit = {
      context = 1050000;
      input = 922000;
      output = 128000;
    };
  };
in
  writeShellScriptBin "opencode-api" ''
    set -e
    if [[ "$#" -eq 1 && "$1" =~ ^(-h|--help|-v|--version)$ ]]; then
      exec ${opencode}/bin/opencode "$@"
    fi
    if [[ -z "''${OPENAI_API_KEY:-}" && -r "$HOME/.api_key_gpt" ]]; then
      OPENAI_API_KEY="$(< "$HOME/.api_key_gpt")"
    fi
    if [[ -z "''${OPENAI_API_KEY:-}" ]]; then
      printf '%s\n' 'opencode-api: set OPENAI_API_KEY or configure ~/.api_key_gpt' >&2
      exit 1
    fi
    export OPENAI_API_KEY
    # Inline credentials take precedence over OpenCode's saved OAuth and API accounts.
    OPENCODE_AUTH_CONTENT="$(${jq}/bin/jq -nc '{openai: {type: "api", key: env.OPENAI_API_KEY}}')"
    export OPENCODE_AUTH_CONTENT
    export OPENCODE_CONFIG_CONTENT='${builtins.toJSON {
      enabled_providers = ["openai"];
      disabled_providers = [];
      model = "openai/gpt-6.3-astra";
      small_model = "openai/gpt-6.2-sol";
      provider.openai.models = {
        "gpt-6.3-astra" = model "GPT-6.3 Astra" ["audio"];
        "gpt-6.2-sol" = model "GPT-6.2 Sol" [];
      };
      provider.openai.env = ["OPENAI_API_KEY"];
      provider.openai.options.baseURL = "https://api.openai.com/v1";
    }}'
    # Codex can make the home directory read-only. Keep SQLite and locks
    # private to this invocation, without changing its network permissions.
    if [[ ! -w "$HOME" && ! -w "''${XDG_DATA_HOME:-$HOME/.local/share}" ]]; then
      session="$(${coreutils}/bin/mktemp -d -t opencode-api.XXXXXXXXXX)"
      trap '${coreutils}/bin/rm -rf -- "$session"' EXIT
      export XDG_DATA_HOME="$session/data" XDG_STATE_HOME="$session/state"
      ${opencode}/bin/opencode --pure "$@"
    else
      exec ${opencode}/bin/opencode --pure "$@"
    fi
  ''
