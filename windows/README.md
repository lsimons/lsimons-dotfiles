# windows/

Windows 11 bootstrap. Written for the ARM64 AI-agent sandbox VM (UTM on
Apple Silicon); verified to also work unchanged on an x64 workstation — see
[Personal machine variant](#personal-machine-variant).

For the rationale (why native-only, why these tools, constraints), see
[../docs/AGENT_WINDOWS_SETUP.md](../docs/AGENT_WINDOWS_SETUP.md).

## Files

| File | Purpose |
|---|---|
| `bootstrap-phase1.ps1` | Unattended setup: winget + Scoop + registry + profiles + Claude Code |
| `bootstrap-phase2.ps1` | Credential-coupled setup: SSH key + git signing + optional repo clones |
| `bootstrap-phase3.ps1` | mise-managed runtimes and CLI tools (node, python, go, rust, …) |
| `debloat.ps1` | Remove Win11 preinstalled bloat: OneDrive + personal (consumer) Teams |
| `paretosecurity-tune.ps1` | Make Pareto Security green on this VM: screensaver resume-password + disable the BitLocker check |
| `packages.winget.yaml` | Declarative winget manifest (GUI / MSI apps) |
| `scoopfile.json` | Declarative Scoop manifest (CLI toolchain) |
| `Microsoft.PowerShell_profile.ps1` | PowerShell profile (copied into `$PROFILE` paths) |
| `WindowsTerminal-settings.json` | Windows Terminal settings (copied into LocalState) |
| `Zed-settings.json` | Zed settings for this VM (copied into `%APPDATA%\Zed`; the LSD Warm theme, panel layout and Quarto file type from `zed/settings.json.base`) |

## Prereqs

- Fresh Windows 11 (ARM64 in UTM, or x64 on bare metal), local account, updates applied
- `winget --version` works
- You have a browser (Vivaldi) to complete OAuth flows

## Run

### Phase 0 — unblock the scripts (once)

Fresh Windows 11 blocks unsigned scripts by default, and any file extracted
from a downloaded ZIP carries a Mark-of-the-Web that makes `RemoteSigned`
refuse it too. Fix both in one shot from the `windows\` directory:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned -Force
Get-ChildItem -Recurse | Unblock-File
```

Or bypass per-invocation (no permanent policy change):

```powershell
powershell -ExecutionPolicy Bypass -File .\bootstrap-phase1.ps1
```

If you `git clone` the repo instead of downloading a ZIP, the Mark-of-the-Web
doesn't apply and `Set-ExecutionPolicy RemoteSigned` alone is enough.

### Phase 1 — unattended

From a **non-admin** PowerShell (5.1 is fine; pwsh 7 installs during this phase):

```powershell
cd ~\git\lsimons-dotfiles\windows
.\bootstrap-phase1.ps1
```

Preview first with `-DryRun`. Useful flags when iterating:

```powershell
.\bootstrap-phase1.ps1 -DryRun
.\bootstrap-phase1.ps1 -SkipWinget
.\bootstrap-phase1.ps1 -SkipScoop
.\bootstrap-phase1.ps1 -SkipClaude
```

winget will prompt for UAC once when it needs to install a machine-wide
package (Git for Windows, Simplewall, PowerShell 7). That's expected.

### Manual steps (between phases)

These cannot be scripted:

1. Launch **Windows Terminal** once so its LocalState directory is created,
   then re-run `bootstrap-phase1.ps1` to drop the settings file in place.
2. Sign in to **1Password** (Secret Key + passkey). Leave its SSH agent
   **off** (*Settings → Developer → Use the SSH agent*): phase 2 uses the
   Windows OpenSSH agent, which needs the same named pipe. Export the bot
   SSH key (private, with a passphrase) to `~\.ssh\id_lsimons_bot_ed25519`.
3. Sign in to **Vivaldi** with the bot account.
4. `gh auth login` — OAuth flow in the browser.
5. `claude` → `/login` — OAuth flow in the browser.
6. Run `.\paretosecurity-tune.ps1` to apply the two VM-specific fixes needed to
   reach green: the screensaver resume-password, and disabling the BitLocker
   check (no TPM on this VM). Then run **Pareto Security** and remediate any
   remaining checks. Both fixes are idempotent.
7. Configure **Simplewall** rules, then switch to alert mode.

### Phase 2 — credentials

Commit signing works like the AI key on macOS/Linux: the private key is a
passphrase-protected file on disk, held by an ordinary ssh-agent (here the
Windows OpenSSH Authentication Agent service), and git signs with
`C:\Windows\System32\OpenSSH\ssh-keygen.exe` rather than 1Password's
`op-ssh-sign`. So signing never waits on a 1Password approval on this
machine's screen, and works from Rex or SSH sessions.

Phase 2 no longer needs 1Password: it derives the `.pub` from the private
key file (asking for the passphrase once, only when the `.pub` is missing).

From **pwsh 7** (`pwsh`), with the private key exported:

```powershell
cd ~\git\lsimons-dotfiles\windows
.\bootstrap-phase2.ps1
```

Phase 2 enables the `ssh-agent` service through gsudo (one UAC prompt).
Then add the key once; the Windows agent keeps it across reboots:

```powershell
& C:\Windows\System32\OpenSSH\ssh-add.exe ~\.ssh\id_lsimons_bot_ed25519
```

Use Windows' `ssh-add.exe`, not Git for Windows' copy in `usr\bin`, which
can't reach the agent's named pipe.

Optional flags:

```powershell
.\bootstrap-phase2.ps1 -DryRun
.\bootstrap-phase2.ps1 -Repos @('lsimons/lsimons-dotfiles','lsimons/lsimons-arch')
```

### Phase 3 — mise runtimes

```powershell
cd ~\git\lsimons-dotfiles\windows
.\bootstrap-phase3.ps1
```

Tools that are not yet available for Windows/ARM64 via mise will warn and be skipped.
On x64 they all install.

Phase 3 also installs the `toolbelt/` topic's mise tools (ast-grep,
shellcheck, shfmt, hyperfine, typst, cloudflared, age) and the `glab/` and
`quarto/` topics' tools. The rest of the toolbelt comes from
`scoopfile.json`: ripgrep, fd, bat, yq, tokei, and pandoc. pandoc comes from
Scoop because mise's pandoc on ARM64 installs only `pandoc.wasm`, with no
`pandoc.exe`, and still reports success. socat has no Windows build. On
ARM64, shellcheck, shfmt, age, cloudflared and Quarto have only x64 builds,
which run under emulation. `tests/test_windows_bootstrap.py` fails when a
toolbelt tool is missing from both lists.

