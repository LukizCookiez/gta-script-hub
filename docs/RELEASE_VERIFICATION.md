# Verifikasi rilis

## Verifikasi 1.4.1

Tanggal: 27 Desember 2026. Windows x64, Python 3.13.1. Installer rilis 1.4.1 dibuat oleh workflow Release pada tag `v1.4.1`; hasil run CI belum diamati saat catatan ini ditulis.

| Pemeriksaan | Hasil |
| --- | --- |
| Regresi | Pytest `tests/autofish` 339 lulus. Suite penuh 817 lulus, 5 dilewati pada 1.4.0; perubahan 1.4.1 hanya menyentuh `autofish/bot.py`. `ruff check autofish` lulus. |
| Uji langsung Auto Fishing | GTA:SA:MP 1920x1080 dengan mod tekstur low. Siklus inventaris (Cacing skor 0.91, Gunakan skor 0.94), umpan terpakai, ikan menggigit, mini-game ditekan sampai selesai. Chat "Kamu tidak menekan tombol selama ... detik" tidak muncul selama 50 tekanan. Sebelum perbaikan, satu prompt bisa ditekan dengan tombol berbeda (Y, ALT, Y, ALT) dalam 2 detik. |
| Batas uji ini | Belum menguji mini-game sampai ikan benar-benar masuk inventaris di sesi panjang, fokus jendela saat launcher lain aktif (`omp-launcher.exe` sempat merebut fokus), instalasi 1.4.1 di laptop pengguna, dan penandatanganan sertifikat. |

## Verifikasi 1.4.0

Tanggal: 27 Desember 2026. Windows x64, Python 3.13.1, PyInstaller 6.20.0. Installer rilis 1.4.0 dibuat oleh workflow Release pada tag `v1.4.0`; hasil run CI belum diamati saat catatan ini ditulis.

| Pemeriksaan | Hasil |
| --- | --- |
| Regresi | Pytest 817 lulus, 5 dilewati. `ruff check automine tests/automine` lulus. `git diff --check` bersih selain peringatan LF/CRLF. |
| Deteksi radar | Fixture low-texture dengan banner menutup peta dan bingkai oval, plus sintetis 1920x1080, 1280x720, 1024x768, 800x600, dan 2560x1440 membaca posisi dan arah. Prompt ALT terbaca pada ukuran kecil lewat filter teks khusus. |
| Build lokal | `cmd /c build.bat` selesai; `tools/verify_build.py` PASS, resource PE 1.4.0.0, bundle hanya data generik allowlist, smoke worker lulus, selftest Auto Fishing tanpa input game lulus. |
| Uji langsung mod low-texture | GTA:SA:MP 1920x1080 dengan mod tekstur low. Dua siklus berurutan tanpa intervensi: tambang, pemindaian, berbalik 180 derajat, jalan ke peleburan, panel terbuka, lalu `Siklus 1 selesai` dan `Siklus 2 selesai`. Tidak ada pesan WARN/ERROR dan tidak ada tombol tertahan saat worker dihentikan. |
| Batas uji ini | Belum menguji resolusi lain di GTA langsung, instalasi 1.4.0 di laptop pengguna, pembaruan lewat GitHub, dan penandatanganan sertifikat. |

## Verifikasi 1.3.5

