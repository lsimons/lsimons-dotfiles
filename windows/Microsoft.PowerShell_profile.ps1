# PowerShell profile for Windows 11 (ARM64 AI-agent VM or x64 workstation).
# Copied to $PROFILE.CurrentUserAllHosts by bootstrap-phase1.ps1.
# See ../docs/AGENT_WINDOWS_SETUP.md for rationale.

# --- XDG-on-Windows ---
# Many tools respect XDG env vars even on Windows. Point them at LocalAppData
# subfolders so the home directory stays clean.
if (-not $env:XDG_CONFIG_HOME) { $env:XDG_CONFIG_HOME = Join-Path $env:APPDATA      'xdg\config' }
if (-not $env:XDG_DATA_HOME)   { $env:XDG_DATA_HOME   = Join-Path $env:LOCALAPPDATA 'xdg\data'   }
if (-not $env:XDG_CACHE_HOME)  { $env:XDG_CACHE_HOME  = Join-Path $env:LOCALAPPDATA 'xdg\cache'  }
if (-not $env:XDG_STATE_HOME)  { $env:XDG_STATE_HOME  = Join-Path $env:LOCALAPPDATA 'xdg\state'  }
foreach ($d in $env:XDG_CONFIG_HOME, $env:XDG_DATA_HOME, $env:XDG_CACHE_HOME, $env:XDG_STATE_HOME) {
  if (-not (Test-Path $d)) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
}

# --- Editor ---
# micro runs in the terminal, so it also works over a remote terminal
# session where a GUI editor would open on the wrong machine. Same
# choice as sh/rc.sh. git checks GIT_EDITOR before core.editor.
if (Get-Command micro -ErrorAction SilentlyContinue) {
  $env:EDITOR     = 'micro'
  $env:VISUAL     = 'micro'
  $env:GIT_EDITOR = 'micro'
}

# --- Python REPL history ---
# The python/ topic's pythonrc keeps REPL history under XDG_STATE_HOME,
# but it imports readline, which Windows CPython does not have. The REPL
# that Python 3.13+ ships does completion and history by itself, and reads
# its history file location from PYTHON_HISTORY. Python does not create
# the directory.
$pythonState = Join-Path $env:XDG_STATE_HOME 'python'
if (-not (Test-Path $pythonState)) { New-Item -ItemType Directory -Force -Path $pythonState | Out-Null }
$env:PYTHON_HISTORY = Join-Path $pythonState 'history'
Remove-Variable pythonState

# --- PSReadLine ---
if (Get-Module -ListAvailable -Name PSReadLine) {
  Import-Module PSReadLine
  Set-PSReadLineOption -HistorySavePath (Join-Path $env:XDG_STATE_HOME 'pwsh\history.txt')
  Set-PSReadLineOption -HistoryNoDuplicates
  # Prediction options need PSReadLine 2.2+ (ships with pwsh 7). Windows
  # PowerShell 5.1 carries 2.0.0, which lacks these parameters -- skip them
  # there so this shared profile doesn't error on 5.1.
  if ((Get-Module PSReadLine).Version -ge [version]'2.2.0') {
    Set-PSReadLineOption -PredictionSource HistoryAndPlugin
    Set-PSReadLineOption -PredictionViewStyle ListView
  }
  Set-PSReadLineOption -EditMode Emacs
  Set-PSReadLineKeyHandler -Key Tab -Function MenuComplete
  Set-PSReadLineKeyHandler -Key UpArrow -Function HistorySearchBackward
  Set-PSReadLineKeyHandler -Key DownArrow -Function HistorySearchForward
}

# --- File listing colors ---
# PowerShell 7.2+ colors directories from Get-ChildItem with
# $PSStyle.FileInfo.Directory, which defaults to "`e[44;1m" (blue background,
# bold). On a light scheme that's black-on-dark-blue and unreadable, so switch
# to a bold blue foreground with no background fill.
if ($PSStyle) {
  $PSStyle.FileInfo.Directory = "`e[1;34m"
}

