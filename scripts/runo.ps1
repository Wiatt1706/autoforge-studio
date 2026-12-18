param(
    [ValidateRange(1,65535)][int]$Port = 18766,
    [switch]$Check,
    [switch]$Local
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if ($Local -and !$PSBoundParameters.ContainsKey('Port')) { $Port = 18767 }
$manifest = Join-Path $root "runo-desktop/Cargo.toml"
# Keep native artifacts on the project drive. GNU windres needs the short
# path when the checkout is inside a folder such as "open source".
$build = [IO.Directory]::CreateDirectory((Join-Path $root "build")).FullName
if ($build.Contains(' ')) {
    $build = (New-Object -ComObject Scripting.FileSystemObject).GetFolder($build).ShortPath
}
$out = Join-Path $build "runo-target"
if ($out.Contains(' ')) { $out = Join-Path $env:TEMP "runfold-runo-target" }
if ($out.Contains(' ')) { throw 'MinGW needs a build or TEMP directory without spaces.' }
& (Join-Path $PSScriptRoot "ensure-frontend.ps1")
$exe = Join-Path $out "release/runfold-runo.exe"
$binary = Get-Item -LiteralPath $exe -ErrorAction SilentlyContinue
$loader = Join-Path $out "release/WebView2Loader.dll"
# The WebView consumes the separately built frontend. A UI-only edit should
# not trigger another native link or try to replace a running executable.
$needsBuild = $Check -or !$binary -or !(Test-Path -LiteralPath $loader) -or !$out.StartsWith($build)
if (!$needsBuild) {
    $native = Split-Path -Parent $manifest
    $inputs = @(Get-ChildItem -LiteralPath $native -File)
    $inputs += Get-ChildItem -LiteralPath (Join-Path $native "src"),(Join-Path $native "icons") -File -Recurse
    $needsBuild = $inputs | Where-Object { $_.LastWriteTimeUtc -gt $binary.LastWriteTimeUtc } | Select-Object -First 1
}
if ($needsBuild) {
    cargo build --release --locked --manifest-path $manifest --target-dir $out -j 4
    if ($LASTEXITCODE -ne 0) { throw 'Runo build failed' }
}
if ($Check) {
    & (Join-Path $root "backend/.venv/Scripts/python.exe") (Join-Path $root "frontend/tests/runo.py") --native $exe
    if ($LASTEXITCODE -ne 0) { throw "Runo native check failed ($LASTEXITCODE)" }
    return
}

# Reuse Studio when available. A background service started here remains
# under the regular launcher so closing Runo never shuts down its queue.
$previousPort = $env:AUTOFORGE_PORT
$previousVite = $env:AUTOFORGE_VITE_PORT
$previousData = $env:AUTOFORGE_DATA_DIR
$previousLocal = $env:RUNFOLD_RUNO_LOCAL
try {
    $env:AUTOFORGE_PORT = "$Port"
    if ($Local) {
        $env:RUNFOLD_RUNO_LOCAL = "1"
        $env:AUTOFORGE_DATA_DIR = Join-Path $root ".runfold/runo-local-$Port"
    }
    if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -notcontains $Port) {
        & (Join-Path $PSScriptRoot "start.ps1") -BackendOnly -NoReload -NoBrowser -Port $Port
    }
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -UseBasicParsing -TimeoutSec 5
    if ($health.engine -ne "Runfold" -or $health.runo_protocol -ne 1) {
        throw "Port $Port needs the current Runfold backend. Restart it after pending tasks finish."
    }
    if ([bool]$health.runo_local -ne [bool]$Local) { throw "Port $Port is using a different Runfold profile." }
    $proc = Start-Process -FilePath $exe -WindowStyle Hidden -PassThru
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while (!$proc.HasExited -and $proc.MainWindowHandle -eq [IntPtr]::Zero -and $timer.Elapsed.TotalSeconds -lt 22) {
        Start-Sleep -Milliseconds 120
        $proc.Refresh()
    }
    if ($proc.HasExited -and $proc.ExitCode -ne 0) {
        if ($proc.ExitCode -eq 6) { Write-Host "Runo is already running on port $Port." }
        else { throw "Runo failed to open ($($proc.ExitCode)). Check the Studio service and WebView2." }
    }
    elseif (!$proc.HasExited) {
        if ($proc.MainWindowHandle -eq [IntPtr]::Zero) { throw "Runo is running but did not show a window." }
        Write-Host "Runo PID $($proc.Id)  http://127.0.0.1:$Port/?runo=1"
    }
} finally {
    $env:AUTOFORGE_PORT = $previousPort
    $env:AUTOFORGE_VITE_PORT = $previousVite
    $env:AUTOFORGE_DATA_DIR = $previousData
    $env:RUNFOLD_RUNO_LOCAL = $previousLocal
}
