param([switch]$Check)
$ErrorActionPreference = 'Stop'
$manifest = Join-Path $PSScriptRoot 'src-tauri/Cargo.toml'
# GNU windres fails when the generated resource directory contains spaces.
$out = Join-Path $env:TEMP 'runfold-runo-05-target'
if ($out.Contains(' ')) {
    throw 'Set TEMP to a private path without spaces for this MinGW build.'
}
cargo build --manifest-path $manifest --locked --target-dir $out
if ($LASTEXITCODE -ne 0) { throw 'Cargo build failed' }
$exe = Join-Path $out 'debug/runo-preview.exe'
if ($Check) {
    $proc = Start-Process -FilePath $exe -ArgumentList '--smoke-test' -WindowStyle Hidden -PassThru
    if (!$proc.WaitForExit(26000)) { throw 'Native preview check timed out' }
    if ($proc.ExitCode -ne 0) { throw "Native check failed ($($proc.ExitCode))" }
    Write-Output 'Native preview check passed'
} else {
    & $exe
}

