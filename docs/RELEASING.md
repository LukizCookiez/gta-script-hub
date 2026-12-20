# Menyiapkan rilis Windows

Prosedur untuk maintainer `LukizCookiez/gta-script-hub`. Repository dan aset Releases kini publik, sehingga installer dapat diunduh tanpa login; updater dalam aplikasi tetap memakai fine-grained PAT. Dokumen ini bukan bukti bahwa CI, tag, atau rilis telah dijalankan; hasil manual laptop tetap **Belum diuji** sampai benar-benar diamati.

## Versi dan sumber

1. Tuntaskan perubahan lalu jalankan pemeriksaan dari commit yang akan dirilis. Pastikan working tree bersih; jangan membuat tag dari workspace yang masih berisi perubahan agen lain.
2. Gunakan `APP_VERSION` pada `launcher/version.py` sebagai sumber versi tunggal; cocokkan versi installer, changelog, dan tag `vX.Y.Z`. Untuk rilis ini gunakan `1.2.0` / `v1.2.0`. Jangan membuat tag versi uji yang lebih tinggi untuk memancing updater pengguna.
3. Catat commit SHA lengkap, versi Python/dependency, versi compiler Inno Setup, serta tautan run CI jika ada. Dependency Python dipin di berkas requirements; catat juga input runtime/compiler yang benar-benar dipakai.

## Build lokal yang dapat diperiksa