uv comes from mise's github backend (`github:astral-sh/uv`), not the
registry's aqua backend. The aqua registry entry sets
`windows_arm_emulation`, so on ARM64 it installs uv's x86_64 build, which
is about 2x slower to start and 3x slower to resolve here, and which picks
x86_64 Pythons for `uv python install`. The native uv picks aarch64
Pythons; ask for `cpython-3.13-windows-x86_64` (for example) when a
project needs wheels that have no `win_arm64` build. The cost: aqua
requires an attestation signed by uv's `release.yml`, while the github
backend accepts any GitHub attestation from `astral-sh/uv`, and requires
one only because phase 3 sets `attestations_since`. Phase 3 also removes
an older `uv` (aqua) request from the global config.

Like the `node/` topic on macOS and Linux, phase 3 pins node to 24, the
last major that bundles corepack, and enables pnpm through corepack at the
version `node/install.py` pins. It also sets npm's and pnpm's 7-day
release-age window and finishes with
`mise lock --global --platform windows-<arch>`, which checksum-locks every
global mise tool (ccusage from phase 2 included) in `~/.config/mise/mise.lock`.
From then on `mise use -g` and `mise upgrade` (topgrade) keep that file
current.

### Personal machine variant

The same scripts work on a real x64 workstation (verified 2026-09 on a fresh
Windows 11 Pro install). Everything in phases 1–3 runs unchanged; only the
identity-coupled manual steps differ:

