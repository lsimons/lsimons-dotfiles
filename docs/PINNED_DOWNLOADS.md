# Pinned downloads

What the installers fetch from upstream and then run, source in every
shell or trust as a signing key is pinned, so a compromised upstream or
download host cannot change it unnoticed
([THREAT-MODEL.md](../THREAT-MODEL.md), W1 and P1):

| What | Pin | Where |
| --- | --- | --- |
| Oh My Zsh, powerlevel10k, Bash-it | git commit, checked out detached and verified | `oh-my-zsh/`, `bash-it/` |
| Homebrew's `install.sh`, Scoop's `install.ps1` | git commit plus the file's SHA-256 | `script/install.py`, `windows/bootstrap-phase1.ps1` |
| mise, GitHub CLI, 1Password and Tailscale apt keys, 1Password debsig key | key fingerprints, checked before anything is written | `script/install.py` `APT_REPOS` |
| Lilex Nerd Font (Debian/Ubuntu) | Nerd Fonts release version plus the archive's SHA-256 | `fonts/install.py` |
| Vivaldi apt key | key fingerprint, checked before anything is written (expires 2027-02-07; see the comment there) | `vivaldi/install.py` |
| Claude Code (macOS, Linux) | release manifest signature, by the release key's fingerprint, then the binary's SHA-256 from it | `claude/install.py` |
| Claude Code (Windows) | WinGet `Anthropic.ClaudeCode` (hash in the winget-pkgs manifest) | `windows/bootstrap-phase1.ps1` |
| Terraform | version, plus tfenv's `use-gpgv` signature check against HashiCorp's key fingerprint | `terraform/install.py` |
| `gh stack` extension, memex herdr plugin | release tag (`gh extension install --pin`), tag commit (`herdr plugin install --ref`) | `gh/`, `memex/install.py` |
| mise in CI | `version:` on `jdx/mise-action` | `.github/workflows/ci.yml` |

Each pin carries a `# renovate:` comment that a custom manager in
`renovate.json` reads, so updates arrive as pull requests. Commit pins
that follow a branch have no release date for the 7-day
`minimumReleaseAge`, so Renovate opens them without the wait and never
automerges them: review the upstream diff before merging. A Renovate
bump of a commit whose file is also pinned by SHA-256 fails the
`Verify pinned downloads` CI step (`python3 script/verify_pins.py`) until
the new hash, which that step prints, is filled in by hand.

A merged pin reaches a machine on the next installer run. Checkouts
the installer made are moved to the new commit; topgrade's `shell` step,
which would pull Oh My Zsh and Bash-it to upstream HEAD, is disabled.

claude-docker is deliberately not pinned: the owner develops it and
reviews what is upstream before each install (THREAT-MODEL.md N4).
