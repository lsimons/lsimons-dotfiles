#Requires -Version 7.0
<#
.SYNOPSIS
    Phase 2 bootstrap: account-coupled setup for Windows 11 (ARM64 AI-agent VM or x64 workstation).

.DESCRIPTION
    Run AFTER phase 1, after signing into GitHub and Claude, and after
    exporting the bot SSH private key from 1Password to
    ~\.ssh\id_lsimons_bot_ed25519 (with a passphrase).

    Does the things that need credentials:
      - Derive the bot SSH public key from the private key file
        (asks for the passphrase once, only when the .pub is missing)
      - Enable the Windows OpenSSH ssh-agent service (via gsudo / UAC)
      - Configure git identity + commit signing with ssh-keygen against
        that agent (not 1Password's op-ssh-sign)
      - Optionally clone a list of repos

    Same model as the AI key on macOS/Linux: the private key is a
    passphrase-protected file exported from 1Password by hand to
    ~\.ssh\id_lsimons_bot_ed25519, and an ordinary ssh-agent holds it.
    Signing then never needs a 1Password approval on this machine's screen,
    so it works from Rex/SSH sessions. The Windows agent keeps added keys
    across reboots, so the passphrase is entered once (ssh-add).

    1Password's SSH agent must be OFF (Settings > Developer): it and the
    Windows agent both want \\.\pipe\openssh-ssh-agent.

    Idempotent.

    See ../docs/AGENT_WINDOWS_SETUP.md for rationale.

.PARAMETER DryRun
    Print what would happen without making changes.

.PARAMETER GitName
    Overrides the git user.name. Default: "Leo-Bot Simons".

.PARAMETER GitEmail
    Overrides the git user.email. Default: "bot@leosimons.com".

.PARAMETER Repos
    List of GitHub repos (owner/name) to clone into ~/git. Optional.

.EXAMPLE
    PS> .\bootstrap-phase2.ps1
    PS> .\bootstrap-phase2.ps1 -Repos @('lsimons/lsimons-dotfiles','lsimons/lsimons-arch')
#>

[CmdletBinding()]
param(
  [switch]$DryRun,
  [string]$GitName    = 'Leo-Bot Simons',
  [string]$GitEmail   = 'bot@leosimons.com',
  [string]$GitDir     = 'C:\git',
  [string[]]$Repos    = @()
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

function Write-Info    { param($m) Write-Host "[INFO]    $m" -ForegroundColor Blue }
function Write-Step    { param($m) Write-Host "[STEP]    $m" -ForegroundColor Cyan }
function Write-Ok      { param($m) Write-Host "[OK]      $m" -ForegroundColor Green }
function Write-WarnMsg { param($m) Write-Host "[WARN]    $m" -ForegroundColor Yellow }
function Write-ErrMsg  { param($m) Write-Host "[ERR]     $m" -ForegroundColor Red }
function Write-Dry     { param($m) Write-Host "[DRY-RUN] $m" -ForegroundColor DarkGray }

function Invoke-Step {
  param([string]$Label, [scriptblock]$Body)
  Write-Step $Label
  if ($DryRun) { Write-Dry $Label; return }
  & $Body
}

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------

Write-Info "lsimons-dotfiles Windows bootstrap-phase2"
if ($DryRun) { Write-Dry "dry-run mode --no changes will be made" }

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  throw "Required command not found: git --run bootstrap-phase1.ps1 first"
}

# ---------------------------------------------------------------------------
# SSH key
# ---------------------------------------------------------------------------

$sshDir = Join-Path $env:USERPROFILE '.ssh'
$keyPath    = Join-Path $sshDir 'id_lsimons_bot_ed25519'
$pubkeyPath = "$keyPath.pub"

# Windows' own OpenSSH, not Git for Windows' (msys) copies: only these talk
# to the Windows ssh-agent named pipe.
$winOpenSsh = Join-Path $env:SystemRoot 'System32\OpenSSH'
$sshKeygen  = Join-Path $winOpenSsh 'ssh-keygen.exe'
$sshAdd     = Join-Path $winOpenSsh 'ssh-add.exe'
foreach ($exe in $sshKeygen, $sshAdd) {
  if (-not (Test-Path $exe)) {
    throw "$exe not found. Install the Windows 'OpenSSH Client' optional feature."
  }
}

if (-not $DryRun -and -not (Test-Path $keyPath)) {
  throw "$keyPath does not exist. Export the bot SSH key from 1Password (with a passphrase) to that path, then re-run."
}

Invoke-Step "Derive the bot SSH public key $pubkeyPath" {
  if (Test-Path $pubkeyPath) {
    Write-Ok "$pubkeyPath already exists"
    return
  }
  Write-Info "ssh-keygen asks for the key's passphrase"
  $pubkey = & $sshKeygen -y -f $keyPath
  if ($LASTEXITCODE -ne 0 -or -not $pubkey) {
    throw "Could not derive the public key from $keyPath (wrong passphrase?)"
  }
  Set-Content -Path $pubkeyPath -Value $pubkey -Encoding ascii -NoNewline
  Write-Ok "wrote $pubkeyPath"
}

# ---------------------------------------------------------------------------
# Windows OpenSSH ssh-agent
# ---------------------------------------------------------------------------

Invoke-Step "Enable the Windows OpenSSH ssh-agent service" {
  $svc = Get-Service ssh-agent
  if ($svc.StartType -eq 'Automatic' -and $svc.Status -eq 'Running') {
    Write-Ok "ssh-agent service already automatic and running"
    return
  }
  if (-not (Get-Command gsudo -ErrorAction SilentlyContinue)) {
    throw "gsudo not found (phase 1 installs it). Or run as admin: Set-Service ssh-agent -StartupType Automatic; Start-Service ssh-agent"
  }
  gsudo pwsh -NoProfile -Command 'Set-Service ssh-agent -StartupType Automatic; Start-Service ssh-agent'
  if ($LASTEXITCODE -ne 0) {
    throw "Could not start the ssh-agent service. Is 1Password's SSH agent still on (Settings > Developer)? It holds the same named pipe."
  }
  Write-Ok "ssh-agent service automatic and running"
}

Invoke-Step "Check the bot SSH private key is in the agent" {
  $fingerprint = (& $sshKeygen -lf $pubkeyPath) -split ' ' | Select-Object -Index 1
  $loaded = & $sshAdd -l 2>$null
  if ($loaded -match [regex]::Escape($fingerprint)) {
    Write-Ok "key $fingerprint is in the agent"
  } else {
    Write-WarnMsg "key not in the agent yet. Run once (asks for the passphrase; the agent keeps it across reboots):"
    Write-WarnMsg "  & '$sshAdd' '$keyPath'"
  }
}

# ---------------------------------------------------------------------------
# Git config
# ---------------------------------------------------------------------------

Invoke-Step "Configure git identity and SSH commit signing" {
  git config --global user.name       $GitName
  git config --global user.email      $GitEmail
  git config --global user.signingkey $pubkeyPath
  $allowedSigners = Join-Path $sshDir 'allowed_signers'
  $pubkeyContent  = Get-Content $pubkeyPath -Raw
  Set-Content -Path $allowedSigners -Value "$GitEmail $pubkeyContent" -Encoding ascii -NoNewline

  git config --global gpg.format                 ssh
  git config --global gpg.ssh.program            $sshKeygen
  git config --global gpg.ssh.allowedSignersFile $allowedSigners
  git config --global commit.gpgsign             true
  git config --global tag.gpgsign                true
  git config --global init.defaultBranch         main
  git config --global push.default               simple
  git config --global push.followTags            true
  git config --global core.autocrlf              input
  git config --global pull.rebase                false
  # From git/config.template on macOS and Linux.
  git config --global push.autoSetupRemote       true
  git config --global alias.st 'status'
  git config --global alias.co 'checkout'
  git config --global alias.br 'branch'
  git config --global alias.ci 'commit'
  git config --global alias.pu 'push'
  git config --global alias.pl 'pull'
  git config --global alias.ss 'stash save'
  git config --global alias.lg "log --graph --pretty=format:'%Cred%h%Creset -%C(yellow)%d%Creset %s %Cgreen(%cr) %C(bold blue)<%an>%Creset' --abbrev-commit"

  Write-Ok "git identity: $GitName <$GitEmail>"
  Write-Ok "allowed signers: $allowedSigners"
  Write-Ok "git will sign commits with $sshKeygen via the Windows ssh-agent"
}

# ---------------------------------------------------------------------------
# Claude settings
# ---------------------------------------------------------------------------

Invoke-Step "Install Claude Code settings (CLAUDE.md, skills, settings.json)" {
  $installer = Join-Path $scriptDir 'install-claude-settings.ps1'
  & $installer
  if ($LASTEXITCODE -ne 0) {
    throw "install-claude-settings.ps1 failed with exit code $LASTEXITCODE"
  }
}

# ---------------------------------------------------------------------------
# Optional repo clones
# ---------------------------------------------------------------------------

if ($Repos.Count -gt 0) {
  Invoke-Step "Clone repos into $GitDir\<owner>\<repo>" {
    foreach ($repo in $Repos) {
      $parts = $repo -split '/'
      if ($parts.Count -ne 2) {
        Write-WarnMsg "skipping malformed repo spec '$repo' (expected owner/name)"
        continue
      }
      $owner, $name = $parts
      $ownerDir = Join-Path $GitDir $owner
      $target   = Join-Path $ownerDir $name

      if (Test-Path $target) { Write-Ok "already cloned: $owner/$name"; continue }
      if (-not (Test-Path $ownerDir)) {
        New-Item -ItemType Directory -Force -Path $ownerDir | Out-Null
      }

      Write-Info "cloning $repo -> $target"
      gh repo clone $repo $target
      if ($LASTEXITCODE -ne 0) { Write-WarnMsg "gh repo clone failed for $repo" }
    }
  }
}

# ---------------------------------------------------------------------------
# Done
# ---------------------------------------------------------------------------

Write-Host ""
Write-Ok "Phase 2 complete."
Write-Info ""
Write-Info "Verify commit signing with:"
Write-Info "  cd <a repo>"
Write-Info "  git commit --allow-empty -m 'test: signing'"
Write-Info "  git log --show-signature -1"
Write-Info ""
Write-Info "You can now switch Simplewall to alert mode."
Write-Info ""
Write-Info "Then run:  .\bootstrap-phase3.ps1"
