[CmdletBinding()]
param(
    [string]$IsccPath,
    [switch]$SkipAppBuild,
    [string]$WebView2BootstrapperPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$projectRoot = Split-Path -Parent $PSScriptRoot
$cacheDirectory = Join-Path $env:LOCALAPPDATA 'Temp\opencode\gta-script-hub-packaging'
$releaseDirectory = Join-Path $projectRoot 'artifacts\release'

function Assert-TrustedPublisher([string]$Path, [string]$Publisher) {
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($signature.Status -ne 'Valid' -or
        $null -eq $signature.SignerCertificate -or
        $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne $Publisher) {
        throw "Invalid Authenticode signature or unexpected publisher for '$Path' (expected $Publisher, status $($signature.Status))."
    }
    return $signature
}

function Get-Compiler {
    if ($IsccPath) {
        return (Resolve-Path -LiteralPath $IsccPath).Path
    }
    $cachedCompiler = Join-Path $cacheDirectory 'InnoSetup-6.7.4\ISCC.exe'
    if (Test-Path -LiteralPath $cachedCompiler -PathType Leaf) { return $cachedCompiler }

    # Pinned release linked by https://jrsoftware.org/inno-setup/downloads.
    $compilerInstaller = Join-Path $cacheDirectory 'innosetup-6.7.4.exe'
    if (-not (Test-Path -LiteralPath $compilerInstaller)) {
        Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe' -OutFile $compilerInstaller
    }
    $null = Assert-TrustedPublisher $compilerInstaller 'Pyrsys B.V.'
    $compilerDirectory = Join-Path $cacheDirectory 'InnoSetup-6.7.4'
    $installProcess = Start-Process -FilePath $compilerInstaller -ArgumentList @(
        '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-', '/CURRENTUSER',
        '/NOICONS', '/TASKS=""', ('/DIR="{0}"' -f $compilerDirectory)
    ) -Wait -PassThru
    if ($installProcess.ExitCode -ne 0) {
        throw "Inno Setup compiler installation failed with exit code $($installProcess.ExitCode). Pass -IsccPath to use an existing compiler."
    }
    return (Resolve-Path -LiteralPath (Join-Path $compilerDirectory 'ISCC.exe')).Path
}

New-Item -ItemType Directory -Force -Path $cacheDirectory, $releaseDirectory | Out-Null
$versionFile = Join-Path $projectRoot 'launcher\version.py'
$versionMatch = [regex]::Match((Get-Content -LiteralPath $versionFile -Raw), '(?m)^APP_VERSION\s*=\s*["''](?<version>\d+\.\d+\.\d+)["'']\s*$')
if (-not $versionMatch.Success) {
    throw 'launcher/version.py must define APP_VERSION as a three-part numeric string (for example, "1.0.0").'
}
$appVersion = $versionMatch.Groups['version'].Value
if (-not $SkipAppBuild) {
    Push-Location $projectRoot
    try {
        & (Join-Path $projectRoot 'build.bat')
        if ($LASTEXITCODE -ne 0) { throw "Application build failed with exit code $LASTEXITCODE." }
    } finally { Pop-Location }
}
$appExecutable = Join-Path $projectRoot 'gta-script-hub.exe'
if (-not (Test-Path -LiteralPath $appExecutable -PathType Leaf)) {
    throw "Application executable is missing: $appExecutable"
}
$sourceInputs = @(
    Get-Item -LiteralPath (Join-Path $projectRoot 'app.py'), (Join-Path $projectRoot 'requirements.txt'), (Join-Path $PSScriptRoot 'gta-script-hub.spec')
    foreach ($directory in @('launcher', 'autofish', 'scripts', 'web', 'data', 'assets')) {
        Get-ChildItem -LiteralPath (Join-Path $projectRoot $directory) -File -Recurse |
            Where-Object { $_.Extension -notin @('.pyc', '.pyo') -and $_.FullName -notmatch '[\\/]__pycache__[\\/]' }
    }
)
$newerInput = $sourceInputs | Where-Object { $_.LastWriteTimeUtc -gt (Get-Item -LiteralPath $appExecutable).LastWriteTimeUtc } | Select-Object -First 1
if ($newerInput) { throw "Application executable is older than input '$($newerInput.FullName)'. Rebuild the application before packaging." }
$appHash = (Get-FileHash -LiteralPath $appExecutable -Algorithm SHA256).Hash.ToLowerInvariant()
$smokeReportPath = Join-Path $projectRoot 'artifacts\packaging-smoke.json'
& (Join-Path $PSScriptRoot 'verify_installer.ps1') -SmokeOnly -ExecutablePath $appExecutable -SmokeReportPath $smokeReportPath

$compiler = Get-Compiler
if (-not $WebView2BootstrapperPath) {
    $WebView2BootstrapperPath = Join-Path $cacheDirectory 'MicrosoftEdgeWebview2Setup.exe'
    Invoke-WebRequest -UseBasicParsing -Uri 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $WebView2BootstrapperPath
}
$WebView2BootstrapperPath = (Resolve-Path -LiteralPath $WebView2BootstrapperPath).Path
$webViewSignature = Assert-TrustedPublisher $WebView2BootstrapperPath 'Microsoft Corporation'
$runtimeHash = (Get-FileHash -LiteralPath $WebView2BootstrapperPath -Algorithm SHA256).Hash.ToLowerInvariant()
$installerPath = Join-Path $releaseDirectory "GTA-Script-Hub-Setup-$appVersion.exe"
$compilerOutput = & $compiler "/DAppVersion=$appVersion" "/DAppExecutable=$appExecutable" "/DWebView2Bootstrapper=$WebView2BootstrapperPath" "/DReleaseDirectory=$releaseDirectory" (Join-Path $PSScriptRoot 'installer.iss')
$compilerExitCode = $LASTEXITCODE
$compilerOutput | ForEach-Object { Write-Host $_ }
if ($compilerExitCode -ne 0) { throw "Inno Setup compilation failed with exit code $compilerExitCode." }
$compilerVersionMatch = [regex]::Match(($compilerOutput -join "`n"), '(?m)^Compiler engine version: (.+)$')
if ((Get-FileHash -LiteralPath $appExecutable -Algorithm SHA256).Hash.ToLowerInvariant() -ne $appHash -or
    (Get-FileHash -LiteralPath $WebView2BootstrapperPath -Algorithm SHA256).Hash.ToLowerInvariant() -ne $runtimeHash) {
    throw 'A packaging input changed during compilation. Rebuild from stable inputs.'
}
$installerHash = (Get-FileHash -LiteralPath $installerPath -Algorithm SHA256).Hash.ToLowerInvariant()
"$installerHash  $(Split-Path -Leaf $installerPath)" | Set-Content -LiteralPath (Join-Path $releaseDirectory 'SHA256SUMS') -Encoding ASCII
[ordered]@{
    app_version = $appVersion
    app_build_performed = -not [bool]$SkipAppBuild
    app_smoke_verified = $true
    app_smoke_version = (Get-Content -LiteralPath $smokeReportPath -Raw | ConvertFrom-Json).version
    app_executable_sha256 = $appHash
    installer_sha256 = $installerHash
    installer_signature = [string](Get-AuthenticodeSignature -LiteralPath $installerPath).Status
    webview2_bootstrapper_sha256 = $runtimeHash
    webview2_publisher = $webViewSignature.SignerCertificate.GetNameInfo('SimpleName', $false)
    compiler_version = $compilerVersionMatch.Groups[1].Value.Trim()
} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $releaseDirectory 'build-info.json') -Encoding UTF8
& (Join-Path $PSScriptRoot 'verify_installer.ps1') -InstallerPath $installerPath
Write-Host "Installer built: $installerPath"
