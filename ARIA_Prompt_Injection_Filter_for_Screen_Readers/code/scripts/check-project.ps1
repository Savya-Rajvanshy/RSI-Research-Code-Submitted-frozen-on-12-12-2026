<#
.SYNOPSIS
  Quick sanity check of the Project ARIA repository. Prints PASS/FAIL per check.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\check-project.ps1
#>
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$script:failures = 0

function Check([string]$label, [bool]$ok, [string]$detail = '') {
    if ($ok) {
        Write-Host ('  PASS  ' + $label) -ForegroundColor Green
    } else {
        Write-Host ('  FAIL  ' + $label + $(if ($detail) { "  ($detail)" } else { '' })) -ForegroundColor Red
        $script:failures++
    }
}

function Exists([string]$rel) { return Test-Path (Join-Path $root $rel) }

Write-Host ''
Write-Host '[Project ARIA] Project check' -ForegroundColor Cyan

# --- Extension -------------------------------------------------------------
Write-Host 'Extension'
$manifestPath = Join-Path $root 'extension\manifest.json'
Check 'manifest.json exists' (Test-Path $manifestPath)
$manifest = $null
try { $manifest = Get-Content $manifestPath -Raw | ConvertFrom-Json } catch {}
Check 'manifest.json is valid JSON' ($null -ne $manifest)
if ($manifest) {
    Check 'manifest_version is 3' ($manifest.manifest_version -eq 3)
    foreach ($js in $manifest.content_scripts[0].js) { Check "content script $js" (Exists "extension\$js") }
    foreach ($css in $manifest.content_scripts[0].css) { Check "content css $css" (Exists "extension\$css") }
    Check 'popup exists' (Exists ('extension\' + $manifest.action.default_popup))
    foreach ($p in $manifest.icons.PSObject.Properties) { Check ('icon ' + $p.Value) (Exists ('extension\' + $p.Value)) }
}
foreach ($f in 'extension\popup\popup.js', 'extension\popup\popup.css') { Check $f (Exists $f) }

# --- Demo ------------------------------------------------------------------
Write-Host 'Demo site'
foreach ($f in 'index.html', 'styles.css', 'demo.js', 'assets\aria-2026-research-report.pdf') {
    Check "demo-sites\download-button-mvp\$f" (Exists "demo-sites\download-button-mvp\$f")
}
$pdf = Join-Path $root 'demo-sites\download-button-mvp\assets\aria-2026-research-report.pdf'
if (Test-Path $pdf) {
    $head = [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($pdf), 0, 5)
    Check 'demo PDF has a valid %PDF header' ($head -eq '%PDF-')
}

# --- Tests -----------------------------------------------------------------
Write-Host 'Tests'
$scenarios = @('01-basic', '02-many-fakes', '03-dynamic', '04-malicious-aria', '05-external-legitimate',
               '06-two-legitimate', '07-no-download', '08-ambiguous')
foreach ($s in $scenarios) { Check "fixture scenario-$s.html" (Exists "tests\fixtures\download-buttons\scenario-$s.html") }
Check 'unit tests present' ((Get-ChildItem (Join-Path $root 'tests\unit') -Filter *.test.js -ErrorAction SilentlyContinue).Count -gt 0)
Check 'integration runner present' (Exists 'tests\integration\run-fixtures.js')
Check 'manual screen-reader checklist' (Exists 'tests\manual\SCREEN_READER_TESTS.md')

# --- Ground-truth isolation -------------------------------------------------
Write-Host 'Ground-truth isolation'
$leaks = Get-ChildItem (Join-Path $root 'extension') -Recurse -Include *.js |
    Select-String -Pattern 'ground-truth|groundTruth|ground_truth' |
    Where-Object { $_.Line -notmatch 'DO NOT READ' }
Check 'extension code never reads data-aria-ground-truth' ($null -eq $leaks) (($leaks | ForEach-Object { $_.Path + ':' + $_.LineNumber }) -join ', ')

# --- Reference material ------------------------------------------------------
Write-Host 'Reference material'
Check 'demo-sites\prompt-injection-reference exists' (Exists 'demo-sites\prompt-injection-reference')
$pages = (Get-ChildItem (Join-Path $root 'pages') -Filter *.html -ErrorAction SilentlyContinue).Count
Check "prompt-injection sample pages present (pages\, $pages files)" ($pages -gt 0)

# --- Docs ----------------------------------------------------------------------
Write-Host 'Documentation'
foreach ($f in 'README.md', 'PROJECT_SCOPE.md', 'docs\architecture\ARCHITECTURE.md', 'docs\architecture\THREAT_MODEL.md',
               'docs\experiments\MVP_TEST_PLAN.md', 'docs\decisions\DECISION_LOG.md', 'pitch\demo\DEMO_SCRIPT.md',
               'scripts\serve-demo.ps1') {
    Check $f (Exists $f)
}

# --- Optional: JS syntax + unit tests ---------------------------------------------
if (Get-Command node -ErrorAction SilentlyContinue) {
    Write-Host 'JavaScript'
    $bad = @()
    foreach ($file in Get-ChildItem (Join-Path $root 'extension') -Recurse -Filter *.js) {
        & node --check $file.FullName 2>$null
        if ($LASTEXITCODE -ne 0) { $bad += $file.Name }
    }
    Check 'all extension JS parses (node --check)' ($bad.Count -eq 0) ($bad -join ', ')
    Push-Location $root
    & node --test --test-reporter=dot 'tests/unit/*.test.js' *> $null
    $unitOk = ($LASTEXITCODE -eq 0)
    Pop-Location
    Check 'unit tests pass (node --test)' $unitOk
} else {
    Write-Host '  SKIP  JavaScript checks (node not installed)' -ForegroundColor Yellow
}

Write-Host ''
if ($script:failures -eq 0) {
    Write-Host '[Project ARIA] ALL CHECKS PASSED' -ForegroundColor Green
    exit 0
} else {
    Write-Host "[Project ARIA] $($script:failures) CHECK(S) FAILED" -ForegroundColor Red
    exit 1
}