# --- SSH agent (named pipe) ---
# Tools that honour SSH_AUTH_SOCK on Windows need the pipe path. The pipe is
# served by the Windows OpenSSH Authentication Agent service (bootstrap-phase2),
# or by 1Password instead when its SSH agent is turned on.
if (-not $env:SSH_AUTH_SOCK) {
  $env:SSH_AUTH_SOCK = '\\.\pipe\openssh-ssh-agent'
}

# --- .NET SDK ---
# The SDK itself is installed machine-wide by winget (Microsoft.DotNet.SDK.9),
# which adds C:\Program Files\dotnet to the system PATH and lets the dotnet
# muxer self-resolve DOTNET_ROOT -- so neither needs setting here. We only add
# the per-user global tools directory (dotnet tool install -g lands here) and
# opt out of telemetry/logo noise on the agent VM.
$dotnetTools = Join-Path $env:USERPROFILE '.dotnet\tools'
if ((Test-Path $dotnetTools) -and ($env:PATH -notlike "*$dotnetTools*")) {
  $env:PATH = "$dotnetTools;$env:PATH"
}
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$env:DOTNET_NOLOGO = '1'

# --- pnpm ---
# pnpm installs `pnpm add -g` binaries into PNPM_HOME\bin and refuses to run
# global commands unless that directory is on PATH. (On Windows pnpm's default
# global-bin-dir is the `bin` subdir, not PNPM_HOME itself, so PNPM_HOME alone
# on PATH is not enough.) Export PNPM_HOME and put the bin subdir on PATH.
$env:PNPM_HOME = Join-Path $env:XDG_DATA_HOME 'pnpm'
$pnpmBin = Join-Path $env:PNPM_HOME 'bin'
if (-not (Test-Path $pnpmBin)) { New-Item -ItemType Directory -Force -Path $pnpmBin | Out-Null }
if ($env:PATH -notlike "*$pnpmBin*") {
  $env:PATH = "$pnpmBin;$env:PATH"
}

# --- mise (polyglot tool version manager) ---
# mise's pwsh chpwd hook requires PowerShell 7+; activating under Windows
# PowerShell 5.1 only emits a warning, so gate it on the major version.
if (($PSVersionTable.PSVersion.Major -ge 6) -and
    (Get-Command mise -ErrorAction SilentlyContinue)) {
  mise activate pwsh | Out-String | Invoke-Expression
}

# --- zoxide (smarter cd) ---
if (Get-Command zoxide -ErrorAction SilentlyContinue) {
  Invoke-Expression (& { (zoxide init powershell | Out-String) })
}

# --- starship prompt ---
if (Get-Command starship -ErrorAction SilentlyContinue) {
  Invoke-Expression (&starship init powershell)
}

# --- fzf keybindings ---
if ((Get-Command fzf -ErrorAction SilentlyContinue) -and
    (Get-Module -ListAvailable -Name PSFzf)) {
  Import-Module PSFzf
  Set-PsFzfOption -PSReadlineChordProvider 'Ctrl+t' -PSReadlineChordReverseHistory 'Ctrl+r'
}

# --- Aliases mirroring macOS zsh setup where reasonable ---
Set-Alias -Name ll  -Value Get-ChildItem
if (Get-Command eza -ErrorAction SilentlyContinue) {
  function ls { eza --icons --group-directories-first @args }
  function la { eza --icons --group-directories-first -la @args }
  function lt { eza --icons --tree --level=2 @args }
}
if (Get-Command bat -ErrorAction SilentlyContinue) {
  Set-Alias -Name cat -Value bat -Option AllScope
}
Set-Alias -Name g -Value git

# --- Git worktree helper ---
function gst { git status $args }
function gco { git checkout $args }
function gp  { git pull --rebase; git push }

# --- Convenience: quick jump to repo root ---
function cdr {
  $root = git rev-parse --show-toplevel 2>$null
  if ($root) { Set-Location $root } else { Write-Warning "not in a git repo" }
}

# --- op helpers (1Password CLI) ---
function op-env {
  param([Parameter(Mandatory)][string]$EnvFile)
  op run --env-file=$EnvFile -- pwsh
}
