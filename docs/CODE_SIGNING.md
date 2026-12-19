# Code-signing, SmartScreen, dan penanganan false-positive

Dokumen ini menjelaskan bagaimana `gta-script-hub` mengurangi peringatan Windows SmartScreen secara sah (tanpa teknik penghindaran antivirus), dan apa yang perlu dilakukan ketika terjadi false-positive. Tidak ada obfuscation, UPX, delay agresif, maupun hook anti-AV di pipeline ini.

## Mengapa SmartScreen muncul

Windows SmartScreen menilai **reputasi file** dan **identitas penerbit**, bukan hanya isi file. Aplikasi Python yang di-build PyInstaller lalu dibungkus Inno Setup, bila belum ditandatangani, memiliki sinyal berikut:

- Tidak ada Authenticode signature (status `NotSigned`).
- Publisher belum dikenal (`LukizCookiez` personal, distribusi baru, repo kini publik).
- EXE onefile PyInstaller (ekstrak ke `%TEMP%` saat start) - pola umum yang SmartScreen/AV flag.
- Profil bot game (`SendInput` fokus-gated, deteksi proses) - engine heuristik lebih sensitif.

Hasilnya: "Windows protected your PC / unrecognized app". Ini **ekspektasi normal** untuk software unsigned, bukan indikasi malware. Perilaku aplikasi sudah transparan (lihat [VERIFICATION.md](VERIFICATION.md)): input hanya saat jendela game di-foreground, token GitHub disimpan via DPAPI current-user, updater hanya mengakses host GitHub via HTTPS dengan checksum, data pengguna di `%APPDATA%\gta-script-hub`.

## Perbaikan metadata (tanpa sertifikat)

Sudah diterapkan di pipeline:

- `tools/version_info.txt` di-generate dari `APP_VERSION` (`launcher/version.py`) oleh `tools/make_version_info.py` sebelum PyInstaller berjalan, lalu dibaca lewat `tools/gta-script-hub.spec`. EXE membawa PE version resource lengkap: `CompanyName=LukizCookiez`, `FileDescription=GTA Script Hub`, `ProductVersion`/`FileVersion` sinkron dengan `APP_VERSION`, `ProductName`, `LegalCopyright`, `OriginalFilename`.
- `tools/verify_build.py` memverifikasi seluruh string metadata tersebut pada EXE hasil build (`PASS: EXE carries PE version resource ...`).
- `tests/test_version_metadata.py` memastikan `tools/version_info.txt` tetap sinkron dengan `APP_VERSION`.
- `tools/installer.iss` melengkapi `AppPublisher`, `AppPublisherURL`, `AppSupportURL`, `VersionInfoCompany`, `VersionInfoCopyright`, `VersionInfoDescription`, `VersionInfoVersion`.
- `tools/build_installer.ps1` menuliskan `app_signature_status` (`Signed`/`Unsigned`), `app_signature`, dan `installer_signature` (status Authenticode aktual) ke `build-info.json`.
- `tools/release_manifest.py verify` memvalidasi `build-info.json` (versi, SHA-256 installer, field smoke test, status signature) bersama `SHA256SUMS`.
- `.github/workflows/release.yml` mengunggah dan menerbitkan `build-info.json` sebagai aset release, serta memberi peringatan bila aset unsigned.

Ini menurunkan sinyal "unbranded" tetapi **tidak menghilangkan SmartScreen** selama file belum ditandatangani.

## Code-signing (infrastruktur sudah tersedia, butuh sertifikat)

Pipeline siap menandatangani bila sertifikat tersedia:

- `build.bat` (untuk build EXE mandiri): bila environment `SIGN_CERT_PFX` di-set, `signtool sign /fd sha256 /td sha256 /tr <timestamp>` dijalankan pada `gta-script-hub.exe`. `SIGN_CERT_PASSWORD` wajib ikut di-set. `SIGN_TIMESTAMP_URL` opsional (default `http://timestamp.sectigo.com`). Bila `signtool.exe` tidak ada di `PATH`, set `SIGNTOOL_PATH` atau install Windows SDK.
- `tools/build_installer.ps1`: menerima `-SignCertificatePfx`, `-SignCertificatePassword`, `-SignTimestampUrl` (atau fallback dari environment `SIGN_CERT_PFX`/`SIGN_CERT_PASSWORD`). Bila aktif, script:
  1. menandatangani `gta-script-hub.exe` **sebelum** installer dikompilasi, lalu memverifikasi statusnya `Valid`;
  2. menghitung hash executable yang sudah ditandatangani dan menjalankannya sebagai smoke test;
  3. mengompilasi installer Inno Setup dengan executable bertanda tangan di dalamnya;
  4. menandatangani installer, memverifikasi statusnya `Valid`, lalu menulis ulang `SHA256SUMS` dan `build-info.json` dari file final.
  Saat script memanggil `build.bat`, variabel signing environment dinonaktifkan sementara agar executable tidak ditandatangani dua kali.

