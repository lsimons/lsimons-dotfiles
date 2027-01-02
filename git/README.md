# Git

Git with credential helpers, git-filter-repo and Git LFS (installed and
initialized). If signing through 1Password fails, see
[1password](../1password/README.md#commit-signing-fails-on-linux); for the AI
signing key, see [ssh](../ssh/README.md#ai-commits-fail-to-sign-over-ssh-on-linux).

## Commit signing (`git.sign`)

Commits are signed unless a machine sets `"git": {"sign": false}`. That is
for machines that hold no signing key at all; with signing on and no key,
every commit fails.

## Credential helpers (`git.gitlabHosts`)

HTTPS remotes authenticate through the CLI that already holds a login:
`gh auth git-credential` is the default helper and answers for github.com
(and any host `gh auth login` was run for); each host in `git.gitlabHosts`
gets `glab auth git-credential`, so run `glab auth login --hostname <host>`
once per machine. `machines/default.json` lists `gitlab.com`; a machine
that uses a self-hosted GitLab overrides the list:

```json
{
  "git": {
    "gitlabHosts": ["gitlab.com", "gitlab.example.internal"]
  }
}
```

Both CLIs keep their token in the system keyring where one is reachable
(macOS Keychain, Secret Service on Linux) and fall back to a mode-0600
config file on a headless box. Azure DevOps is the exception: it needs
Entra ID OAuth, so `dev.azure.com` is scoped to Git Credential Manager,
written only where GCM is installed (Homebrew; mise on Debian and
Ubuntu, which have no package), with `credentialStore = secretservice` on Linux because GCM
refuses to run there without a store named.
