[CmdletBinding()]
param(
    [string]$InstallerPath,
    [switch]$InstallTest,
    [switch]$SmokeOnly,
    [string]$ExecutablePath,
    [string]$SmokeReportPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$versionMatch = [regex]::Match((Get-Content -LiteralPath (Join-Path $projectRoot 'launcher\version.py') -Raw), '(?m)^APP_VERSION\s*=\s*["''](?<version>\d+\.\d+\.\d+(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?)["'']\s*$')
if (-not $versionMatch.Success) { throw 'APP_VERSION must be a SemVer X.Y.Z or X.Y.Z-prerelease string.' }
$appVersion = $versionMatch.Groups['version'].Value
$numericVersion = ($appVersion -split '[-+]', 2)[0]

function Test-AppSmoke([string]$Executable, [string]$ReportPath) {
    $smokeDirectory = Join-Path $env:LOCALAPPDATA ('Temp\opencode\gta-script-hub-smoke-' + [guid]::NewGuid().ToString('N'))
    $smokeData = Join-Path $smokeDirectory 'data'
    New-Item -ItemType Directory -Force -Path $smokeDirectory | Out-Null
    $report = Join-Path $smokeDirectory 'report.json'
    $previousData = [Environment]::GetEnvironmentVariable('GTA_SCRIPT_HUB_DATA_DIR', 'Process')
    try {
        $env:GTA_SCRIPT_HUB_DATA_DIR = $smokeData
        $process = Start-Process -FilePath $Executable -ArgumentList @('--smoke-test', '--report', ('"{0}"' -f $report)) -WorkingDirectory $smokeDirectory -PassThru
        if (-not $process.WaitForExit(90000)) {
            & taskkill.exe /PID $process.Id /T /F | Out-Null
            throw "Application smoke test timed out. Evidence: $smokeDirectory"
        }
        $process.WaitForExit()
        $process.Refresh()
        if ($process.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $report)) {
            throw "Application smoke failed (exit $($process.ExitCode)). Evidence: $smokeDirectory"
        }
        $result = Get-Content -LiteralPath $report -Raw | ConvertFrom-Json
        if (-not $result.ok -or -not $result.autofish_ok -or -not $result.frozen) {
            throw "Application smoke did not pass frozen worker/resource/selftest checks. Evidence: $smokeDirectory"
        }
        if (-not ($result.PSObject.Properties.Name -contains 'version') -or $result.version -cne $appVersion) {
            throw "Frozen smoke report must contain version '$appVersion'. Add version=APP_VERSION to launcher/smoke.py and rebuild. Evidence: $smokeDirectory"
        }
        if ([System.IO.Path]::GetFullPath($result.data_dir) -ine [System.IO.Path]::GetFullPath($smokeData)) {
            throw "Application smoke did not use its isolated data directory. Evidence: $smokeDirectory"
        }
        if ($ReportPath) {
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $ReportPath) | Out-Null
            Copy-Item -LiteralPath $report -Destination $ReportPath -Force
        }
        Write-Host "PASS: frozen application $appVersion smoke, worker, resources, and autofish selftest in isolated data. Evidence: $smokeDirectory"
    } finally {
        [Environment]::SetEnvironmentVariable('GTA_SCRIPT_HUB_DATA_DIR', $previousData, 'Process')
    }
}