### Cara mengaktifkan

1. Dapatkan sertifikat code-signing dari CA terpercaya. Untuk SmartScreen paling cepat dan kuat, gunakan **EV (Extended Validation)**. Alternatif yang lebih murah: **OV (Organization Validation)**.
2. Ekspor sertifikat + private key ke file `.pfx`.
3. Build dan kemas sekali jalan (script akan membangun app, menandatangani app, mengemas, lalu menandatangani installer):
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File tools\build_installer.ps1 `
     -SignCertificatePfx 'C:\path\to\gta-script-hub.pfx' `
     -SignCertificatePassword '<password-pfx>' `
     -SignTimestampUrl 'http://timestamp.sectigo.com'
   ```
   Jika `gta-script-hub.exe` sudah baru dibangun dan diverifikasi, tambahkan `-SkipAppBuild`; app tetap ditandatangani sebelum dikemas.
4. Timestamp **wajib** (`/td sha256 /tr`). Tanpa timestamp, signature menjadi invalid setelah sertifikat kedaluwarsa.

### Di GitHub Actions (release workflow)

`release.yml` sudah memanggil code-signing otomatis bila secret berikut di-set pada repo (`Settings > Secrets and variables > Actions`):

- `SIGN_CERT_PFX_B64`: isi file `.pfx` yang di-encode Base64 (satu baris).
- `SIGN_CERT_PFX_PASSWORD`: password `.pfx`.

Step **Build installer** mendekode secret ke file sementara di `RUNNER_TEMP`, meneruskannya ke `build_installer.ps1 -SkipAppBuild`, lalu menghapus file `.pfx` di blok `finally`. Bila secret tidak ada, workflow mencetak bahwa build berjalan unsigned dan tetap menghasilkan `build-info.json` dengan status `Unsigned`. Step **Record signing status** akan memperingatkan unsigned dan tidak lagi memperingatkan bila status `Signed`.

Jalur bertanda tangan ini belum dijalankan di laptop pengembangan (tidak ada sertifikat/signtool terpasang); verifikasi nyata baru terjadi setelah sertifikat dan secret tersedia.

### Verifikasi signature

```powershell
Get-AuthenticodeSignature .\gta-script-hub.exe | Format-List Status, SignerCertificate, TimeStamperCertificate
Get-AuthenticodeSignature .\artifacts\release\GTA-Script-Hub-Setup-*.exe | Format-List Status, SignerCertificate, TimeStamperCertificate
```

`tools/verify_installer.ps1` juga mencocokkan status Authenticode aktual dengan `app_signature`/`installer_signature` di `build-info.json`, dan menolak klaim `Signed` bila salah satu artefak bukan `Valid`.

## Membangun reputasi (tanpa sertifikat)

Bila belum punya sertifikat, cara sah menurunkan SmartScreen adalah reputasi:

1. Distribusi konsisten: terbitkan versi dengan hash yang stabil dan jangan rebuild diam-diam. `SHA256SUMS` + `build-info.json` membuktikan provenance dan status signature.
2. Adukan false-positive ke vendor AV / Microsoft Security bila Defender SmartScreen atau AV lain memblokir:
   - Microsoft: [Submit a file for malware analysis / report false positive](https://www.microsoft.com/en-us/wdsi/filesubmission).
   - Sertakan: nama file, SHA-256 dari `SHA256SUMS`, `build-info.json`, deskripsi fungsi aplikasi, dan catatan bahwa input hanya dikirim saat game di-foreground.
3. Setelah sertifikat EV terbit, reputasi SmartScreen biasanya terbentuk lebih cepat dibanding unsigned atau OV.

## Catatan

- Nama penerbit di sertifikat harus konsisten dengan `AppPublisher`/`VersionInfoCompany` di installer (`LukizCookiez`) dan `CompanyName` di EXE (`LukizCookiez`). Jika memakai nama entitas berbeda, update `tools/installer.iss`, `tools/make_version_info.py`, dan dokumentasi ini agar konsisten.
- Jangan pernah menyembunyikan, mengobfuscasi, atau memodifikasi file agar lolos AV.