- **Skip `paretosecurity-tune.ps1`.** A real machine has a TPM, so the
  BitLocker check applies — leave every Pareto check enabled and remediate
  until green.
- Sign in to Vivaldi, GitHub, Claude, and 1Password as **yourself**, not the bot.
- Run phase 2 with your own identity instead of the bot defaults, otherwise
  commits are authored as the bot and signed with the bot key:

  ```powershell
  .\bootstrap-phase2.ps1 `
    -GitName    'Leo Simons' `
    -GitEmail   'mail@leosimons.com'
  ```

  Export your own private key to `~\.ssh\id_lsimons_bot_ed25519`: phase 2
  always uses that path (and derives the `.pub` next to it). The filename is
  misleading on a personal machine but the contents are your key. Runs of
  `git commit` and `git log --show-signature` in Verify below confirm which
  key is in use.

### Debloat (optional)

Remove the two apps Windows 11 auto-installs and pins for a personal account —
OneDrive and the **personal** ("Chat") Teams app. The work/school Teams client
(`Microsoft.Teams` under Program Files) is left untouched.

```powershell
cd ~\git\lsimons-dotfiles\windows
.\debloat.ps1 -DryRun     # preview
.\debloat.ps1             # per-user removal (run as admin to also deprovision)
```

The OneDrive step warns and pauses if Known Folder Move has redirected your
Desktop/Documents/Pictures into OneDrive — download those files locally first,
or you'll lose access to online-only copies.

### Rex server (optional, manual)

