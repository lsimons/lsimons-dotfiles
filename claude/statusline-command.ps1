#Requires -Version 7.0
# Claude Code status line script (Windows/PowerShell port of statusline-command.sh)
# Reads JSON from stdin, outputs a formatted ANSI-coloured status line.

# Claude Code reads our stdout as UTF-8; without this the block-bar glyphs
# (█ ░) are emitted in the OEM codepage and render as � in the terminal.
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$raw  = [Console]::In.ReadToEnd()
$json = $raw | ConvertFrom-Json

# Extract fields (all optional — degrade gracefully)
$model        = if ($json.model.display_name)  { $json.model.display_name }  else { 'Claude' }
$cwd          = $json.workspace.current_dir ?? $json.cwd ?? ''
$outputStyle  = $json.output_style.name
$reasoning    = $json.model.reasoning_effort ?? $json.reasoning_effort ?? $json.model.thinking.type
$usedPct      = $json.context_window.used_percentage
$remainingPct = $json.context_window.remaining_percentage
$inputTokens  = ($json.context_window.current_usage.input_tokens                    ?? 0) +
                ($json.context_window.current_usage.cache_creation_input_tokens     ?? 0) +
                ($json.context_window.current_usage.cache_read_input_tokens         ?? 0)
$contextSize  = $json.context_window.context_window_size ?? $json.context_window.total

# ANSI escape codes
$ESC     = [char]27
$RESET   = "$ESC[0m"
$DIM     = "$ESC[2m"
$CYAN    = "$ESC[36m"
$BLUE    = "$ESC[34m"
$GREEN   = "$ESC[32m"
$YELLOW  = "$ESC[33m"
$RED     = "$ESC[31m"
$MAGENTA = "$ESC[35m"

# Shorten home directory
$shortCwd = if ($cwd) { $cwd -replace [regex]::Escape($env:USERPROFILE), '~' } else { '~' }

# Git branch
$gitBranch = ''
if ($cwd -and (Get-Command git -ErrorAction SilentlyContinue)) {
  $gitBranch = git -C $cwd symbolic-ref --short HEAD 2>$null
  if (-not $gitBranch) {
    $gitBranch = git -C $cwd rev-parse --short HEAD 2>$null
  }
}

# Session $ spend, as computed by Claude Code.
$sessionCostStr = ''
$sessionCost = $json.cost.total_cost_usd
if ($null -ne $sessionCost) {
  $sessionCostStr = " ${DIM}`$$($sessionCost.ToString('F2', [cultureinfo]::InvariantCulture))${RESET}"
}

# Monthly $ spend via ccusage (cached; refreshed in background every 5 min).
# ccusage sends usage pings unless told not to; keep it quiet.
$env:CCUSAGE_TELEMETRY_DISABLED = '1'
$monthlyCostStr = ''
if (Get-Command ccusage -ErrorAction SilentlyContinue) {
  $cacheFile = Join-Path ([System.IO.Path]::GetTempPath()) 'claude-ccusage-monthly.json'
  $cacheAge  = if (Test-Path $cacheFile) { ((Get-Date) - (Get-Item $cacheFile).LastWriteTime).TotalSeconds } else { [double]::PositiveInfinity }
  if ($cacheAge -gt 300 -or (Get-Item $cacheFile -ErrorAction SilentlyContinue).Length -eq 0) {
    # Detached so the status line never waits on ccusage. Write to a temp file
    # and move it into place so a half-written cache is never read.
    # The cache path travels via the environment: the child inherits it, and it
    # avoids quoting the path inside the command string.
    $env:CLAUDE_CCUSAGE_CACHE = $cacheFile
    $refresh = '$t = "$env:CLAUDE_CCUSAGE_CACHE.$PID"; ccusage claude monthly --json > $t 2>$null; if ($LASTEXITCODE -eq 0 -and (Get-Item $t).Length -gt 0) { Move-Item -Force $t $env:CLAUDE_CCUSAGE_CACHE } else { Remove-Item -Force -ErrorAction SilentlyContinue $t }'
    # Start-Process does not quote its arguments, so pass the command encoded.
    $encoded = [Convert]::ToBase64String([System.Text.Encoding]::Unicode.GetBytes($refresh))
    Start-Process -FilePath pwsh -WindowStyle Hidden `
      -ArgumentList '-NoProfile', '-NonInteractive', '-EncodedCommand', $encoded
  }
  if (Test-Path $cacheFile) {
    try {
      $currentMonth = Get-Date -Format 'yyyy-MM'
      # ccusage 20 renamed each row's .month to .period; accept both.
      $row = (Get-Content $cacheFile -Raw | ConvertFrom-Json).monthly |
        Where-Object { ($_.period ?? $_.month) -eq $currentMonth } |
        Select-Object -First 1
      if ($row -and $null -ne $row.totalCost) {
        $monthly   = [double]$row.totalCost
        $costInt   = [int][Math]::Round($monthly)
        $costColor = if     ($costInt -ge 3000) { $RED }
                     elseif ($costInt -ge 2500)  { $YELLOW }
                     else                       { $GREEN }
        $monthlyCostStr = " ${costColor}`$${costInt}${RESET}${DIM}/mo${RESET}"
      }
    } catch {
      # Corrupt cache: show nothing; the next refresh replaces it.
    }
  }
}