Gunakan Windows x64, Python 3.13 x64, dan WebView2 untuk pemeriksaan desktop. Build memerlukan internet untuk dependency, bootstrapper WebView2, dan compiler bila belum tersedia. Tutup aplikasi dan worker sebelum menimpa executable.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pip_audit -r requirements.txt --strict --progress-spinner off
.venv\Scripts\python.exe -m playwright install chromium
.venv\Scripts\python.exe -m pytest -q --cov --cov-fail-under=80
cmd /c build.bat
.venv\Scripts\python.exe tools\verify_desktop.py --exe
powershell -NoProfile -File tools\build_installer.ps1 -SkipAppBuild
powershell -NoProfile -File tools\verify_installer.ps1
.venv\Scripts\python.exe tools\release_manifest.py verify --tag v1.2.0
```

`build.bat` men-generate `tools/version_info.txt` dari `APP_VERSION` sebelum PyInstaller, lalu `tools/verify_build.py` memeriksa metadata PE executable. `-SkipAppBuild` membungkus executable yang baru diverifikasi tanpa membangunnya lagi. Jangan menggunakannya bila executable berasal dari commit lain. Tanpa opsi itu, `build_installer.ps1` memanggil `build.bat` terlebih dahulu. Bila compiler perlu ditentukan, gunakan `-IsccPath 'C:\lokasi\ISCC.exe'`; bootstrapper yang sudah diunduh dapat diberikan lewat `-WebView2BootstrapperPath`. Script memeriksa tanda tangan penerbit compiler yang diunduh dan bootstrapper Microsoft; hal ini tidak menandatangani aplikasi atau installer GTA Script Hub kecuali sertifikat diberikan lewat `-SignCertificatePfx`/`-SignCertificatePassword` (atau environment `SIGN_CERT_PFX`/`SIGN_CERT_PASSWORD`; lihat [CODE_SIGNING.md](CODE_SIGNING.md)).

Hasil di `artifacts/release/` (ditulis oleh `build_installer.ps1`):

- `GTA-Script-Hub-Setup-X.Y.Z.exe`: installer yang dibagikan; untuk versi ini `GTA-Script-Hub-Setup-1.2.0.exe`.
- `SHA256SUMS`: checksum yang diperiksa `verify_installer.ps1`, `release_manifest.py`, dan updater; file ini wajib menjadi aset Releases bersama installer.
- `build-info.json`: versi, hash executable/installer/bootstrapper, status Authenticode (`app_signature_status`, `app_signature`, `installer_signature`), penerbit bootstrapper, dan versi compiler yang terpakai. `release_manifest.py verify` memvalidasi file ini bersama `SHA256SUMS`.

Untuk uji siklus instalasi otomatis, gunakan akun Windows uji bersih dengan WebView2 sudah ada:

```powershell
powershell -NoProfile -File tools\verify_installer.ps1 -InstallTest
.venv\Scripts\python.exe tools\verify_update_handoff.py --installer artifacts\release\GTA-Script-Hub-Setup-1.2.0.exe
```

Perintah ini benar-benar memasang, memasang ulang, dan menghapus aplikasi uji. Pemeriksaan sentinel membuktikan file data uji tetap ada; ini tidak menggantikan pemeriksaan profil nyata atau upgrade lintas versi. Lengkapi matriks [CLIENT_TESTING.md](CLIENT_TESTING.md), termasuk Windows tanpa Python, runtime yang belum ada, offline, shortcut, dan pemeliharaan data pengguna.

`verify_update_handoff.py` memakai installer yang sudah dibangun, direktori sementara, serta worker frozen untuk menjalankan helper update sebenarnya. Tool memeriksa penantian bootloader, setup, pembukaan ulang WebView2, dan profil/config yang tetap identik, kemudian uninstall instalasi uji. Tool menolak berjalan bila aplikasi sudah terdaftar agar tidak menimpa instalasi pengguna. Uji ini memasang ulang versi sama; unduhan GitHub dan aksi konfirmasi UI diuji terpisah.

## CI dan kesamaan artefak

[`checks.yml`](../.github/workflows/checks.yml) berjalan pada push branch dan pull request: Windows, Python 3.13 x64, dependency development, audit `pip-audit` terhadap `requirements.txt`, Chromium, lalu `pytest -q`. [`release.yml`](../.github/workflows/release.yml) berjalan saat tag `v*.*.*` di-push ke repository ini: mencocokkan tag dengan `APP_VERSION`, mengambil catatan versi dari changelog, menjalankan audit dependency dan tes, build executable/installer, uji siklus install, dan verifikasi manifest + `build-info.json`. Action dipin ke commit SHA. Adanya workflow tidak membuktikan run berhasil; catat hasil run nyata.

Job build menyimpan installer, `SHA256SUMS`, dan `build-info.json` sebagai artefak `release-assets` selama tujuh hari. Job rilis mengunduh artefak yang sama, memverifikasi hash/versi/metadata build, mencatat status signature (dan memberi peringatan bila unsigned), membuat draft, lalu otomatis menerbitkannya sebagai latest di repository publik. Push tag berarti memulai publikasi otomatis; tidak ada gerbang persetujuan laptop di workflow saat ini. Bila secret `SIGN_CERT_PFX_B64` dan `SIGN_CERT_PFX_PASSWORD` di-set pada repo, job build menandatangani app dan installer secara otomatis; tanpa secret, artefak tetap dibangun unsigned. Lihat [CODE_SIGNING.md](CODE_SIGNING.md).

Kontrak rilis CI:

1. Checkout commit SHA yang akan diberi tag dan catat SHA itu pada run. Pin action pihak ketiga ke commit SHA serta versi tool yang digunakan. Catat hash bootstrapper WebView2 karena isi unduhan Microsoft dapat berubah.
2. Jalankan tes, build, serta verifikasi. Promosikan installer dan manifest dari satu run yang berhasil; simpan metadata build serta bukti uji untuk penelusuran sesuai hasil yang tersedia.
3. Upload **file yang sama** ke GitHub Release untuk tag pada commit SHA yang sama. Jangan rebuild di antara verifikasi dan publikasi. Pada jalur CI, job rilis melakukan promosi otomatis; pengujian manual laptop memakai aset rilis tersebut dan dicatat terpisah sebagai belum diuji sampai ada hasil nyata. Aset rilis berisi installer, `SHA256SUMS`, dan `build-info.json` (versi, hash, status signature, penerbit input).
4. Unduh kembali aset rilis dari halaman Releases publik. Bandingkan SHA-256 dengan checksum, metadata build, dan file yang diuji. Jika berbeda, hentikan distribusi dan periksa sumber perbedaannya.

Kesamaan hash berasal dari promosi file yang sama. Dokumen ini tidak menjanjikan build ulang dari sumber menghasilkan byte identik. Metadata build dan checksum harus ikut diperbarui bila file berubah; file yang berubah wajib diuji ulang.

## Rilis 1.2.0 secara manual

Setelah commit final dan pemeriksaan, gunakan workflow rilis dengan tag pada commit yang diuji. Ganti placeholder SHA sebelum menjalankan perintah berikut. Karena `release.yml` aktif untuk tag, push memulai build dan publikasi publik otomatis; jangan menjalankan `gh release create` kedua untuk tag itu.

```powershell
git tag -a v1.2.0 <COMMIT_SHA_YANG_DIUJI> -m "GTA Script Hub v1.2.0"
git push origin v1.2.0
```

Untuk jalur manual bila workflow rilis tidak aktif pada commit tersebut, siapkan installer, manifest checksum, serta tag yang cocok. Buat catatan dari changelog dengan tool yang sama:

```powershell
.venv\Scripts\python.exe tools\release_manifest.py notes --tag v1.2.0 --output artifacts/release/release-notes.md
gh release create v1.2.0 --repo LukizCookiez/gta-script-hub --verify-tag --draft --title "GTA Script Hub v1.2.0" --notes-file artifacts/release/release-notes.md artifacts/release/GTA-Script-Hub-Setup-1.2.0.exe artifacts/release/SHA256SUMS artifacts/release/build-info.json
```

Catatan versi mencakup perubahan, nama installer, kebutuhan WebView2/internet, status unsigned, lokasi data, batas yang diketahui, dan hasil uji aktual. Hapus kata calon rilis hanya setelah statusnya benar. Jangan menyertakan log pribadi atau data test akun.

Pada jalur manual, periksa draft, aset, hash, tag/commit, dan akses sebelum menerbitkannya di GitHub. Pada jalur CI, tunggu run selesai dan periksa aset terbit; jangan mengunggah build lokal berbeda di atasnya. Jangan memindahkan tag rilis yang sudah dibagikan atau menimpa aset diam-diam; terbitkan versi perbaikan baru.

## Rilis berikutnya dan popup pembaruan

Naikkan `APP_VERSION`, tulis detail perubahan yang sesuai versi tujuan, dan ulangi build/verifikasi. Publikasikan installer, `SHA256SUMS`, dan `build-info.json` dari run yang sama, lalu uji upgrade dari versi yang sedang dipakai pengguna. Pemeriksaan update dipicu saat startup, setiap enam jam selama aplikasi berjalan, dan lewat **Periksa update**. Kartu di sudut aplikasi menampilkan detail rilis, unduhan, progres, dan instalasi. UI mencegah instalasi sebelum perubahan config disimpan; setelah konfirmasi, aplikasi menghentikan worker dan menutup dirinya sebelum setup berjalan. Uji pembatalan, kegagalan jaringan, unduhan terputus, validasi hash, dan pelestarian profil. Jangan menganggap publish release otomatis membuktikan alur ini berhasil.

## Menghubungkan updater ke GitHub (PAT)

Installer untuk pemasangan manual dapat diunduh langsung dari Releases publik tanpa login GitHub. Untuk updater dalam aplikasi, buat fine-grained PAT dari Settings GitHub, Developer settings, Personal access tokens, Fine-grained tokens: resource owner `LukizCookiez`, **Only select repositories** untuk `gta-script-hub`, repository permission **Contents: Read-only**. GitHub dapat memberikan Metadata read-only otomatis; tidak diperlukan izin tulis.

Masukkan token sekali pada aplikasi desktop melalui Settings, **Pembaruan aplikasi**, kolom password **GitHub PAT**, lalu **Hubungkan GitHub**. Penyimpanan memakai Windows DPAPI untuk pengguna Windows yang sedang masuk. Login browser tidak otomatis dipakai aplikasi desktop. Hubungkan kembali saat token kedaluwarsa/dicabut atau memakai pengguna Windows/perangkat lain. Jangan meminta atau mengirim token melalui chat, issue, log, atau screenshot.

Jangan menanam token maintainer, PAT, atau secret bersama ke executable, frontend, URL rilis, maupun log. `GITHUB_TOKEN` CI hanya untuk job rilis dengan hak minimum dan tidak boleh menjadi kredensial pengguna aplikasi. Berkas kredensial lokal tidak termasuk aset rilis atau bukti uji yang dibagikan.

Dokumentasikan akses gagal sebagai kegagalan akses, bukan versi terbaru. Offline harus mempertahankan pemakaian lokal dan memberikan pesan kegagalan update yang jelas. Pengujian koneksi DPAPI, startup/enam jam, dan instalasi lintas versi menggunakan matriks manual [CLIENT_TESTING.md](CLIENT_TESTING.md); jangan menandainya lulus sebelum ada hasil nyata.

## Tanda tangan dan peringatan SmartScreen

EXE dan installer rilis 1.1.0 belum ditandatangani sertifikat code-signing, sehingga Windows SmartScreen dapat menampilkan peringatan "unrecognized app". Cara sah memperbaikinya (tanpa teknik penghindaran AV): metadata versi PE yang lengkap, infrastruktur `signtool` yang siap di `build.bat`, `tools/build_installer.ps1`, dan `release.yml` (otomatis aktif bila sertifikat/secret tersedia), sertifikat EV/OV bila ingin SmartScreen lebih cepat, serta publikasi `build-info.json` + `SHA256SUMS` untuk provenance. Langkah mengaktifkan, memverifikasi signature, dan melaporkan false-positive ke vendor ada di [CODE_SIGNING.md](CODE_SIGNING.md).
