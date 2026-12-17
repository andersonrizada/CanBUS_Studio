# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
<#
.SYNOPSIS
    Compila o instalador Windows x64 do CANBUS Studio (Inno Setup 6).

.DESCRIPTION
    Usa o bundle validado pelo build portátil (dist\CANBUS-Studio-Portable), remove o portable.flag
    (a versão instalada grava dados em %LOCALAPPDATA%\CANBUS-Studio) e compila
    packaging\inno\canbus_studio.iss com o ISCC.exe.

.EXAMPLE
    .\scripts\build_installer.ps1              # gera o portátil se necessário e compila o instalador
    .\scripts\build_installer.ps1 -Rebuild     # força novo build do PyInstaller
#>
[CmdletBinding()]
param(
    [switch]$Rebuild,
    [string]$Iscc
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
$VersionFile = Get-Content (Join-Path $Root "src\canbus_studio\__version__.py") -Raw
$Version = [regex]::Match($VersionFile, '__version__\s*=\s*"([^"]+)"').Groups[1].Value
Write-Host "== CANBUS Studio $Version — instalador Windows x64 ==" -ForegroundColor Cyan

function Find-Iscc {
    param([string]$Hint)
    if ($Hint -and (Test-Path $Hint)) { return $Hint }
    $cmd = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    )
    foreach ($c in $candidates) { if ($c -and (Test-Path $c)) { return $c } }
    return $null
}

$IsccPath = Find-Iscc $Iscc
if (-not $IsccPath) {
    throw ("Inno Setup 6 (ISCC.exe) não encontrado. Instale com:`n" +
           "    winget install --id JRSoftware.InnoSetup -e`n" +
           "ou informe o caminho: .\scripts\build_installer.ps1 -Iscc 'C:\...\ISCC.exe'")
}

$Portable = Join-Path $Root "dist\CANBUS-Studio-Portable"
if ($Rebuild -or -not (Test-Path (Join-Path $Portable "CANBUS-Studio.exe"))) {
    & (Join-Path $PSScriptRoot "build_portable.ps1") -NoZip
}

$Stage = Join-Path $Root "build\installer\app"
Write-Host "-> Preparando $Stage"
if (Test-Path $Stage) { Remove-Item -Recurse -Force $Stage }
New-Item -ItemType Directory -Force -Path (Split-Path $Stage) | Out-Null
Copy-Item -Recurse $Portable $Stage
Remove-Item -Force (Join-Path $Stage "portable.flag") -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force (Join-Path $Stage "data") -ErrorAction SilentlyContinue

$OutDir = Join-Path $Root "dist"
Write-Host "-> ISCC: $IsccPath"
& $IsccPath "/DAppVersion=$Version" "/DRootDir=$Root" "/DSourceDir=$Stage" "/DOutputDir=$OutDir" `
    (Join-Path $Root "packaging\inno\canbus_studio.iss")
if ($LASTEXITCODE -ne 0) { throw "ISCC falhou (código $LASTEXITCODE)" }

$Setup = Join-Path $OutDir "CANBUS-Studio-Setup-$Version-x64.exe"
$size = "{0:N1} MB" -f ((Get-Item $Setup).Length / 1MB)
Write-Host "== Concluído: $Setup ($size) ==" -ForegroundColor Cyan
