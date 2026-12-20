[CmdletBinding()]
param(
    [string]$IsccPath,
    [switch]$SkipAppBuild,
    [string]$WebView2BootstrapperPath,
    [string]$SignCertificatePfx,
    [string]$SignCertificatePassword,
    [string]$SignTimestampUrl = 'http://timestamp.sectigo.com'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$projectRoot = Split-Path -Parent $PSScriptRoot
$cacheDirectory = Join-Path $env:LOCALAPPDATA 'Temp\opencode\gta-script-hub-packaging'
$releaseDirectory = Join-Path $projectRoot 'artifacts\release'

if (-not $SignCertificatePfx -and $env:SIGN_CERT_PFX) {
    $SignCertificatePfx = $env:SIGN_CERT_PFX
}
if (-not $SignCertificatePassword -and $env:SIGN_CERT_PASSWORD) {
    $SignCertificatePassword = $env:SIGN_CERT_PASSWORD
}

function Assert-TrustedPublisher([string]$Path, [string]$Publisher) {
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($signature.Status -ne 'Valid' -or
        $null -eq $signature.SignerCertificate -or
        $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne $Publisher) {
        throw "Invalid Authenticode signature or unexpected publisher for '$Path' (expected $Publisher, status $($signature.Status))."
    }
    return $signature
}

function Resolve-CodeSignTool {
    $command = Get-Command 'signtool.exe' -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    if ($env:SIGNTOOL_PATH) {
        if (Test-Path -LiteralPath $env:SIGNTOOL_PATH -PathType Leaf) {
            return (Resolve-Path -LiteralPath $env:SIGNTOOL_PATH).Path
        }
        throw "SIGNTOOL_PATH does not point to a file: $env:SIGNTOOL_PATH"
    }
    $programFilesX86 = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
    if ($programFilesX86) {
        $kitsRoot = Join-Path $programFilesX86 'Windows Kits\10\bin'
        if (Test-Path -LiteralPath $kitsRoot -PathType Container) {
            $candidate = Get-ChildItem -LiteralPath $kitsRoot -Directory -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending |
                ForEach-Object { Join-Path $_.FullName 'x64\signtool.exe' } |
                Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
                Select-Object -First 1
            if ($candidate) { return $candidate }
        }
    }
    throw 'Code-signing requested but signtool.exe was not found. Install the Windows SDK, add signtool.exe to PATH, or set SIGNTOOL_PATH.'
}

function Invoke-CodeSign {
    param(
        [string]$SignTool,
        [string]$Path,
        [string]$CertificatePfx,
        [string]$CertificatePassword,
        [string]$TimestampUrl
    )
    & $SignTool sign /fd sha256 /td sha256 /tr $TimestampUrl /f $CertificatePfx /p $CertificatePassword $Path
    if ($LASTEXITCODE -ne 0) { throw "signtool failed to sign '$Path' (exit $LASTEXITCODE)." }
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($signature.Status -ne 'Valid' -or $null -eq $signature.SignerCertificate) {
        throw "Authenticode verification failed for '$Path' (status: $($signature.Status))."
    }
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
$signTool = $null
if ($SignCertificatePfx) {
    if (-not $SignCertificatePassword) {
        throw 'Code-signing requested but no certificate password was supplied. Pass -SignCertificatePassword or set SIGN_CERT_PASSWORD.'
    }
    if (-not (Test-Path -LiteralPath $SignCertificatePfx -PathType Leaf)) {
        throw "Signing certificate was not found: $SignCertificatePfx"
    }
    $resolvedCertificate = (Resolve-Path -LiteralPath $SignCertificatePfx).Path
    if ($env:SIGN_CERT_PFX -and
        [System.IO.Path]::GetFullPath($env:SIGN_CERT_PFX) -ine $resolvedCertificate) {
        throw 'SIGN_CERT_PFX and -SignCertificatePfx must refer to the same certificate file.'
    }
    $SignCertificatePfx = $resolvedCertificate
    $signTool = Resolve-CodeSignTool
}
$versionFile = Join-Path $projectRoot 'launcher\version.py'
$versionMatch = [regex]::Match((Get-Content -LiteralPath $versionFile -Raw), '(?m)^APP_VERSION\s*=\s*["''](?<version>\d+\.\d+\.\d+(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?)["'']\s*$')
if (-not $versionMatch.Success) {
    throw 'launcher/version.py must define APP_VERSION as SemVer X.Y.Z or X.Y.Z-prerelease.'
}
$appVersion = $versionMatch.Groups['version'].Value
$numericVersion = ($appVersion -split '[-+]', 2)[0]
if (-not $SkipAppBuild) {
    Push-Location $projectRoot
    $savedSignPfx = $env:SIGN_CERT_PFX
    $savedSignPassword = $env:SIGN_CERT_PASSWORD
    try {
        # Only this packaging script signs the release inputs, once, before embedding.
        Remove-Item Env:SIGN_CERT_PFX -ErrorAction SilentlyContinue
        Remove-Item Env:SIGN_CERT_PASSWORD -ErrorAction SilentlyContinue
        & (Join-Path $projectRoot 'build.bat')
        if ($LASTEXITCODE -ne 0) { throw "Application build failed with exit code $LASTEXITCODE." }
    } finally {
        if ($null -eq $savedSignPfx) { Remove-Item Env:SIGN_CERT_PFX -ErrorAction SilentlyContinue } else { $env:SIGN_CERT_PFX = $savedSignPfx }
        if ($null -eq $savedSignPassword) { Remove-Item Env:SIGN_CERT_PASSWORD -ErrorAction SilentlyContinue } else { $env:SIGN_CERT_PASSWORD = $savedSignPassword }
        Pop-Location
    }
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
if ($signTool) {
    Invoke-CodeSign -SignTool $signTool -Path $appExecutable -CertificatePfx $SignCertificatePfx -CertificatePassword $SignCertificatePassword -TimestampUrl $SignTimestampUrl
}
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
$compilerOutput = & $compiler "/DAppVersion=$appVersion" "/DNumericVersion=$numericVersion" "/DAppExecutable=$appExecutable" "/DWebView2Bootstrapper=$WebView2BootstrapperPath" "/DReleaseDirectory=$releaseDirectory" (Join-Path $PSScriptRoot 'installer.iss')
$compilerExitCode = $LASTEXITCODE
$compilerOutput | ForEach-Object { Write-Host $_ }
if ($compilerExitCode -ne 0) { throw "Inno Setup compilation failed with exit code $compilerExitCode." }
$compilerVersionMatch = [regex]::Match(($compilerOutput -join "`n"), '(?m)^Compiler engine version: (.+)$')
if ((Get-FileHash -LiteralPath $appExecutable -Algorithm SHA256).Hash.ToLowerInvariant() -ne $appHash -or
    (Get-FileHash -LiteralPath $WebView2BootstrapperPath -Algorithm SHA256).Hash.ToLowerInvariant() -ne $runtimeHash) {
    throw 'A packaging input changed during compilation. Rebuild from stable inputs.'
}

# The executable is signed before compilation so the installer embeds the signed bytes.
if ($signTool) {
    Invoke-CodeSign -SignTool $signTool -Path $installerPath -CertificatePfx $SignCertificatePfx -CertificatePassword $SignCertificatePassword -TimestampUrl $SignTimestampUrl
}
$installerHash = (Get-FileHash -LiteralPath $installerPath -Algorithm SHA256).Hash.ToLowerInvariant()
$signingStatus = if ($signTool) { 'Signed' } else { 'Unsigned' }
$checksumPath = Join-Path $releaseDirectory 'SHA256SUMS'
"$installerHash  $(Split-Path -Leaf $installerPath)" | Set-Content -LiteralPath $checksumPath -Encoding ASCII
Copy-Item -LiteralPath $checksumPath -Destination (Join-Path $releaseDirectory 'SHA256SUMS.txt') -Force
[ordered]@{
    app_version = $appVersion
    app_build_performed = -not [bool]$SkipAppBuild
    app_smoke_verified = $true
    app_smoke_version = (Get-Content -LiteralPath $smokeReportPath -Raw | ConvertFrom-Json).version
    app_executable_sha256 = $appHash
    installer_sha256 = $installerHash
    app_signature_status = $signingStatus
    app_signature = [string](Get-AuthenticodeSignature -LiteralPath $appExecutable).Status
    installer_signature = [string](Get-AuthenticodeSignature -LiteralPath $installerPath).Status
    webview2_bootstrapper_sha256 = $runtimeHash
    webview2_publisher = $webViewSignature.SignerCertificate.GetNameInfo('SimpleName', $false)
    compiler_version = $compilerVersionMatch.Groups[1].Value.Trim()
} | ConvertTo-Json | ForEach-Object {
    [System.IO.File]::WriteAllText(
        (Join-Path $releaseDirectory 'build-info.json'),
        $_,
        [System.Text.UTF8Encoding]::new($false)
    )
}
& (Join-Path $PSScriptRoot 'verify_installer.ps1') -InstallerPath $installerPath
Write-Host "Installer built: $installerPath"
