param([switch]$Force)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$native = Join-Path $root 'runo-desktop'
$manifest = Join-Path $native 'Cargo.toml'
# GNU windres needs a short path if the checkout is in a folder with spaces.
$build = [IO.Directory]::CreateDirectory((Join-Path $root 'build')).FullName
if ($build.Contains(' ')) {
    $build = (New-Object -ComObject Scripting.FileSystemObject).GetFolder($build).ShortPath
}
$out = Join-Path $build 'runo-target'
if ($out.Contains(' ')) { $out = Join-Path $env:TEMP 'runfold-runo-target' }
if ($out.Contains(' ')) { throw 'MinGW needs a build or TEMP directory without spaces.' }

# A UI-only update does not require Cargo or replacing a running binary.
# MSVC builds can statically link WebView2Loader, GNU builds ship the DLL.
$exe = Join-Path $out 'release/runfold-runo.exe'
$binary = Get-Item -LiteralPath $exe -ErrorAction SilentlyContinue
$needsBuild = $Force -or !$binary -or !$out.StartsWith($build)
if (!$needsBuild) {
    $inputs = @(Get-ChildItem -LiteralPath $native -File)
    $inputs += Get-ChildItem -LiteralPath (Join-Path $native 'src'),(Join-Path $native 'icons') -File -Recurse
    $needsBuild = $inputs | Where-Object { $_.LastWriteTimeUtc -gt $binary.LastWriteTimeUtc } | Select-Object -First 1
}
if ($needsBuild) {
    # Explorer or a terminal opened before rustup was installed can still
    # have the old PATH. Use the user-local proxy without changing the shell.
    $cargo = (Get-Command cargo.exe -CommandType Application -ErrorAction SilentlyContinue).Source
    if (!$cargo) { $cargo = Join-Path $HOME '.cargo/bin/cargo.exe' }
    if (!(Test-Path -LiteralPath $cargo -PathType Leaf)) { throw 'Rust/Cargo is not installed.' }
    & $cargo build --release --locked --manifest-path $manifest --target-dir $out -j 4 | Out-Host
    if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $exe)) { throw 'Runo build failed' }
}
return $exe
