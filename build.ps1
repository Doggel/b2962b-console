param(
    [string]$Python = 'python',
    [switch]$Portable,
    [switch]$Simulator
)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($Portable) {
        foreach ($name in 'Console', 'Simulator') {
            $flags = @('--onedir')
            if ($name -eq 'Simulator') { $flags += '--simulator' }
            & $Python -m PyInstaller --noconfirm --distpath dist/release --workpath "build/release-$name" B2962B_Console.spec -- @flags
            if ($LASTEXITCODE -ne 0) { throw "$name build failed" }
        }
        & $Python package_release.py
        if ($LASTEXITCODE -ne 0) { throw "Packaging failed with exit code $LASTEXITCODE" }
        return
    }
    if ($Simulator) {
        & $Python -m PyInstaller --noconfirm --distpath 'dist/simulator' --workpath 'build/simulator' B2962B_Console.spec -- --simulator
        if ($LASTEXITCODE -ne 0) {
            throw "Simulator packaging failed with exit code $LASTEXITCODE"
        }
        return
    }
    & $Python -m PyInstaller --noconfirm --distpath dist --workpath build B2962B_Console.spec
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE"
    }
    $config = Join-Path $PSScriptRoot 'dist\b2962b_scan.toml'
    if (-not (Test-Path -LiteralPath $config)) {
        Copy-Item -LiteralPath 'b2962b_scan.example.toml' -Destination $config
    }
}
finally {
    Pop-Location
}
