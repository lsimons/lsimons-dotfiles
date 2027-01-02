# opencode-sbx

[OpenCode](../opencode/README.md) in a local [Docker
Sandbox](https://docs.docker.com/sandboxes/get-started/), with GitHub Copilot and
LiteLLM. Opt-in per machine with `"opencode": {"sbx": true}`.
[sbx/README.md](../sbx/README.md) has the setup, clone and direct mode, commit signing
and secrets (also for OpenCode under `claude.sbxSecrets`). It takes the same
options as [claude-sbx](../claude-sbx/README.md).

```bash
opencode-sbx                    # sandbox for this repo, created on first use
opencode-sbx -- --continue      # arguments for opencode
opencode-sbx -- run "fix it"    # one prompt, without the full-screen interface
opencode-sbx --build            # rebuild the image; then `sbx rm` old sandboxes
opencode-sbx --sync             # list unpushed work, e.g. before `sbx rm`
```

## Configuration

Every start copies the OpenCode config installed on the host: `opencode.json`
(with the private overlay merged in), `cli.json`, `AGENTS.md`, `skills/`,
`themes/` and the context bar. OpenCode approves permission requests by itself,
since the sbx sandbox takes the place of the prompts, so the approval plugin is
left out. Deny rules and policies still apply. `opencode mini` has no such mode
and still asks. The image pins OpenCode's version; keep it at the host's.

## Model providers

Two kinds of model provider work, without a key in the sandbox:

- **GitHub Copilot** uses the `github` secret, so its account needs Copilot
  access. `"github": "gh"` works; personal access tokens do not work with
  Copilot. Pick a model with `/models`, or `-- run -m github-copilot/<model>`.
- **LiteLLM** uses `providers.litellm` (see
  [Provider credentials](../docs/MACHINE_CONFIG.md#provider-credentials-providers)) for every HTTPS provider
  in `opencode.json` with `"apiKey": "{env:LITELLM_API_KEY}"`. OpenCode gets a
  placeholder, which sbx's proxy replaces with the key in requests to that
  provider's host. sbx reads the key with `op` and keeps it for 55 minutes.

## Sessions

Sessions stay in the sandbox and are not copied to the host; `sbx rm` deletes
them.
