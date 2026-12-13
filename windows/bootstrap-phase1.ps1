#Requires -Version 5.1
<#
.SYNOPSIS
    Phase 1 bootstrap for Windows 11 (ARM64 AI-agent VM or x64 workstation).

.DESCRIPTION
    Unattended setup. No sign-ins required --account-coupled work lives in
    bootstrap-phase2.ps1. Runs as the regular user; winget may prompt for
    UAC when a package needs machine-wide install.

    Idempotent: re-running is safe. Each step checks before acting.

    See ../docs/AGENT_WINDOWS_SETUP.md for rationale.

.PARAMETER DryRun
    Print what would happen without making changes.

.PARAMETER SkipWinget
    Skip the winget configure step (useful when iterating on Scoop only).

.PARAMETER SkipScoop
    Skip the Scoop install + import step.

.PARAMETER SkipClaude
    Skip the Claude Code install step.

.EXAMPLE
    PS> .\bootstrap-phase1.ps1
    PS> .\bootstrap-phase1.ps1 -DryRun
#>

[CmdletBinding()]
param(
  [switch]$DryRun,
  [switch]$SkipWinget,
  [switch]$SkipScoop,
  [switch]$SkipClaude,
  [switch]$AllowElevated,
  [string]$GitDir = 'C:\git'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$dotfilesRoot = Split-Path -Parent $scriptDir

function Write-Info    { param($m) Write-Host "[INFO]    $m" -ForegroundColor Blue }
function Write-Step    { param($m) Write-Host "[STEP]    $m" -ForegroundColor Cyan }
function Write-Ok      { param($m) Write-Host "[OK]      $m" -ForegroundColor Green }
function Write-WarnMsg { param($m) Write-Host "[WARN]    $m" -ForegroundColor Yellow }
function Write-ErrMsg  { param($m) Write-Host "[ERR]     $m" -ForegroundColor Red }
function Write-Dry     { param($m) Write-Host "[DRY-RUN] $m" -ForegroundColor DarkGray }

function Test-Admin {
  $id = [Security.Principal.WindowsIdentity]::GetCurrent()
  (New-Object Security.Principal.WindowsPrincipal($id)).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Invoke-Step {
  param([string]$Label, [scriptblock]$Body)
  Write-Step $Label
  if ($DryRun) { Write-Dry  $Label; return }
  & $Body
}

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------

Write-Info "lsimons-dotfiles Windows bootstrap-phase1"
Write-Info "Dotfiles root: $dotfilesRoot"
if ($DryRun) { Write-Dry "dry-run mode --no changes will be made" }

$isElevated = Test-Admin
if ($isElevated) {
  Write-WarnMsg "This PowerShell session is elevated (token has Administrators group active)."
  Write-WarnMsg "Scoop refuses to install from an elevated session; winget will self-elevate anyway."
  if (-not $AllowElevated -and -not $DryRun) {
    Write-ErrMsg ""
    Write-ErrMsg "Refusing to continue elevated. Two options:"
    Write-ErrMsg "  (a) Open a non-admin PowerShell:"
    Write-ErrMsg "      Start menu -> type PowerShell -> left-click (NOT Run as admin)"
    Write-ErrMsg "      Verify elevation is off with:"
    Write-ErrMsg '        $p = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())'
    Write-ErrMsg '        $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)    # must print False'
    Write-ErrMsg "  (b) Re-run with -AllowElevated to continue without Scoop:"
    Write-ErrMsg "      .\bootstrap-phase1.ps1 -AllowElevated"
    throw "Elevated session detected. See guidance above."
  }
  if ($AllowElevated) {
    Write-WarnMsg "-AllowElevated set: will skip Scoop install/import, continue with the rest."
    $SkipScoop = $true
  }
}

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
  throw "winget not found. Install 'App Installer' from the Microsoft Store and retry."
}

# UAC sanity check: some Windows 11 ARM ISOs ship with EnableLUA=0 baked in.
# When UAC is off, an admin account cannot spawn a filtered (standard-user)
# token -- every session runs elevated, which breaks Scoop.
$uacPath = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System'
$enableLua = (Get-ItemProperty -Path $uacPath -Name EnableLUA -ErrorAction SilentlyContinue).EnableLUA
if ($enableLua -eq 0) {
  Write-WarnMsg "UAC is disabled (EnableLUA=0). This is not Windows default."
  Write-WarnMsg "Every session for an admin account runs elevated -- Scoop will refuse to install."
  Write-WarnMsg "Re-enable UAC (requires admin + reboot):"
  Write-WarnMsg "  Set-ItemProperty -Path '$uacPath' -Name EnableLUA -Value 1"
  Write-WarnMsg "  Restart-Computer"
  if (-not $AllowElevated -and -not $DryRun) {
    throw "UAC disabled. Re-enable and reboot, or re-run with -AllowElevated."
  }
}

# ---------------------------------------------------------------------------
# User-scope registry tweaks (no admin needed)
# ---------------------------------------------------------------------------

function Set-RegistryValue {
  param($Path, $Name, $Value, $Type = 'DWord')
  if ($DryRun) {
    Write-Dry "set $Path\$Name = $Value ($Type)"
    return
  }
  if (-not (Test-Path $Path)) { New-Item -Path $Path -Force | Out-Null }
  New-ItemProperty -Path $Path -Name $Name -Value $Value -PropertyType $Type -Force | Out-Null
}

Invoke-Step "Apply UI tweaks (light mode, file extensions, hidden files, accent color)" {
  # Light mode: apps and system
  $personalize = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
  Set-RegistryValue -Path $personalize -Name 'AppsUseLightTheme'   -Value 1
  Set-RegistryValue -Path $personalize -Name 'SystemUsesLightTheme' -Value 1

  # Explorer: show hidden, show extensions, show full paths in title
  $advanced = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced'
  Set-RegistryValue -Path $advanced -Name 'Hidden'          -Value 1
  Set-RegistryValue -Path $advanced -Name 'HideFileExt'     -Value 0
  Set-RegistryValue -Path $advanced -Name 'ShowSuperHidden' -Value 0
  Set-RegistryValue -Path $advanced -Name 'LaunchTo'        -Value 1   # Open to: This PC

  # Distinct accent colour --bright green to signal "sandbox VM"
  # Format is ABGR 32-bit.
  $dwm = 'HKCU:\Software\Microsoft\Windows\DWM'
  Set-RegistryValue -Path $dwm -Name 'ColorPrevalence'    -Value 1
  Set-RegistryValue -Path $dwm -Name 'AccentColor'        -Value 0xFF26E676
  Set-RegistryValue -Path $dwm -Name 'ColorizationColor'  -Value 0xC426E676
  Set-RegistryValue -Path $dwm -Name 'EnableWindowColorization' -Value 1

  # Reduce animations (VM performance)
  $visualFx = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects'
  Set-RegistryValue -Path $visualFx -Name 'VisualFXSetting' -Value 2  # Adjust for best performance

  Write-Ok "UI tweaks applied (may require sign-out to fully take effect)"
}

# ---------------------------------------------------------------------------
# winget configure
# ---------------------------------------------------------------------------

if (-not $SkipWinget) {
  Invoke-Step "Enable winget configure (if not already)" {
    # winget configure is an 'experimental' feature that must be opted in
    # once per user. The --enable flag is idempotent.
    winget configure --enable 2>&1 | Out-Null
    # Exit code 0 means newly enabled; non-zero may mean already enabled.
    # Either way, proceed -- the real configure call below will surface
    # any genuine problem.
    Write-Ok "winget configure feature enabled"
  }

  Invoke-Step "winget configure (GUI / MSI packages)" {
    $manifest = Join-Path $scriptDir 'packages.winget.yaml'
    if (-not (Test-Path $manifest)) { throw "Manifest not found: $manifest" }
    winget configure --file $manifest `
                     --accept-configuration-agreements `
                     --disable-interactivity
    if ($LASTEXITCODE -ne 0) {
      throw "winget configure failed with exit code $LASTEXITCODE"
    }
    Write-Ok "winget configure complete"
  }
}

# ---------------------------------------------------------------------------
# Scoop (non-elevated)
# ---------------------------------------------------------------------------

# Scoop's installer (install.ps1 from ScoopInstaller/Install), pinned to a
# commit and to that file's SHA-256, instead of piping get.scoop.sh into
# Invoke-Expression. Renovate bumps the commit; the SHA-256 is then updated
# by hand, and script/verify_pins.py fails CI on the bump PR until it is.
# renovate: datasource=git-refs depName=ScoopInstaller/Install packageName=https://github.com/ScoopInstaller/Install currentValue=master
$ScoopInstallerCommit = 'e983215f03f87e63e341337fe106fb5fc9c35bd1'
$ScoopInstallerSha256 = '4d2e09ddc6deba5268dc8125f5234c16327cc3f39b104172e91fe3838ac9c639'

if (-not $SkipScoop) {
  Invoke-Step "Install Scoop (if not present)" {
    if (Get-Command scoop -ErrorAction SilentlyContinue) {
      Write-Ok "scoop already installed"
    } else {
      Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser -Force
      $installerUrl = "https://raw.githubusercontent.com/ScoopInstaller/Install/$ScoopInstallerCommit/install.ps1"
      $installerPath = Join-Path $env:TEMP "scoop-install-$ScoopInstallerCommit.ps1"
      Invoke-WebRequest -Uri $installerUrl -OutFile $installerPath -UseBasicParsing
      $actualSha256 = (Get-FileHash -Path $installerPath -Algorithm SHA256).Hash.ToLowerInvariant()
      if ($actualSha256 -ne $ScoopInstallerSha256) {
        Remove-Item -Force $installerPath
        throw "Scoop installer SHA-256 mismatch: expected $ScoopInstallerSha256, got $actualSha256 ($installerUrl)"
      }
      # Run the checked bytes the way `irm | iex` would have, so the
      # execution policy plays no part.
      $installerText = [IO.File]::ReadAllText($installerPath)
      Remove-Item -Force $installerPath
      & ([scriptblock]::Create($installerText))
      # Refresh PATH in current session
      $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' +
                  [Environment]::GetEnvironmentVariable('Path', 'Machine')
      Write-Ok "scoop installed"
    }
  }

  Invoke-Step "scoop import scoopfile.json" {
    $manifest = Join-Path $scriptDir 'scoopfile.json'
    if (-not (Test-Path $manifest)) { throw "Manifest not found: $manifest" }

    # Ensure git is on PATH for bucket clones. If winget installed Git,
    # its bin is in Program Files --pick it up.
    $gitBin = 'C:\Program Files\Git\cmd'
    if ((Test-Path $gitBin) -and (-not ($env:Path -split ';' -contains $gitBin))) {
      $env:Path = "$gitBin;$env:Path"
    }

    scoop import $manifest
    if ($LASTEXITCODE -ne 0) {
      Write-WarnMsg "scoop import exited $LASTEXITCODE --continuing (import can partial-fail on already-present apps)"
    }
    Write-Ok "scoop import complete"
  }
}

# ---------------------------------------------------------------------------
# Symlink / copy config files
# ---------------------------------------------------------------------------

function Copy-IfChanged {
  param([string]$Source, [string]$Dest)
  if (-not (Test-Path $Source)) { throw "Source missing: $Source" }
  if ($DryRun) { Write-Dry "copy $Source -> $Dest"; return }
  $destDir = Split-Path -Parent $Dest
  if (-not (Test-Path $destDir)) {
    New-Item -ItemType Directory -Force -Path $destDir | Out-Null
  }
  if ((Test-Path $Dest) -and
      ((Get-FileHash $Source).Hash -eq (Get-FileHash $Dest).Hash)) {
    Write-Ok "unchanged: $Dest"
    return
  }
  Copy-Item -Path $Source -Destination $Dest -Force
  Write-Ok "wrote $Dest"
}

Invoke-Step "Install PowerShell profile" {
  $src = Join-Path $scriptDir 'Microsoft.PowerShell_profile.ps1'
  # Use CurrentUserAllHosts so both pwsh and powershell 5.1 pick it up
  $dest = Join-Path (Split-Path $PROFILE.CurrentUserAllHosts) 'profile.ps1'
  Copy-IfChanged -Source $src -Dest $dest
  # Also drop the profile file for pwsh 7 specifically
  $pwshDest = Join-Path $env:USERPROFILE 'Documents\PowerShell\profile.ps1'
  Copy-IfChanged -Source $src -Dest $pwshDest
}

Invoke-Step "Install Windows Terminal settings" {
  $src = Join-Path $scriptDir 'WindowsTerminal-settings.json'
  $wtDir = Join-Path $env:LOCALAPPDATA 'Packages\Microsoft.WindowsTerminal_8wekyb3d8bbwe\LocalState'
  if (-not (Test-Path $wtDir)) {
    Write-WarnMsg "Windows Terminal LocalState not found --launch WT once, then re-run this script"
    return
  }
  Copy-IfChanged -Source $src -Dest (Join-Path $wtDir 'settings.json')
}

Invoke-Step "Install topgrade config" {
  $src = Join-Path $scriptDir 'topgrade.toml'
  Copy-IfChanged -Source $src -Dest (Join-Path $env:APPDATA 'topgrade.toml')
}

Invoke-Step "Install Zed theme and settings" {
  # Zed on Windows reads config from %APPDATA%\Zed. Install the shared
  # "LSD Warm" theme (same colours as the macOS zed/ topic) and a minimal
  # Windows-specific settings file that selects it. Settings are kept
  # separate from the zed/ topic's settings.json.base on purpose: this takes
  # its look, panel layout and Quarto file type, but not the agent, model
  # and Copilot settings or the Unix terminal PATH.
  $zedDir = Join-Path $env:APPDATA 'Zed'
  Copy-IfChanged `
    -Source (Join-Path $dotfilesRoot 'zed\lsd-warm.json.symlink') `
    -Dest   (Join-Path $zedDir 'themes\lsd-warm.json')
  Copy-IfChanged `
    -Source (Join-Path $scriptDir 'Zed-settings.json') `
    -Dest   (Join-Path $zedDir 'settings.json')
}

Invoke-Step "Install micro colorschemes and settings" {
  # micro reads $XDG_CONFIG_HOME\micro, and the PowerShell profile sets
  # XDG_CONFIG_HOME to %APPDATA%\xdg\config (mirrored here, since the
  # profile may not be loaded in this session). Same files as the micro/
  # topic, which selects the LSD Warm Light colorscheme.
  $xdgConfig = if ($env:XDG_CONFIG_HOME) { $env:XDG_CONFIG_HOME } else { Join-Path $env:APPDATA 'xdg\config' }
  $microDir = Join-Path $xdgConfig 'micro'
  $microTopic = Join-Path $dotfilesRoot 'micro'
  Copy-IfChanged `
    -Source (Join-Path $microTopic 'settings.json.symlink') `
    -Dest   (Join-Path $microDir 'settings.json')
  foreach ($scheme in 'lsd-warm-light', 'lsd-warm-dark') {
    Copy-IfChanged `
      -Source (Join-Path $microTopic "$scheme.micro.symlink") `
      -Dest   (Join-Path $microDir "colorschemes\$scheme.micro")
  }
}

# ---------------------------------------------------------------------------
# Claude Code
# ---------------------------------------------------------------------------

if (-not $SkipClaude) {
  Invoke-Step "Install Claude Code" {
    if (Get-Command claude -ErrorAction SilentlyContinue) {
      Write-Ok "claude already installed"
    } else {
      # Through WinGet, Anthropic's documented package, rather than piping
      # https://claude.ai/install.ps1 into Invoke-Expression: winget checks
      # the download against the SHA-256 in the reviewed winget-pkgs
      # manifest, and the binary is Authenticode-signed by "Anthropic, PBC".
      # WinGet installs do not auto-update; topgrade's winget step does it.
      winget install --id Anthropic.ClaudeCode --exact --source winget `
        --accept-package-agreements --accept-source-agreements --disable-interactivity
      if ($LASTEXITCODE -ne 0) {
        throw "winget install Anthropic.ClaudeCode failed with exit code $LASTEXITCODE"
      }
      $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' +
                  [Environment]::GetEnvironmentVariable('Path', 'Machine')
      Write-Ok "claude installed --run 'claude' and '/login' to authenticate"
    }
  }

  Invoke-Step "Ensure ~\.local\bin is on the user PATH" {
    # Claude Code's native Windows installer (`claude install`, used by
    # earlier versions of this script) drops the binary in
    # %USERPROFILE%\.local\bin but doesn't update PATH. Kept for machines
    # installed that way. Add it for the user scope (persistent) and the
    # current session (so subsequent steps can 'claude').
    $toAdd = Join-Path $env:USERPROFILE '.local\bin'
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $segments = @()
    if ($userPath) { $segments = $userPath -split ';' }
    if ($segments -notcontains $toAdd) {
      $newPath = ($toAdd + ';' + $userPath).TrimEnd(';')
      [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
      Write-Ok "added $toAdd to user PATH (open a new shell to pick it up)"
    } else {
      Write-Ok "$toAdd already on user PATH"
    }
    # Make it work in the current session too
    if (($env:Path -split ';') -notcontains $toAdd) {
      $env:Path = "$toAdd;$env:Path"
    }
  }
}

# ---------------------------------------------------------------------------
# Simplewall
# ---------------------------------------------------------------------------

Invoke-Step "Add Simplewall to user PATH and startup" {
  $simplewallDir = 'C:\Program Files\simplewall'
  $simplewallExe = Join-Path $simplewallDir 'simplewall.exe'

  if (-not (Test-Path $simplewallExe)) {
    Write-WarnMsg "simplewall.exe not found at $simplewallExe -- skipping (run after winget installs it)"
    return
  }

  $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
  $segments = if ($userPath) { $userPath -split ';' } else { @() }
  if ($segments -notcontains $simplewallDir) {
    $newPath = ($simplewallDir + ';' + $userPath).TrimEnd(';')
    [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
    Write-Ok "added $simplewallDir to user PATH"
  } else {
    Write-Ok "$simplewallDir already on user PATH"
  }
  if (($env:Path -split ';') -notcontains $simplewallDir) {
    $env:Path = "$simplewallDir;$env:Path"
  }

  $runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
  Set-RegistryValue -Path $runKey -Name 'simplewall' -Value $simplewallExe -Type 'String'
  Write-Ok "simplewall added to startup (HKCU Run)"
}

# ---------------------------------------------------------------------------
# topgrade dependencies
# ---------------------------------------------------------------------------

Invoke-Step "Install PSWindowsUpdate module (enables topgrade Windows Update step)" {
  if (Get-Module -ListAvailable -Name PSWindowsUpdate) {
    Write-Ok "PSWindowsUpdate already installed"
  } else {
    Install-Module -Name PSWindowsUpdate -Scope CurrentUser -Force -AllowClobber
    Write-Ok "PSWindowsUpdate installed"
  }
}

# ---------------------------------------------------------------------------
# Workspace
# ---------------------------------------------------------------------------

Invoke-Step "Create git workspace at $GitDir" {
  # Default is C:\git so paths don't contain a space (Windows homedirs
  # often do, e.g. 'C:\Users\Leo Simons\', which breaks some build tools).
  #
  # A folder made at the root of C: inherits the root's ACL, which lets
  # every Authenticated User modify it. Another local account could then
  # plant git hooks or tasks in the repositories phase 2 clones here, so
  # the workspace is restricted to you, SYSTEM and Administrators, with
  # inheritance from the drive removed.
  $me = [Security.Principal.WindowsIdentity]::GetCurrent().User
  $administrators = New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')
  if (-not (Test-Path -LiteralPath $GitDir)) {
    New-Item -ItemType Directory -Force -Path $GitDir | Out-Null
    Write-Ok "created $GitDir"
  } else {
    # Another account may have made it first to keep write access to it.
    # An Administrators-owned folder is fine: only an admin can make one.
    $owner = (Get-Acl -LiteralPath $GitDir).GetOwner([Security.Principal.SecurityIdentifier])
    if ($owner -ne $me -and $owner -ne $administrators) {
      throw "$GitDir exists but is owned by $owner, not by you; move it aside (or pass -GitDir) and re-run"
    }
    Write-Ok "$GitDir exists"
  }
  if ((Get-Acl -LiteralPath $GitDir).AreAccessRulesProtected) {
    Write-Ok "$GitDir already has its own ACL (inheritance from the drive is off)"
  } else {
    & icacls.exe $GitDir /inheritance:r /grant:r "*$($me.Value):(OI)(CI)F" '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
    if ($LASTEXITCODE -ne 0) {
      throw "icacls could not restrict $GitDir (exit code $LASTEXITCODE); if an admin made it, run this step once from an elevated shell"
    }
    Write-Ok "restricted $GitDir to you, SYSTEM and Administrators"
  }
}

# ---------------------------------------------------------------------------
# Done
# ---------------------------------------------------------------------------

Write-Host ""
Write-Ok "Phase 1 complete."
Write-Info ""
Write-Info "Next steps (manual, interactive):"
Write-Info "  1. Launch Windows Terminal once (so LocalState exists) --re-run this script if needed"
Write-Info "  2. Sign in to 1Password (leave its SSH agent off); export the bot SSH key to ~\.ssh\id_lsimons_bot_ed25519"
Write-Info "  3. gh auth login    # OAuth in browser"
Write-Info "  4. claude           # then /login"
Write-Info "  5. Configure Simplewall rules, then switch to alert mode"
Write-Info "  6. Run Pareto Security, remediate until all checks are green"
Write-Info ""
Write-Info "When those are done, run:  .\bootstrap-phase2.ps1"