# Context bar coloured by usage
$contextStr = ''
if ($null -ne $usedPct -and $null -ne $remainingPct) {
  $usedInt = [int][Math]::Round($usedPct)
  $remInt  = [int][Math]::Round($remainingPct)

  $ctxColor = if     ($usedInt -ge 80) { $RED }
              elseif ($usedInt -ge 50) { $YELLOW }
              else                     { $GREEN }

  $filled = [int]($usedInt / 10)
  $bar    = ('█' * $filled) + ('░' * (10 - $filled))

  $usedK  = [int](($inputTokens + 500) / 1000)
  $totalK = [int](($contextSize  + 500) / 1000)
  $tokensStr = if ($totalK -gt 0) { "${usedK}k/${totalK}k" } else { "${usedInt}%/${remInt}% left" }

  $contextStr = " ${ctxColor}${bar}${RESET} ${DIM}${tokensStr}${RESET}"
}

# Three-segment alignment: left | center (context) | right (cost), as in
# statusline-command.sh.
#
# Finding the terminal width is the awkward part. Claude Code pipes our stdout,
# so [Console]::WindowWidth throws. Claude Code also launches us through bash,
# which gives this process a hidden console of its own (always 120x30), so
# $Host.UI.RawUI reports 120 whatever the real window is. Instead, walk up the
# process tree, attach to each ancestor's console in turn, and keep the
# outermost one we can read: that is the real terminal.
function Get-TerminalWidth {
  try {
    Add-Type -Namespace Statusline -Name Con -MemberDefinition @'
[StructLayout(LayoutKind.Sequential)] public struct SMALL_RECT { public short Left, Top, Right, Bottom; }
[StructLayout(LayoutKind.Sequential)] public struct COORD { public short X, Y; }
[StructLayout(LayoutKind.Sequential)] public struct CSBI { public COORD Size; public COORD Cursor; public short Attributes; public SMALL_RECT Window; public COORD MaxSize; }
[StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] public struct PE { public uint Size, Usage, ProcessId; public UIntPtr HeapId; public uint ModuleId, Threads, ParentProcessId; public int PriClassBase; public uint Flags; [MarshalAs(UnmanagedType.ByValTStr, SizeConst=260)] public string ExeFile; }
[DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] public static extern IntPtr CreateFile(string name, uint access, uint share, IntPtr sa, uint disposition, uint flags, IntPtr template);
[DllImport("kernel32.dll", SetLastError=true)] public static extern bool GetConsoleScreenBufferInfo(IntPtr h, out CSBI info);
[DllImport("kernel32.dll", SetLastError=true)] public static extern bool AttachConsole(uint pid);
[DllImport("kernel32.dll", SetLastError=true)] public static extern bool FreeConsole();
[DllImport("kernel32.dll", SetLastError=true)] public static extern bool CloseHandle(IntPtr h);
[DllImport("kernel32.dll", SetLastError=true)] public static extern IntPtr CreateToolhelp32Snapshot(uint flags, uint pid);
[DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] public static extern bool Process32FirstW(IntPtr snap, ref PE entry);
[DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] public static extern bool Process32NextW(IntPtr snap, ref PE entry);
'@

    # pid -> parent pid, from one snapshot of the process table.
    $parents = @{}
    $snap = [Statusline.Con]::CreateToolhelp32Snapshot(2, 0)   # TH32CS_SNAPPROCESS
    $entry = New-Object Statusline.Con+PE
    $entry.Size = [System.Runtime.InteropServices.Marshal]::SizeOf($entry)
    $more = [Statusline.Con]::Process32FirstW($snap, [ref]$entry)
    while ($more) {
      $parents[[int]$entry.ProcessId] = [int]$entry.ParentProcessId
      $more = [Statusline.Con]::Process32NextW($snap, [ref]$entry)
    }
    [void][Statusline.Con]::CloseHandle($snap)

    $width = 0
    [void][Statusline.Con]::FreeConsole()   # must detach before attaching to another
    $current = $PID
    for ($depth = 0; $depth -lt 16; $depth++) {
      $current = $parents[[int]$current]
      if (-not $current) { break }
      if (-not [Statusline.Con]::AttachConsole([uint32]$current)) { continue }
      # GENERIC_READ|GENERIC_WRITE, FILE_SHARE_READ|WRITE, OPEN_EXISTING
      $h = [Statusline.Con]::CreateFile('CONOUT$', [uint32]3221225472, [uint32]3, [IntPtr]::Zero, [uint32]3, [uint32]0, [IntPtr]::Zero)
      if ($h -ne [IntPtr](-1)) {
        $info = New-Object Statusline.Con+CSBI
        if ([Statusline.Con]::GetConsoleScreenBufferInfo($h, [ref]$info)) {
          $w = $info.Window.Right - $info.Window.Left + 1
          if ($w -gt 0) { $width = $w }
        }
        [void][Statusline.Con]::CloseHandle($h)
      }
      [void][Statusline.Con]::FreeConsole()
    }
    return $width
  } catch {
    return 0
  }
}

