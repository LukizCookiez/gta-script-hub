from __future__ import annotations

import base64
import hashlib
import os
import subprocess
import time
import uuid
from pathlib import Path

import psutil


def _encoded_path(value: Path) -> str:
    encoded = base64.b64encode(str(value).encode("utf-8")).decode("ascii")
    return f"[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}'))"


def schedule_install(installer: Path, executable: Path) -> subprocess.Popen:
    if os.name != "nt":
        raise ValueError("Pemasangan update hanya tersedia di Windows.")
    installer = installer.resolve(strict=True)
    executable = executable.resolve(strict=True)
    with installer.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    process = psutil.Process()
    waiting = [process]
    parent = process.parent()
    # A PyInstaller onefile bootloader also holds the installed executable open.
    if parent and Path(parent.exe()).resolve() == executable:
        waiting.append(parent)
    identities = ",".join(
        f"@{{Id={item.pid};Started={int(item.create_time() * 1000)}}}"
        for item in waiting
    )
    receipt = installer.parent / "install-result.json"
    ready = installer.parent / f"handoff-{uuid.uuid4().hex}.ready"
    script = f"""$ErrorActionPreference = 'Stop'
$installer = {_encoded_path(installer)}
$executable = {_encoded_path(executable)}
$receipt = {_encoded_path(receipt)}
$ready = {_encoded_path(ready)}
$gate = $null
try {{
    $gate = New-Object System.Threading.Mutex($false, 'Local\\GtaScriptHub.Update')
    Set-Content -LiteralPath $ready -Value 'ready' -Encoding ASCII
    $deadline = [DateTime]::UtcNow.AddSeconds(90)
    foreach ($identity in @({identities})) {{
        while ($true) {{
            $running = Get-Process -Id $identity.Id -ErrorAction SilentlyContinue
            if (!$running) {{ break }}
            $started = ([DateTimeOffset]$running.StartTime.ToUniversalTime()).ToUnixTimeMilliseconds()
            if ([Math]::Abs($started - $identity.Started) -gt 100) {{ break }}
            if ([DateTime]::UtcNow -gt $deadline) {{ throw 'Aplikasi belum ditutup.' }}
            Start-Sleep -Milliseconds 200
        }}
    }}
    if ((Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash -ne '{digest}') {{
        throw 'Checksum installer berubah. Unduh ulang update.'
    }}
    $installDir = [System.IO.Path]::GetDirectoryName($executable)
    $arguments = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /DIR="' + $installDir + '"'
    $setup = Start-Process -FilePath $installer -ArgumentList $arguments -Wait -PassThru
    if ($setup.ExitCode -notin @(0,3010)) {{ throw 'Installer gagal. Jalankan kembali aplikasi dan coba unduh ulang.' }}
    $gate.Dispose()
    $gate = $null
    Start-Process -FilePath $executable
    @{{ok=$true; message='Update terpasang.'}} | ConvertTo-Json | Set-Content -LiteralPath $receipt -Encoding UTF8
}} catch {{
    @{{ok=$false; message='Update gagal. Buka kembali aplikasi; unduh ulang atau jalankan installer dari rilis GitHub.'}} | ConvertTo-Json | Set-Content -LiteralPath $receipt -Encoding UTF8
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show('Update gagal. Buka kembali GTA Script Hub lalu coba lagi. Installer dan hasil pemasangan ada di folder data updates.', 'GTA Script Hub update') | Out-Null
    exit 1
}} finally {{
    if ($gate) {{ $gate.Dispose() }}
    Remove-Item -LiteralPath $ready -Force -ErrorAction SilentlyContinue
}}
"""
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    helper = subprocess.Popen(
        [str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode("ascii")],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        close_fds=True,
    )
    deadline = time.monotonic() + 8
    while not ready.is_file():
        if helper.poll() is not None or time.monotonic() >= deadline:
            if helper.poll() is None:
                helper.terminate()
            raise OSError("Helper pemasangan update tidak siap.")
        time.sleep(0.05)
    return helper
