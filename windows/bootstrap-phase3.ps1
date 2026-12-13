#Requires -Version 7.0
<#
.SYNOPSIS
    Phase 3 bootstrap: mise-managed runtimes and developer CLI tools.

.DESCRIPTION
    Run AFTER phase 1. Installs language runtimes and CLI tools globally
    via mise. Idempotent: re-running is safe.

    See ../docs/AGENT_WINDOWS_SETUP.md for rationale.

.PARAMETER DryRun
    Print what would happen without making changes.

.EXAMPLE
    PS> .\bootstrap-phase3.ps1
    PS> .\bootstrap-phase3.ps1 -DryRun
#>

[CmdletBinding()]
param(
  [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Write-Info    { param($m) Write-Host "[INFO]    $m" -ForegroundColor Blue }
function Write-Step    { param($m) Write-Host "[STEP]    $m" -ForegroundColor Cyan }
function Write-Ok      { param($m) Write-Host "[OK]      $m" -ForegroundColor Green }
function Write-WarnMsg { param($m) Write-Host "[WARN]    $m" -ForegroundColor Yellow }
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

Write-Info "lsimons-dotfiles Windows bootstrap-phase3"
if ($DryRun) { Write-Dry "dry-run mode -- no changes will be made" }

if (-not (Get-Command mise -ErrorAction SilentlyContinue)) {
  throw "mise not found -- run bootstrap-phase1.ps1 first"
}

# ---------------------------------------------------------------------------
# mise tools
# ---------------------------------------------------------------------------

# Runtimes and CLI tools managed by mise.
# Tools that fail (e.g. not yet in the mise registry on Windows/ARM64) emit
# a warning and are skipped so the rest of the installs still proceed.
# node is pinned to 24 like node/install.py on macOS and Linux: Node 25+
# no longer bundles corepack, which provides pnpm below.
$tools = @(
  'fnox@latest',
  'node@24',
  'python@latest',
  'go@latest',
  'rust@latest',
  'ruby@latest',
  'java@temurin-21',
  # uv comes from the github backend, not the registry's aqua backend. The
  # aqua registry entry sets windows_arm_emulation, so on Windows ARM64 it
  # installs the x86_64 build -- which then downloads x86_64 Pythons for
  # `uv python install` -- although uv has shipped aarch64-pc-windows-msvc
  # since 0.5.25. Trade-off: aqua requires an attestation signed by uv's
  # release.yml; the github backend accepts any GitHub attestation from
  # astral-sh/uv (including GitHub's own release attestation), and only
  # requires one at all because of attestations_since. Every release from
  # 0.11.10 on carries one.
  'github:astral-sh/uv[attestations_since=0.11.10]@latest',
  # The toolbelt/ topic's mise tools. ripgrep, fd, bat and yq come from
  # scoopfile.json instead, and so do pandoc (mise's pandoc on Windows
  # ARM64 installs only pandoc.wasm, with no pandoc.exe, and reports
  # success) and tokei (as on Linux, its releases have no binaries to
  # download). socat has no Windows build. On ARM64, shellcheck, shfmt, age
  # and cloudflared install their x64 builds, which run under emulation.
  'ast-grep@latest',
  'shellcheck@latest',
  'shfmt@latest',
  'hyperfine@latest',
  'typst@latest',
  'cloudflared@latest',
  'age@latest',
  # The glab/ and quarto/ topics, with the same specs they use on Debian.
  # Quarto has no ARM64 Windows build; its x64 build runs under emulation.
  'glab@latest',
  'github:quarto-dev/quarto-cli@latest'
  # terraform: aqua backend resolves non-existent ARM64 version (404)
  # awscli:    aqua backend explicitly unsupported on windows/arm64
  # azure-cli: requires Visual C++ build tools, fails on ARM64
)

# The same 7-day release-age gate mise/install.py sets on macOS and Linux,
# so a tool spec like python@latest never resolves to a release published
# in the last week. Written to the global config, before any `mise use`.
Invoke-Step "mise settings set minimum_release_age 7d" {
  mise settings set minimum_release_age 7d
  if ($LASTEXITCODE -ne 0) {
    throw "mise settings set minimum_release_age failed with exit code $LASTEXITCODE"
  }
  Write-Ok "mise minimum_release_age is 7d"
}

foreach ($tool in $tools) {
  Invoke-Step "mise use -g $tool" {
    mise use --global $tool
    if ($LASTEXITCODE -ne 0) {
      Write-WarnMsg "${tool}: mise exited $LASTEXITCODE -- skipping"
    } else {
      Write-Ok "$tool installed"
    }
  }
}

# Machines bootstrapped before uv moved to the github backend still request
# the registry's `uv` (aqua) globally. Both put uv.exe on PATH, so drop the
# old request once the github one is in place. Its installs stay until
# `mise prune` (one may still be pinned by a project).
Invoke-Step "Remove the registry (aqua) uv from the global config" {
  # `mise ls uv` would also match github:astral-sh/uv, so look for a tool
  # named exactly `uv`. Run from the home directory: a project config that
  # pins a tool hides that tool from `mise ls --global`.
  Push-Location $env:USERPROFILE
  try {
    $globalTools = mise ls --global --json 2>$null | ConvertFrom-Json
  } finally {
    Pop-Location
  }
  if ($globalTools.PSObject.Properties.Name -notcontains 'uv') {
    Write-Ok "no registry uv in the global config"
    return
  }
  mise unuse --global uv
  if ($LASTEXITCODE -ne 0) {
    Write-WarnMsg "mise unuse --global uv failed (exit $LASTEXITCODE); two uv installs may be on PATH"
  } else {
    Write-Ok "removed the registry uv; github:astral-sh/uv replaces it"
  }
}

# ---------------------------------------------------------------------------
# pnpm via corepack (mirrors node/install.py)
# ---------------------------------------------------------------------------

# The pnpm corepack runs outside a project with its own `packageManager`
# field. Exact on purpose: without a pin, corepack's first `pnpm` call
# fetches npm's `latest` (no release-age soak) and records it as the
# default. Keep in step with PNPM_VERSION in node/install.py (a unit test
# checks); Renovate bumps both.
# renovate: datasource=npm depName=pnpm
$PnpmVersion = '12.27.0'

Invoke-Step "corepack: enable pnpm $PnpmVersion" {
  $failed = $false
  foreach ($corepackArgs in @(@('enable', 'pnpm'), @('install', '--global', "pnpm@$PnpmVersion"))) {
    mise exec -- corepack @corepackArgs
    if ($LASTEXITCODE -ne 0) {
      Write-WarnMsg "corepack $($corepackArgs -join ' ') failed (exit $LASTEXITCODE)"
      $failed = $true
      break
    }
  }
  if (-not $failed) { Write-Ok "pnpm $PnpmVersion enabled via corepack" }
}

# ---------------------------------------------------------------------------
# npm / pnpm release-age window (mirrors node/install.py)
# ---------------------------------------------------------------------------

# A 7-day window for globals installed by hand and for topgrade's node/pnpm
# steps. Units differ: npm min-release-age is DAYS, pnpm minimum-release-age
# is MINUTES (7 * 24 * 60). Also applies to project installs on this machine.
# Read first, so a re-run writes nothing; `config set` keeps the other keys.
$releaseAgeSettings = @(
  @{ Tool = 'npm';  Key = 'min-release-age';     Value = '7';     Location = 'user' },
  @{ Tool = 'pnpm'; Key = 'minimum-release-age'; Value = '10080'; Location = 'global' }
)
# pnpm is a corepack shim; never let it stop at a download prompt.
$env:COREPACK_ENABLE_DOWNLOAD_PROMPT = '0'
foreach ($s in $releaseAgeSettings) {
  Invoke-Step "$($s.Tool) $($s.Key)=$($s.Value)" {
    # `mise which`, not `where.exe`: a leftover mise shim for a binary the
    # active node no longer provides would pass where.exe and then fail.
    mise which $s.Tool *> $null
    if ($LASTEXITCODE -ne 0) {
      Write-Info "$($s.Tool) not installed; skipping"
      return
    }
    $current = (mise exec -- $s.Tool config get $s.Key "--location=$($s.Location)" 2>$null | Out-String).Trim()
    if ($current -eq $s.Value) {
      Write-Ok "$($s.Tool) $($s.Key) already $($s.Value)"
      return
    }
    mise exec -- $s.Tool config set $s.Key $s.Value "--location=$($s.Location)"
    if ($LASTEXITCODE -ne 0) {
      Write-WarnMsg "$($s.Tool) config set $($s.Key) failed (exit $LASTEXITCODE)"
    } else {
      Write-Ok "$($s.Tool) $($s.Key) set to $($s.Value)"
    }
  }
}

# ---------------------------------------------------------------------------
# Global mise lockfile (mirrors ensure_global_mise_lockfile in script/helpers.py)
# ---------------------------------------------------------------------------

# Records each global tool's exact version, URL and checksum (ccusage from
# install-claude-settings.ps1 included) in ~/.config/mise/mise.lock. mise
# creates a global lockfile only through `mise lock --global`; afterwards every
# `mise use -g` / `mise upgrade` (topgrade's mise step) keeps it current. Locked
# versions that still match their request are kept, so re-running is safe, and
# a newly picked version still has to pass minimum_release_age. Only this
# machine's platform is locked.
$misePlatform = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'windows-arm64' } else { 'windows-x64' }
Invoke-Step "mise lock --global --platform $misePlatform" {
  mise lock --global --platform $misePlatform
  if ($LASTEXITCODE -ne 0) {
    Write-WarnMsg "mise lock --global failed (exit $LASTEXITCODE); global tools stay unlocked"
  } else {
    Write-Ok "global mise lockfile up to date"
  }
}

# ---------------------------------------------------------------------------
# Done
# ---------------------------------------------------------------------------

Write-Host ""
Write-Ok "Phase 3 complete."
Write-Info ""
Write-Info "Verify installed tools with: mise ls"