$termWidth = Get-TerminalWidth
if ($termWidth -le 0) { $termWidth = [int]($env:COLUMNS ?? 0) }
if ($termWidth -le 0) { $termWidth = 120 }

# Count visible characters: drop our ANSI colour sequences.
function Get-VisibleLength([string]$s) { ($s -replace "$ESC\[[0-9;]*m", '').Length }

$left = "${CYAN}${model}${RESET}"
if ($reasoning)                                    { $left += " ${DIM}[${reasoning}]${RESET}" }
if ($outputStyle -and $outputStyle -ne 'default') { $left += " ${DIM}(${outputStyle})${RESET}" }
$left += "   ${BLUE}${shortCwd}${RESET}"
if ($gitBranch)                                    { $left += " ${DIM}@${RESET} ${MAGENTA}${gitBranch}${RESET}" }

# The cost strings carry a leading space from the old single-line layout.
$center = $contextStr.TrimStart()
$right  = (@($sessionCostStr.TrimStart(), $monthlyCostStr.TrimStart()) |
             Where-Object { $_ }) -join " ${DIM}·${RESET} "

$leftLen   = Get-VisibleLength $left
$centerLen = Get-VisibleLength $center
$rightLen  = Get-VisibleLength $right

$pad1 = 0
if ($center) {
  $pad1 = [Math]::Max(1, [int][Math]::Floor(($termWidth - $centerLen) / 2) - $leftLen)
}

$pad2 = 0
if ($right) {
  # Reserve a few columns: Claude Code's status pane truncates at the edge.
  $rightMargin = 4
  $pad2 = [Math]::Max(1, $termWidth - $rightLen - $rightMargin - ($leftLen + $pad1 + $centerLen))
}

Write-Host ($left + (' ' * $pad1) + $center + (' ' * $pad2) + $right)
