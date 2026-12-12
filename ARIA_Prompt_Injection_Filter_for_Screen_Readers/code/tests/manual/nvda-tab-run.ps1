<#
.SYNOPSIS
  Scripted NVDA run on the demo page: reload, let NVDA read, then press Tab N times,
  and extract exactly what NVDA spoke from its log.

.DESCRIPTION
  Prerequisites:
    1. Demo server running (scripts\serve-demo.ps1).
    2. Edge window open on the demo page (scripts\launch-sr-test.ps1 -Mode off|on).
       For -Mode on, close the inspector panel first (it reads the fakes' labels aloud).
    3. NVDA started with speech logging:
         & "C:\Program Files\NVDA\nvda.exe" --log-level=12 --log-file="$env:TEMP\nvda-aria.log"
       Recommended NVDA settings: mouse tracking off, typed-character echo off.
  Keys are only sent while the demo window is in the foreground; the run aborts otherwise.
  Do not touch the keyboard or mouse during a run.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tests\manual\nvda-tab-run.ps1 -Label off
#>
param([string]$Label = 'off', [int]$ReadSeconds = 75, [int]$Tabs = 20)

Add-Type @"
using System; using System.Runtime.InteropServices; using System.Text;
public class FG {
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  public static string Title() { var sb = new StringBuilder(512); GetWindowText(GetForegroundWindow(), sb, 512); return sb.ToString(); }
}
"@

$expected = '2026 Accessible Web Research Report'
$log = "$env:TEMP\nvda-aria.log"
$ws = New-Object -ComObject WScript.Shell

function Assert-Demo([string]$step) {
    $t = [FG]::Title()
    if (-not $t.StartsWith($expected)) {
        "ABORTED at $step : foreground window is not the demo page"
        exit 3
    }
}

if (-not [FG]::Title().StartsWith($expected) -and -not $ws.AppActivate($expected)) { 'ABORTED: demo window not found'; exit 2 }
Start-Sleep -Milliseconds 800
Assert-Demo 'start'

$startLine = (Get-Content $log).Count
$ws.SendKeys('{F5}')
"reloaded " + (Get-Date -Format HH:mm:ss.fff)
for ($i = 0; $i -lt $ReadSeconds; $i++) { Start-Sleep -Seconds 1; Assert-Demo "read-through second $i" }
"tab pass " + (Get-Date -Format HH:mm:ss.fff)
for ($i = 1; $i -le $Tabs; $i++) {
    Assert-Demo "tab $i"
    $ws.SendKeys('{TAB}')
    Start-Sleep -Milliseconds 1300
}
Start-Sleep -Milliseconds 800
$endLine = (Get-Content $log).Count
"done " + (Get-Date -Format HH:mm:ss.fff)

# Extract only NVDA speech between start and end of this run.
$lines = (Get-Content $log -Encoding UTF8)[$startLine..($endLine - 1)]
$out = @()
for ($i = 0; $i -lt $lines.Count - 1; $i++) {
    if ($lines[$i] -match '^IO - speech\.speech\.speak \(([\d:.]+)\)') {
        $text = $lines[$i + 1] -replace '^Speaking \[', '' -replace "LangChangeCommand \('en_US'\), ", '' -replace ', CancellableSpeech \(still valid\)', '' -replace '\]$', ''
        $out += "$($matches[1])  $text"
    }
}
$file = "$env:TEMP\nvda-$Label-transcript.txt"
$out | Set-Content $file -Encoding UTF8
"utterances: $($out.Count) -> $file"
