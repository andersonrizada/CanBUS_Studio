# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
<#
.SYNOPSIS
    Gera a edição portátil do CANBUS Studio (PyInstaller onedir) e o ZIP de distribuição.

.DESCRIPTION
    1. Gera THIRD_PARTY_LICENSES.txt a partir do ambiente virtual
    2. Executa o PyInstaller com packaging\pyinstaller\canbus_studio.spec
    3. Monta dist\CANBUS-Studio-Portable (portable.flag, licenses\, resources\, README.txt)
    4. Executa um teste de fumaça do executável (--smoke-test)
    5. Compacta em dist\CANBUS-Studio-<versão>-Portable-x64.zip

.EXAMPLE
    .\scripts\build_portable.ps1
    .\scripts\build_portable.ps1 -SkipSmokeTest -NoZip
#>
[CmdletBinding()]
param(
    [switch]$SkipSmokeTest,
    [switch]$NoZip,
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { throw "Ambiente virtual não encontrado em $Python. Crie-o com: py -3.12 -m venv .venv" }

$VersionFile = Get-Content (Join-Path $Root "src\canbus_studio\__version__.py") -Raw
$Version = [regex]::Match($VersionFile, '__version__\s*=\s*"([^"]+)"').Groups[1].Value
Write-Host "== CANBUS Studio $Version — build portátil ==" -ForegroundColor Cyan

$Build = Join-Path $Root "build\pyinstaller"
$Dist = Join-Path $Root "dist"
$Bundle = Join-Path $Build "dist\CANBUS-Studio"
$Portable = Join-Path $Dist "CANBUS-Studio-Portable"

if ($Clean -and (Test-Path $Build)) { Remove-Item -Recurse -Force $Build }
New-Item -ItemType Directory -Force -Path $Dist | Out-Null

Write-Host "-> Inventário de licenças"
& $Python (Join-Path $Root "scripts\collect_licenses.py")
if ($LASTEXITCODE -ne 0) { throw "Falha ao gerar THIRD_PARTY_LICENSES.txt" }

Write-Host "-> PyInstaller (onedir)"
& $Python -m PyInstaller --noconfirm --clean `
    --distpath (Join-Path $Build "dist") --workpath (Join-Path $Build "work") `
    (Join-Path $Root "packaging\pyinstaller\canbus_studio.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou (código $LASTEXITCODE)" }

Write-Host "-> Montando $Portable"
if (Test-Path $Portable) { Remove-Item -Recurse -Force $Portable }
Copy-Item -Recurse $Bundle $Portable
New-Item -ItemType File -Force -Path (Join-Path $Portable "portable.flag") | Out-Null
$Lic = New-Item -ItemType Directory -Force -Path (Join-Path $Portable "licenses")
Copy-Item (Join-Path $Root "packaging\licenses\THIRD_PARTY_LICENSES.txt") $Lic
Copy-Item (Join-Path $Root "LICENSE") (Join-Path $Lic "LICENSE.txt")
$Res = New-Item -ItemType Directory -Force -Path (Join-Path $Portable "resources")
Copy-Item -Recurse (Join-Path $Root "src\canbus_studio\resources\dbc") $Res
$Ex = New-Item -ItemType Directory -Force -Path (Join-Path $Res "scripts")
Get-ChildItem (Join-Path $Root "src\canbus_studio\scripting\templates\*.py") |
    Where-Object { $_.Name -notlike "__*" } | Copy-Item -Destination $Ex
Copy-Item (Join-Path $Root "packaging\README_portable.txt") (Join-Path $Portable "README.txt")

if (-not $SkipSmokeTest) {
    Write-Host "-> Teste de fumaça do executável"
    $Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("canbus_smoke_" + [guid]::NewGuid().ToString("N"))
    $Exe = Join-Path $Portable "CANBUS-Studio.exe"
    $p = Start-Process -FilePath $Exe -ArgumentList @("--data-dir", "`"$Tmp`"", "--virtual", "--smoke-test", "6000") `
        -PassThru -Wait
    $log = Join-Path $Tmp "logs\app.log"
    if ($p.ExitCode -ne 0) { throw "Executável terminou com código $($p.ExitCode). Veja $log" }
    if (-not (Test-Path $log)) { throw "Log não gerado em $log" }
    $content = Get-Content $log -Raw
    if ($content -notmatch "Conectado: Virtual CAN") { throw "Virtual CAN não conectou no executável. Veja $log" }
    if ($content -match "\| (CRITICAL|ERROR) ") { throw "Erros registrados no log do executável. Veja $log" }
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
    Write-Host "   OK (Virtual CAN conectado, sem erros no log)" -ForegroundColor Green

    Write-Host "-> Autoteste do pacote (--self-test)"
    $Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("canbus_selftest_" + [guid]::NewGuid().ToString("N"))
    $p = Start-Process -FilePath $Exe -ArgumentList @("--data-dir", "`"$Tmp`"", "--self-test") -PassThru -Wait
    $report = Join-Path $Tmp "logs\selftest.txt"
    if (Test-Path $report) { Get-Content $report -Encoding UTF8 | ForEach-Object { Write-Host "   $_" } }
    if ($p.ExitCode -ne 0) { throw "Autoteste do executável falhou (código $($p.ExitCode)). Veja $report" }
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}

if (-not $NoZip) {
    $Zip = Join-Path $Dist "CANBUS-Studio-$Version-Portable-x64.zip"
    Write-Host "-> Compactando $Zip"
    if (Test-Path $Zip) { Remove-Item -Force $Zip }
    # O antivírus pode manter o executável recém-executado bloqueado por alguns segundos
    for ($i = 1; $i -le 5; $i++) {
        try {
            Compress-Archive -Path $Portable -DestinationPath $Zip -CompressionLevel Optimal -ErrorAction Stop
            break
        } catch {
            if ($i -eq 5) { throw }
            Write-Host "   arquivo em uso, nova tentativa em 3 s ($i/5)…"
            if (Test-Path $Zip) { Remove-Item -Force $Zip }
            Start-Sleep -Seconds 3
        }
    }
    $size = "{0:N1} MB" -f ((Get-Item $Zip).Length / 1MB)
    Write-Host "   $size" -ForegroundColor Green
}

$bundleSize = "{0:N0} MB" -f ((Get-ChildItem -Recurse $Portable | Measure-Object -Property Length -Sum).Sum / 1MB)
Write-Host "== Concluído: $Portable ($bundleSize) ==" -ForegroundColor Cyan
