param(
    [string]$Version = "2.0",
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"

$DotnetExe = if (Test-Path "$env:LOCALAPPDATA\Microsoft\dotnet\dotnet.exe") {
    "$env:LOCALAPPDATA\Microsoft\dotnet\dotnet.exe"
} elseif (Get-Command dotnet -ErrorAction SilentlyContinue) {
    "dotnet"
} else {
    throw "Could not locate .NET 8 SDK (dotnet.exe)."
}

$IsccExe = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles}\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if (-not $IsccExe) {
    throw "Could not find Inno Setup 6 (ISCC.exe). Install JRSoftware.InnoSetup."
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
$WinAppDir = $PSScriptRoot
$DesktopProj = Join-Path $WinAppDir "src\Aiva.Desktop\Aiva.Desktop.csproj"
$TestProj = Join-Path $WinAppDir "tests\Aiva.Core.Tests\Aiva.Core.Tests.csproj"
$IssPath = Join-Path $WinAppDir "installer\AivaSetup.iss"
$PublishDir = Join-Path $WinAppDir "src\Aiva.Desktop\bin\x64\Release\net8.0-windows10.0.19041.0\win-x64\publish"

if (-not $SkipTests) {
    Write-Host "[1/3] Running Aiva.Core.Tests..." -ForegroundColor Cyan
    & $DotnetExe test $TestProj -c Release
    if ($LASTEXITCODE -ne 0) { throw "Tests failed." }
}

$VerParts = @($Version.Split('.') | Where-Object { $_ -ne "" })
while ($VerParts.Count -lt 4) { $VerParts += "0" }
$FourPartVersion = ($VerParts[0..3]) -join "."
$ThreePartVersion = ($VerParts[0..2]) -join "."
$ShortDisplayVersion = if ([int]$VerParts[2] -gt 0) { $ThreePartVersion } else { "$($VerParts[0]).$($VerParts[1])" }

Write-Host "[2/3] Publishing self-contained WinUI 3 app (AIVA $ShortDisplayVersion)..." -ForegroundColor Cyan
if (Test-Path $PublishDir) { Remove-Item $PublishDir -Recurse -Force }
& $DotnetExe publish $DesktopProj -c Release -r win-x64 -p:Platform=x64 -p:Version=$ThreePartVersion -p:AssemblyVersion=$FourPartVersion -p:FileVersion=$FourPartVersion -p:AssemblyTitle="AIVA $ShortDisplayVersion" --self-contained true
if ($LASTEXITCODE -ne 0) { throw "dotnet publish failed." }

Write-Host "[3/3] Packaging AIVA-Setup.exe with Inno Setup..." -ForegroundColor Cyan
& $IsccExe "/DAppVersion=$ShortDisplayVersion" "/DPublishDir=$PublishDir" $IssPath
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed." }

$OutExe = Join-Path $WinAppDir "dist\AIVA-Setup.exe"
Write-Host ""
Write-Host "Build complete: $OutExe" -ForegroundColor Green
Write-Host "Publish to your website release manifest with:"
Write-Host "  python `"$RepoRoot\scripts\release.py`" --platform windows --file `"$OutExe`" --version $ShortDisplayVersion --filename AIVA-Setup.exe"