if ($SmokeOnly) {
    if (-not $ExecutablePath) { throw '-SmokeOnly requires -ExecutablePath.' }
    Test-AppSmoke (Resolve-Path -LiteralPath $ExecutablePath).Path $SmokeReportPath
    return
}
if (-not $InstallerPath) {
    $InstallerPath = Join-Path $projectRoot "artifacts\release\GTA-Script-Hub-Setup-$appVersion.exe"
}
$InstallerPath = (Resolve-Path -LiteralPath $InstallerPath).Path
$releaseDirectory = Split-Path -Parent $InstallerPath
$buildInfo = Get-Content -LiteralPath (Join-Path $releaseDirectory 'build-info.json') -Raw | ConvertFrom-Json
$installerHash = (Get-FileHash -LiteralPath $InstallerPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($buildInfo.app_version -ne $appVersion -or $buildInfo.installer_sha256 -ne $installerHash) {
    throw 'Installer version or SHA-256 does not match build-info.json.'
}
$expectedChecksum = "$installerHash  $(Split-Path -Leaf $InstallerPath)"
if ((Get-Content -LiteralPath (Join-Path $releaseDirectory 'SHA256SUMS') -Raw).Trim() -cne $expectedChecksum) {
    throw 'SHA256SUMS does not match the installer.'
}
if (-not $buildInfo.app_smoke_verified -or $buildInfo.app_smoke_version -cne $appVersion) {
    throw 'Packaging evidence must record a successful frozen smoke test for APP_VERSION.'
}
if ((Get-Item -LiteralPath $InstallerPath).VersionInfo.ProductVersion.Trim() -ne $numericVersion) {
    throw 'Installer PE product version does not match APP_VERSION.'
}
$appExecutable = Join-Path $projectRoot 'gta-script-hub.exe'
if ((Get-FileHash -LiteralPath $appExecutable -Algorithm SHA256).Hash.ToLowerInvariant() -ne $buildInfo.app_executable_sha256) {
    throw 'Root application executable has changed since packaging.'
}
$appSignature = [string](Get-AuthenticodeSignature -LiteralPath $appExecutable).Status
$installerSignature = [string](Get-AuthenticodeSignature -LiteralPath $InstallerPath).Status
if ($buildInfo.app_signature -ne $appSignature -or $buildInfo.installer_signature -ne $installerSignature) {
    throw 'Recorded Authenticode signature status does not match the build artifacts.'
}
if ($buildInfo.app_signature_status -eq 'Signed') {
    if ($appSignature -ne 'Valid' -or $installerSignature -ne 'Valid') {
        throw 'build-info.json claims signed artifacts but Authenticode status is not Valid for both executable and installer.'
    }
} elseif ($buildInfo.app_signature_status -ne 'Unsigned') {
    throw "Unrecognized app_signature_status in build-info.json: $($buildInfo.app_signature_status)"
}
$stream = [System.IO.File]::OpenRead($appExecutable)
$reader = New-Object System.IO.BinaryReader($stream)
try {
    if ($reader.ReadUInt16() -ne 0x5A4D) { throw 'Application is not a Windows executable.' }
    $stream.Position = 0x3C
    $peOffset = $reader.ReadInt32()
    $stream.Position = $peOffset
    if ($reader.ReadUInt32() -ne 0x00004550 -or $reader.ReadUInt16() -ne 0x8664) {
        throw 'Application executable must target Windows x64.'
    }
} finally { $reader.Dispose() }
Write-Host "PASS: installer version $appVersion, release checksums, and packaged x64 application hash."

if (-not $InstallTest) { return }
$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{B61FE2A7-5E41-4662-A260-A29B1AF565BA}_is1'
if (Test-Path -LiteralPath $uninstallKey) {
    throw 'An existing GTA Script Hub installation is registered. Run the lifecycle test in a clean Windows user account.'
}
$testId = [guid]::NewGuid().ToString('N')
$testDirectory = Join-Path $env:LOCALAPPDATA "Temp\opencode\gta-script-hub-installer-$testId"
$installDirectory = Join-Path $testDirectory 'app'
$dataDirectory = Join-Path $env:APPDATA 'gta-script-hub'
$dataDirectoryExisted = Test-Path -LiteralPath $dataDirectory
$sentinelPath = Join-Path $dataDirectory "installer-verification-$testId.txt"
$sentinelText = "preserve-user-data-$testId"
New-Item -ItemType Directory -Force -Path $testDirectory, $dataDirectory | Out-Null
Set-Content -LiteralPath $sentinelPath -Value $sentinelText -Encoding ASCII
$installed = $false

function Invoke-Setup([string]$FilePath, [string[]]$SetupArguments) {
    $process = Start-Process -FilePath $FilePath -ArgumentList $SetupArguments -PassThru -Wait
    if ($process.ExitCode -ne 0) { throw "Setup failed with exit code $($process.ExitCode). Logs: $testDirectory" }
}

function Assert-PreservedData {
    if (-not (Test-Path -LiteralPath $sentinelPath) -or
        (Get-Content -LiteralPath $sentinelPath -Raw).Trim() -cne $sentinelText) {
        throw 'Installer changed or removed the application-data sentinel.'
    }
}

try {
    $desktopMutex = New-Object System.Threading.Mutex($false, 'Local\GtaScriptHub.Desktop')
    try {
        $blockedProcess = Start-Process -FilePath $InstallerPath -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES',
            '/NORESTART', '/SP-', ('/DIR="{0}"' -f $installDirectory),
            ('/LOG="{0}"' -f (Join-Path $testDirectory 'mutex.log'))) -PassThru -Wait
        if ($blockedProcess.ExitCode -eq 0 -or (Test-Path -LiteralPath (Join-Path $installDirectory 'gta-script-hub.exe'))) {
            throw 'Setup did not block installation while the desktop application mutex existed.'
        }
    } finally { $desktopMutex.Dispose() }
    $setupArguments = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-',
        ('/DIR="{0}"' -f $installDirectory), ('/LOG="{0}"' -f (Join-Path $testDirectory 'install.log')))
    Invoke-Setup $InstallerPath $setupArguments
    $installed = $true
    $installedExecutable = Join-Path $installDirectory 'gta-script-hub.exe'
    if ((Get-FileHash -LiteralPath $installedExecutable -Algorithm SHA256).Hash.ToLowerInvariant() -ne $buildInfo.app_executable_sha256) {
        throw 'Installed executable does not match the packaged application.'
    }
    Assert-PreservedData
    Test-AppSmoke $installedExecutable (Join-Path $testDirectory 'installed-smoke.json')
    $setupArguments[-1] = '/LOG="{0}"' -f (Join-Path $testDirectory 'upgrade.log')
    Invoke-Setup $InstallerPath $setupArguments
    if ((Get-FileHash -LiteralPath $installedExecutable -Algorithm SHA256).Hash.ToLowerInvariant() -ne $buildInfo.app_executable_sha256) {
        throw 'Upgraded executable does not match the packaged application.'
    }
    Assert-PreservedData
    Test-AppSmoke $installedExecutable (Join-Path $testDirectory 'upgraded-smoke.json')
    Invoke-Setup (Join-Path $installDirectory 'unins000.exe') @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART',
        ('/LOG="{0}"' -f (Join-Path $testDirectory 'uninstall.log')))
    $installed = $false
    Assert-PreservedData
    if ((Test-Path -LiteralPath $installedExecutable) -or (Test-Path -LiteralPath $uninstallKey)) {
        throw 'Uninstall left the application executable or uninstall registration behind.'
    }
    Write-Host "PASS: desktop mutex blocks setup; silent install, upgrade, and uninstall preserve %APPDATA%\gta-script-hub. Logs: $testDirectory"
} finally {
    if ($installed) {
        Write-Warning "Verification failed after installation; inspect $testDirectory and uninstall the test application."
    }
    if (Test-Path -LiteralPath $sentinelPath) { Remove-Item -LiteralPath $sentinelPath }
    if (-not $dataDirectoryExisted -and (Test-Path -LiteralPath $dataDirectory) -and
        @(Get-ChildItem -LiteralPath $dataDirectory -Force).Count -eq 0) {
        Remove-Item -LiteralPath $dataDirectory
    }
}