Audit [Checks pada `2308fcb`](https://github.com/LukizCookiez/gta-script-hub/actions/runs/51267278779) gagal. Pengujian lokal dengan perintah audit yang sama melaporkan CVE-2026-137940 pada Pillow 13.0.0. **Jangan distribusikan installer lokal dari `2308fcb`.** Gunakan installer hasil workflow Release untuk tag `v1.3.5` dan cocokkan dengan `SHA256SUMS` dari rilis yang sama.

Setelah Pillow dilepas, `pip check`, `pip-audit -r requirements.txt --strict --progress-spinner off`, Ruff, dan 5 tes replay serta diagnostik lulus secara lokal. Tes replay memakai Python 3.13.18 tanpa Pillow. Pengujian lengkap dan pembuatan installer baru dijalankan melalui GitHub Actions.

### Hasil lokal sebelum pelepasan Pillow (`2308fcb`)

Tanggal: 23 Desember 2026. Windows x64, Python 3.13.1, PyInstaller 6.20.0, Inno Setup 6.7.4.

| Pemeriksaan | Hasil |
| --- | --- |
| Regresi | Ruff dan `node --check web/app.js` lulus. Pytest: 587 lulus, 5 dilewati karena izin symlink Windows, cakupan 80,15%. |
| EXE dan installer | Versi PE aplikasi 1.3.5.0, installer 1.3.5. Smoke test dan selftest tanpa input game lulus. EXE hasil ekstraksi installer identik dengan EXE root. Keduanya belum ditandatangani. |
| Updater lokal | Verifikasi checksum dan `update-manifest.json` lulus. Dengan aset lokal, updater 1.3.4 menawarkan 1.3.5 dan memvalidasi installer. Versi 1.3.5 tidak menawarkan pembaruan yang sama. |
| Uji manual sebelum kenaikan versi | Pengguna mengonfirmasi instalasi di atas versi lama, peluncuran dari shortcut, profil dan konfigurasi tetap utuh, serta F10 lalu Alt+Tab berulang tanpa layar kosong pada installer 1.3.4 dengan perbaikan ini. |

Instalasi 1.3.5, uji langsung di GTA dengan build 1.3.5, dan pembaruan melalui GitHub belum dijalankan.

## Verifikasi lokal 1.3.4

Tanggal: 21 Desember 2026. Lingkungan: Windows x64, Python 3.13.1 x64. Hasil di bawah hanya mencakup pemeriksaan yang benar-benar dijalankan.

| Pemeriksaan | Hasil |
| --- | --- |
| Ruff | `ruff check autofish launcher app.py tests tools` lulus |
| Compile | `python -m compileall -q autofish launcher app.py tools tests` lulus |
| Suite pytest | 585 lulus, 5 dilewati (244.53 dtk) |
| Fresh install | `tests/test_fresh_start.py` lulus; data dir kosong mulai tanpa profil, config runtime di `%APPDATA%`, bundle hanya allowlist generik |
| Multi-resolusi | Fixture sintetis 1278x1022 dan matriks 1024x768, 1280x1024, 1280x720, 1920x1080, 2560x1080 lulus untuk prompt N/Y/ALT serta widescreen on/off/auto |
| Input dan fokus | Test VK + scancode lulus; hub auto-minimize; helper fokus hanya menyentuh jendela game allowlist |
| Verifikasi live 1280x1024 | Mode penuh: 2 ikan, 48 tekanan, 0 gagal final; 3 siklus cast gagal karena bar menghilang (kemungkinan sampah); prompt N/Y/ALT dan auto-focus bekerja; inventaris ditutup dengan ESC; foreground `gta_sa.exe` |
| Verifikasi live 1920x1080 | Run pertama memuat event HIU RAKSASA dan perlu ALT manual; run kedua 2 ikan, 54 tekanan, 0 gagal final, 2 siklus sampah dihitung gagal cast, prompt N/Y/ALT dan auto-focus bekerja, 3 crop `key_stuck` |
| Build lokal | `cmd /c build.bat` exit 0; `tools/verify_build.py` PASS, resource PE 1.3.4.0, bundle hanya data generik allowlist, smoke worker dan selftest Auto Fishing lulus |
| Audit identitas | Pencarian nama personal/komunitas lama di kode, UI, data, dan bundle tanpa hasil; data runtime tidak dibundel ke executable |

### Belum diverifikasi

- Live test 1024x768 dan 1280x800 belum dijalankan.
- Installer Inno Setup 1.3.4 belum dijalankan di mesin lokal karena `ISCC.exe` tidak tersedia; build dan verifikasi installer berjalan di CI.
- Build belum ditandatangani sertifikat code-signing; jalur signing dengan sertifikat nyata belum diuji.
- Perubahan 1.3.4 belum di-commit, di-push, atau diterbitkan sebagai Release.

## Verifikasi lokal 1.3.3

Tanggal: 21 Desember 2026. Lingkungan: Windows x64, Python 3.13.1 x64. Hasil di bawah hanya mencakup pemeriksaan yang benar-benar dijalankan.

| Pemeriksaan | Hasil |
| --- | --- |
| Ruff | `ruff check autofish tests\autofish` lulus |
| Compile | `python -m compileall -q autofish` lulus |
| Suite pytest | 494 lulus, 5 dilewati |
| Prompt offline | 168 frame live 1280x1024: 76/76 prompt terbaca benar, 76 bar `bite`, 0 low-confidence, confidence minimum 0.903 |
| Verifikasi live 1280x1024 | Mode penuh via source: 2 ikan, 0 gagal, 47 tekanan tombol, tanpa error tick; retry/backoff dan crop prompt macet berjalan |
| Regresi | `IndexError` varian template mendekati skala 1.0 diperbaiki dan ditambah regression test |

### Belum diverifikasi

- Live test 1024x768 dan 1280x800 belum dijalankan.
- Build lokal 1.3.3 dan installer Inno Setup belum dijalankan di mesin lokal karena `ISCC.exe` tidak tersedia; build dan verifikasi installer berjalan di CI.
- Build belum ditandatangani sertifikat code-signing; jalur signing dengan sertifikat nyata belum diuji.
- Status run CI dan aset Release v1.3.3 baru dapat dicatat setelah tag di-push.

## Verifikasi lokal 1.3.2

Tanggal: 21 Desember 2026. Lingkungan: Windows x64, Python 3.13.1 x64. Hasil di bawah hanya mencakup pemeriksaan yang benar-benar dijalankan.

| Pemeriksaan | Hasil |
| --- | --- |
| Ruff | `ruff check autofish launcher app.py tests` lulus |
| Compile | `python -m compileall` lulus |
| Suite pytest | 422 lulus, 5 dilewati |
| Smoke test aplikasi | `app.py --smoke-test` dengan `GTA_SCRIPT_HUB_DATA_DIR` sementara exit 0; 8 template termuat, tanpa input game |
| Build lokal | `cmd /c build.bat` exit 0; `tools/verify_build.py` PASS, resource PE 1.3.2.0, smoke worker dan selftest Auto Fishing lulus |
| Verifikasi live 1280x1024 | Mode penuh via source: 2 ikan, 44 tekanan, 0 kegagalan, 3 siklus (siklus ketiga memastikan recast) |
| Config profil | `%APPDATA%\gta-script-hub` dan profil aktif diselaraskan dengan default macro, termasuk `use_retry_ms` 1500, `key_gap_ms` 110, dan `inv_ready_timeout_ms` 8000 |

### Belum diverifikasi

- Installer Inno Setup tidak dibangun di mesin lokal karena `ISCC.exe` tidak tersedia; build dan verifikasi installer berjalan di CI.
- Build belum ditandatangani sertifikat code-signing; jalur signing dengan sertifikat nyata belum diuji.
- Live test ulang lewat exe hasil rebuild dengan jendela game di depan belum dijalankan setelah build 1.3.2.0; verifikasi live 2 ikan dijalankan melalui source Python yang sama.
- Status run CI dan aset Release v1.3.2 baru dapat dicatat setelah tag di-push.

## Verifikasi lokal 1.3.0

Tanggal: 21 Desember 2026. Lingkungan: Windows x64, Python 3.13.1 x64, venv lokal diperbaiki agar `build.bat` berjalan langsung. Hasil di bawah hanya mencakup pemeriksaan yang benar-benar dijalankan.

| Pemeriksaan | Hasil |
| --- | --- |
| Ruff | `ruff check .` lulus |
| Compile | `python -m compileall` lulus |
| Suite pytest + coverage | 409 lulus, 5 dilewati (tes symlink Windows, WinError 1314), coverage 81,68% |
| Build lokal | `cmd /c build.bat` exit 0; `tools/verify_build.py` PASS, resource PE 1.3.0.0, smoke worker dan selftest Auto Fishing lulus |
| Metadata versi | `tools/version_info.txt` diregenerasi ke 1.3.0.0; `tests/test_version_metadata.py` lulus |
| Changelog | Bagian v1.3.0 terbaca oleh `release_manifest.py` (20 poin, `required: false`) |

### CI dan publikasi

- Workflow `Checks` run 50664904475 (job `tests`) selesai dengan status `success` untuk commit `c7c6408`.
- Workflow `Release` run 50664921838 (job `build` dan `release`) selesai dengan status `success` untuk tag `v1.3.0`.
- Release publik `v1.3.0` terbit dengan aset `GTA-Script-Hub-Setup-1.3.0.exe`, `SHA256SUMS`, `SHA256SUMS.txt`, `build-info.json`, dan `update-manifest.json`. Manifest berisi `version: 1.3.0`, `required: false`, dan SHA-256 installer `6ffeccd0551818c6b75dcc100e95f4f11b9b7a3eb3c7da48a91d16e06d17254a`.
- Release `v1.0.0`, `v1.1.0`, dan `v1.2.0` ditandai sebagai pre-release beta dengan judul `v1.x.0 (beta)`; `/releases/latest` menunjuk `v1.3.0`.

### Belum diverifikasi

- Uji manual GTA SA dan VMware sesuai [RESOLUTION_COMPATIBILITY.md](RESOLUTION_COMPATIBILITY.md) belum dijalankan karena tidak ada sesi game atau VM di mesin ini.
- Installer Inno Setup tidak dibangun di mesin lokal karena `ISCC.exe` tidak tersedia; build dan verifikasi installer berjalan di CI. `tools/verify_installer.ps1` dan `tools/verify_update_handoff.py` belum dijalankan lokal.
- Build belum ditandatangani; jalur code-signing dengan sertifikat nyata belum diuji.

## Verifikasi rilis beta 1.1.0

Tanggal: 19 Desember 2026. Lingkungan lokal Windows x64, Python 3.13.18, WebView2 tersedia. Hasil di sini berlaku untuk pemeriksaan yang disebutkan; pengujian penerimaan di laptop pengguna tetap memerlukan hasil terpisah. Rilis 1.1.0 berstatus beta.

| Pemeriksaan | Hasil |
| --- | --- |
| Suite Python dan UI Playwright | 234 lulus, 3 dilewati karena izin symlink Windows |
| Coverage suite | 83,47%, melewati batas 80% |
| JavaScript | `node --check web/app.js` lulus |
| Ruff 0.14.10 | File Python rilis, metadata, updater, dan tes terkait lulus |
| Dependency | `pip check` lulus; `pip-audit -r requirements.txt --strict` melaporkan tidak ada kerentanan dikenal |
| Workflow | actionlint 1.7.12 dan parse YAML lulus; action dipin ke commit SHA |

## Build dan metadata 1.1.0

- `APP_VERSION` di `launcher/version.py` bernilai `1.1.0`; `tools/make_version_info.py` meregenerasi `tools/version_info.txt` dan `tests/test_version_metadata.py` memeriksa sinkronisasinya.
- `cmd /c build.bat` membangun ulang `gta-script-hub.exe`. `tools/verify_build.py` lulus: resource versi PE `1.1.0.0`, CompanyName `LukizCookiez`, ProductName/FileDescription `GTA Script Hub`, versi File/Product sesuai `APP_VERSION`, OriginalFilename `gta-script-hub.exe`, dan LegalCopyright. Smoke test frozen, worker, resource, serta selftest Auto Fishing lulus.
- Installer Inno Setup 6.7.4 `artifacts/release/GTA-Script-Hub-Setup-1.1.0.exe` dibangun dengan executable bertanda metadata di atas. Bootstrapper WebView2 bertanda tangan Microsoft Corporation dan hash input tercatat.
- SHA-256 artefak final lokal: `gta-script-hub.exe` `e85c79023f6e324698fc0e2017ad5ac49c4f6f0600846a1bf912ae26418fc3fe`; `artifacts/release/GTA-Script-Hub-Setup-1.1.0.exe` `58a83985972995169c0ec53c52a9ff830ad006da5e8d1cb47fffc57010e4bf90`.
- `artifacts/release/build-info.json` ditulis UTF-8 tanpa BOM dan mencatat `app_version: 1.1.0`, `app_signature_status: Unsigned`, `app_signature: NotSigned`, `installer_signature: NotSigned`; `tools/release_manifest.py verify --tag v1.1.0` dan `tools/verify_installer.ps1` lulus.
- `tools/verify_installer.ps1 -InstallTest` lulus: setup diblokir saat mutex desktop aktif, pasang dan upgrade silent lulus smoke test, lalu uninstall mempertahankan sentinel data di `%APPDATA%\gta-script-hub`.
- `tools/verify_update_handoff.py --installer artifacts/release/GTA-Script-Hub-Setup-1.1.0.exe` lulus: helper updater frozen, penantian bootloader, pemasangan ulang, dan pembukaan kembali WebView2; profil/config tetap identik dan uninstall membersihkan instalasi uji. Laporan: `artifacts/update-handoff/report.json`. Uji ini memakai versi sama dan melewati aksi unduh/konfirmasi UI, jadi bukan bukti update lintas versi dari GitHub.

## Perubahan fungsional yang diverifikasi

- Logo dan ikon Command Hub dipakai pada UI, executable, dan installer; aset `assets/command-hub.ico` dan `web/command-hub.svg` tidak memerlukan CDN saat runtime.
- Auto-restart per skrip: sakelar di kartu Dashboard disimpan per profil (`script_auto_restart`), tervalidasi di backend dan frontend, serta diwarisi dari default `auto_restart` bila belum diatur. Tes regresi dan UI mencakup penyimpanan per profil, penolakan nilai tidak valid, fokus keyboard, dan pewarisan default. Perubahan berlaku pada Run/Restart berikutnya; Stop manual dan selesai normal tidak memicu retry.
- Teks aplikasi dan dokumentasi menjelaskan bahwa repository/Releases kini publik: unduhan manual tidak memerlukan login, sedangkan updater dalam aplikasi tetap memakai fine-grained PAT (`Contents: Read-only`) yang disimpan via DPAPI.
- Workflow rilis tidak lagi mensyaratkan repository tetap privat; job publikasi mengunggah installer, `SHA256SUMS`, dan `build-info.json` lalu menerbitkan latest. Hook signing opsional lewat secret `SIGN_CERT_PFX_B64`/`SIGN_CERT_PFX_PASSWORD` tetap tersedia dan memberi peringatan bila artefak unsigned.

## Batas verifikasi

- Hook code-signing berhasil cepat-gagal diuji lokal tanpa `signtool.exe`/sertifikat: password kosong atau signtool hilang menghasilkan exit 1 dengan pesan jelas. Jalur sukses dengan sertifikat nyata, decode secret PFX di GitHub Actions, dan status Authenticode `Valid` belum diuji end-to-end.
- Bukti lokal di dokumen ini tidak membuktikan run CI atau publikasi berhasil. Setelah commit, push, dan tag `v1.1.0`, periksa run workflow rilis serta aset Releases publik secara anonim; catat hasil aktualnya di catatan rilis/riwayat CI.
- Belum diuji pada laptop pengguna, Windows tanpa WebView2, upgrade dari 1.0.0 ke 1.1.0 di perangkat nyata, atau server GTA nyata. Installer 1.1.0 belum ditandatangani sertifikat code-signing; SmartScreen dapat menampilkan peringatan penerbit tidak dikenal sampai sertifikat dan reputasi tersedia. Lihat [CODE_SIGNING.md](CODE_SIGNING.md).
