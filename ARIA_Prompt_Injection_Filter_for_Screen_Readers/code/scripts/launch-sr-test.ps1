<#
.SYNOPSIS
  Open the demo page in a clean Microsoft Edge window for screen-reader testing,
  either without Project ARIA (baseline) or with the unpacked extension loaded.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\launch-sr-test.ps1 -Mode off
  powershell -ExecutionPolicy Bypass -File scripts\launch-sr-test.ps1 -Mode on

.NOTES
  Uses Edge because branded Chrome ignores --load-extension. Each run uses a
  throwaway profile so settings start at the defaults (protection ON, inspector ON).
  Expects the demo server (scripts\serve-demo.ps1) on http://localhost:8765.
#>
param(
    [ValidateSet('off', 'on')][string]$Mode = 'on',
    [int]$Port = 8765
)

$repoRoot = Split-Path -Parent $PSScriptRoot
$extension = Join-Path $repoRoot 'extension'
$edge = @('C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
          'C:\Program Files\Microsoft\Edge\Application\msedge.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { Write-Host '[Project ARIA] ERROR: Microsoft Edge not found.' -ForegroundColor Red; exit 1 }

try { Invoke-WebRequest "http://localhost:$Port/" -UseBasicParsing -TimeoutSec 3 | Out-Null }
catch { Write-Host "[Project ARIA] ERROR: demo server not running. Start scripts\serve-demo.ps1 first." -ForegroundColor Red; exit 1 }

$profileDir = Join-Path $env:TEMP ("project-aria-sr-" + $Mode + "-" + (Get-Date -Format 'HHmmss'))
$edgeArgs = @("--user-data-dir=`"$profileDir`"", '--no-first-run', '--no-default-browser-check', '--new-window', '--start-maximized')
if ($Mode -eq 'on') {
    # Quote paths: Windows PowerShell does not quote ArgumentList items containing spaces.
    $edgeArgs += @("--load-extension=`"$extension`"", "--disable-extensions-except=`"$extension`"")
} else {
    $edgeArgs += '--disable-extensions'
}
$url = "http://localhost:$Port/"
$edgeArgs += $url

Start-Process -FilePath $edge -ArgumentList $edgeArgs
Write-Host "[Project ARIA] Edge opened with Project ARIA $($Mode.ToUpper()) at $url" -ForegroundColor Green
Write-Host "  Profile: $profileDir"
if ($Mode -eq 'on') {
    Write-Host '  Close the inspector panel (x) before screen-reader testing: it lists the fakes'' labels.' -ForegroundColor Yellow
}