Serve [Rex](https://superlogical.com/rex) on the tailnet so the Rex app on
another machine (e.g. the host Mac) can open terminals here. Not scripted;
this is the Windows counterpart of what `rex/install.py` does on Linux
with `remoteAccess.rex`, using the same `<host>-rex` device name. Upstream
docs: [installation](https://www.superlogical.com/rex/docs/windows/installation.md),
[running](https://www.superlogical.com/rex/docs/windows/running.md),
[remote access](https://www.superlogical.com/rex/docs/linux/remote-access.md#windows).

1. Install the server (admin pwsh). It lands in `%ProgramFiles%\Rex Server`
   and on the system PATH, but nothing starts yet. Open a new terminal after.
   The docs also offer WinGet.

   The MSI is not Authenticode-signed yet (the upstream docs say so), so
   there is no signer to check. Install a pinned build instead of
   `stable/latest`, and only once its SHA-256 matches the one recorded
   here; the snippet stops before `msiexec` otherwise. The pinned build is
   `stable/fd6318a2a8b1aeb29f554dc25d55aaaa8febbdb0`, the build
   `stable/latest` redirected to on 2026-12-12. To move to a newer one,
   take the build path from the `Location` of
   `curl -sI https://blob.superlogical.com/download/rex/stable/latest/rex-windows-amd64.msi`,
   download both MSIs and record their hashes here.

   ```powershell
   $arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'amd64' }
   $expected = @{
     amd64 = 'df911ac7d8438b6e5a10acfeb6f3a6229d8df5b887229c4cc6f329d996cb5a8b'
     arm64 = 'd8b35312eaacbdaef22020ce91b02e204af7556fd5908e05909628187d1675c4'
   }[$arch]
   $msi = "$env:TEMP\rex-windows-$arch.msi"
   Invoke-WebRequest "https://blob.superlogical.com/download/rex/stable/fd6318a2a8b1aeb29f554dc25d55aaaa8febbdb0/rex-windows-$arch.msi" -OutFile $msi
   $actual = (Get-FileHash $msi -Algorithm SHA256).Hash.ToLowerInvariant()
   if ($actual -ne $expected) { Remove-Item $msi; throw "Rex MSI SHA-256 mismatch: got $actual, expected $expected" }
   (Get-AuthenticodeSignature $msi).Status   # NotSigned today; once Rex is signed, expect Valid
   msiexec /i $msi /qn
   ```

2. Create a Tailscale auth key (admin console → Settings → Keys). Tick
   **Pre-approved**, otherwise the tailnet's device approval makes you
   approve the node by hand. Save it to a file: a Windows Service has no
   stdin, so the key can't be passed any other way.

3. Install the server as a boot-time Windows Service (admin pwsh). It runs
   as your own account and keeps running while nobody is signed in. Flags
   after `--` are stored and used on every start; re-running replaces them.
   `--listen` is refused on Windows (use `--extra-listen` to add endpoints).

   ```powershell
   rex server install -- --tailscale --tailscale-hostname win-ai-rex `
     --tailscale-auth-key-file C:\Users\<you>\rex-ts-key.txt
   ```

   The key is only used to register the node; its identity is then kept in
   `%LocalAppData%\rex\tsnet`. But the flag is stored with the others, and
   `rex server run` fails at startup if the file is missing ("reading
   tailscale auth key: ... cannot find the file", service exit 1066), which
   shows up at the next reboot. So once the node shows up in the tailnet,
   re-run the install without the key flag, start it, and only then delete
   the key file:

   ```powershell
   rex server install -- --tailscale --tailscale-hostname win-ai-rex
   Start-Service RexServer-*
   ```

   The auth key expiring later doesn't matter, but the node's own key
   expires (180 days by default): to avoid re-authenticating, use **Disable
   key expiry** on the machine in the Tailscale admin console.

4. If Simplewall is in whitelist mode, allow
   `C:\Program Files\Rex Server\rex.exe`.

5. On the Mac: Rex → **Add Remote Host…** →
   `https://win-ai-rex.<tailnet>.ts.net`.

Notes:

- Every PowerShell started from Rex prints *"Attempting to perform the
  InitializeDefaultDrives operation on the 'FileSystem' provider failed."*
  The cause is the UTM shared folder (`Z:`, WebDAV via `spice-webdavd`),
  which PowerShell can't initialize from the service's session 0. Harmless:
  the shell works and `Z:` is still readable. To avoid it, remove the shared
  folder in UTM, or run the server at sign-in instead of as a service
  (`rex server uninstall` as admin, then `rex server install --user -- ...`;
  no admin needed, but the server stops when you sign out). The `--user`
  variant is untested here.
- A Rex terminal sets `TERM_PROGRAM=rex` and `REX_BLOCK`.
- Alternative without Tailscale: SSH (`ssh://<user>@<vm-ip>` in the Mac app).
  Needs Microsoft's OpenSSH Server, the network set to Private (the sshd
  firewall rule only allows Private), and for an admin account the key in
  `C:\ProgramData\ssh\administrators_authorized_keys`.
- Remove with `rex server uninstall` (admin) before uninstalling the MSI.
  Config is `%AppData%\rex\init.lua`, state and logs `%LocalAppData%\rex`.

### Keep tools up to date

`topgrade` (installed via Scoop) updates everything in one shot — Scoop packages,
winget packages, and mise-managed runtimes and tools. ccusage (for the Claude
status line) is a mise npm tool pinned to a major, so the mise step upgrades it.
topgrade's `node` and `pnpm` steps update globals installed by hand, inside the
7-day release-age window that `bootstrap-phase3.ps1` sets for npm
(`min-release-age`, days) and pnpm (`minimum-release-age`, minutes). The window
also applies to `npm install` / `pnpm install` in any project:

```powershell
topgrade
```

After a major self-update (v17 to v18, for example) topgrade stops once
at a "Continue?" prompt listing the breaking changes, and reads the answer
from the console, not stdin. For an unattended run, set
`$env:TOPGRADE_SKIP_BRKC_NOTIFY = 'true'` and pass `-y --no-ask-retry`.

### Verify

```powershell
# Tools on PATH
git --version ; gh --version ; op --version ; claude --version ; scoop --version

# PowerShell profile loaded
$PROFILE.CurrentUserAllHosts

# Commit signing works
cd ~\git\lsimons-dotfiles
git commit --allow-empty -m 'test: signing'
git log --show-signature -1
```

## WSL2 (x64 workstation)

On a bare-metal x64 machine WSL2 works, and the same dotfiles install
inside an Ubuntu distro there (`wsl --install -d Ubuntu-24.04`). The
Linux side is documented in [../docs/WSL_UBUNTU_SETUP.md](../docs/WSL_UBUNTU_SETUP.md);
the Windows side needs two things this directory provides:

- **`npiperelay`** (in `scoopfile.json`, extras bucket). The Linux
  `1password` topic uses it, with socat, to bridge the Windows 1Password
  SSH agent into `~/.1password/agent.sock` inside WSL, as a systemd user
  service. Without it the topic warns and skips the bridge.
- **1Password's SSH agent enabled** in the Windows app (Settings →
  Developer → "Use the SSH agent"). This conflicts with phase 2's Windows
  ssh-agent (same named pipe): pick one per machine. The 1Password CLI installed by
  phase 1 (`op.exe`) is what `op` inside WSL runs, so biometric unlock
  works there too.

Inside WSL, `git` signs through `ssh-keygen` against that bridged agent
rather than through `op-ssh-sign`, which only ships with the desktop app.

## Config files from the topics

The Windows files are maintained separately, not generated from the
macOS/Linux topics. They take from the topics what applies on Windows,
and are brought back in line by hand:

| Topic config | On Windows |
|---|---|
| `micro/`, `zed/` theme | Copied as-is by phase 1 |
| `zed/settings.json.base` | Look, panel layout, `.qmd` as Markdown in `Zed-settings.json`. Not the agent/model/Copilot settings or the terminal `PATH` |
| `zed/keymap.json.symlink` | Not used: its one binding is the macOS `` cmd-` `` |
| `topgrade/topgrade.toml.symlink` | `gem`/`skills` disabled, `ask_retry`, `cleanup` in `topgrade.toml`. Not the containers, shell, brew or agent-skills settings, nor the uv tools pre-command |
| `git/config.template` | Phase 2 sets the same settings and aliases with `git config --global`. Credentials stay with Git for Windows' Credential Manager; the profile sets `GIT_EDITOR` |
| `python/pythonrc.symlink` | Not used: it imports `readline`, which Windows CPython lacks. The profile sets `PYTHON_HISTORY` to the same XDG state file |
| `ssh/config.symlink` | Not used: it configures the 1Password agent socket, a warning Windows OpenSSH 9.5 does not have, and agent forwarding to personal hosts |
| `mise/miserc.toml.symlink` | Not used: it only ignores Omarchy's system mise config |

## Idempotency

Re-running either phase is safe. Each step checks before acting. File writes
are hash-compared so unchanged files don't get rewritten.

## Caveats

- **No WSL2, no Docker, no Podman on the ARM64 VM.** Apple Silicon M2 doesn't
  expose nested virtualization, and even M3+ only exposes it for Linux guests.
  This VM cannot run WSL2 regardless of effort spent trying. Run a separate
  Linux UTM VM if you need containers. (Not a constraint on bare-metal x64,
  where WSL2 works — see above — but the scripts don't install any of
  these either way.)
- **winget package IDs** may drift over time. If `winget configure` fails
  with "no package found", update the `id:` in `packages.winget.yaml`.
- **Scoop refuses to run as admin.** Phase 1 enforces this — it throws if
  started elevated.
- Windows Terminal settings file is **copied, not symlinked**. Windows
  symlinks need Developer Mode (admin to enable) so a copy is the simpler
  trade-off. Re-run phase 1 to resync after editing.
