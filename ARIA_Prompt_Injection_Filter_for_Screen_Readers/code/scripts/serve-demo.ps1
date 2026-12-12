<#
.SYNOPSIS
  Serve the Project ARIA demo site on http://localhost:8765

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\serve-demo.ps1
  powershell -ExecutionPolicy Bypass -File scripts\serve-demo.ps1 -Fixtures   # serve repo root (test fixtures too)
#>
param(
    [int]$Port = 8765,
    [switch]$Fixtures
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot

if ($Fixtures) {
    $serveDir = $repoRoot
    $openUrl = "http://localhost:$Port/tests/fixtures/download-buttons/  (demo: http://localhost:$Port/demo-sites/download-button-mvp/)"
} else {
    $serveDir = Join-Path $repoRoot 'demo-sites\download-button-mvp'
    $openUrl = "http://localhost:$Port"
}

if (-not (Test-Path (Join-Path $serveDir 'index.html')) -and -not $Fixtures) {
    Write-Host "[Project ARIA] ERROR: demo page not found in $serveDir" -ForegroundColor Red
    exit 1
}

Set-Location $serveDir
Write-Host ''
Write-Host '[Project ARIA] Demo server' -ForegroundColor Cyan
Write-Host "  Serving: $serveDir"
Write-Host "  Open:    $openUrl" -ForegroundColor Green
Write-Host '  Stop:    Ctrl+C'
Write-Host ''

function Test-Command($name) { return [bool](Get-Command $name -ErrorAction SilentlyContinue) }

if (Test-Command 'py') {
    & py -m http.server $Port --bind 127.0.0.1
} elseif (Test-Command 'python') {
    & python -m http.server $Port --bind 127.0.0.1
} elseif (Test-Command 'node') {
    & node (Join-Path $repoRoot 'scripts\static-server.js') $serveDir $Port
} else {
    Write-Host '[Project ARIA] ERROR: no local server available.' -ForegroundColor Red
    Write-Host '  Install Python 3 (https://www.python.org/downloads/) or Node.js (https://nodejs.org/),'
    Write-Host '  then run this script again.'
    exit 1
}
