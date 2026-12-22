# Menyiapkan rilis Windows

Prosedur untuk maintainer `LukizCookiez/gta-script-hub`. Repository dan aset Releases publik, sehingga installer dapat diunduh dan update diperiksa tanpa login atau token GitHub. Dokumen ini bukan bukti bahwa CI, tag, atau rilis telah dijalankan; hasil manual laptop tetap **Belum diuji** sampai benar-benar diamati.

## Versi dan sumber

1. Tuntaskan perubahan lalu jalankan pemeriksaan dari commit yang akan dirilis. Pastikan working tree bersih; jangan membuat tag dari workspace yang masih berisi perubahan agen lain.
2. Gunakan `APP_VERSION` pada `launcher/version.py` sebagai sumber versi tunggal; cocokkan versi installer, changelog, dan tag `vX.Y.Z` (atau `vX.Y.Z-prerelease` untuk pre-release SemVer). Untuk rilis ini gunakan `1.3.5` / `v1.3.5`; perubahan setelah rilis ini perlu menaikkan `APP_VERSION` lebih dulu. Jangan membuat tag versi uji yang lebih tinggi untuk memancing updater pengguna. Rilis v1.0.0 sampai v1.2.0 berstatus beta dan tidak boleh dipakai sebagai dasar klaim stabil.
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
.venv\Scripts\python.exe tools\release_manifest.py generate --tag v1.3.5
.venv\Scripts\python.exe tools\release_manifest.py verify --tag v1.3.5 --require-update-manifest
```

`build.bat` men-generate `tools/version_info.txt` dari `APP_VERSION` sebelum PyInstaller, lalu `tools/verify_build.py` memeriksa metadata PE executable. `-SkipAppBuild` membungkus executable yang baru diverifikasi tanpa membangunnya lagi. Jangan menggunakannya bila executable berasal dari commit lain. Tanpa opsi itu, `build_installer.ps1` memanggil `build.bat` terlebih dahulu. Bila compiler perlu ditentukan, gunakan `-IsccPath 'C:\lokasi\ISCC.exe'`; bootstrapper yang sudah diunduh dapat diberikan lewat `-WebView2BootstrapperPath`. Script memeriksa tanda tangan penerbit compiler yang diunduh dan bootstrapper Microsoft; hal ini tidak menandatangani aplikasi atau installer GTA Script Hub kecuali sertifikat diberikan lewat `-SignCertificatePfx`/`-SignCertificatePassword` (atau environment `SIGN_CERT_PFX`/`SIGN_CERT_PASSWORD`; lihat [CODE_SIGNING.md](CODE_SIGNING.md)).

Hasil di `artifacts/release/` (ditulis oleh `build_installer.ps1`):

- `GTA-Script-Hub-Setup-X.Y.Z.exe`: installer yang dibagikan; untuk versi ini `GTA-Script-Hub-Setup-1.3.5.exe`.
- `SHA256SUMS`: checksum yang diperiksa `verify_installer.ps1`, `release_manifest.py`, dan updater; file ini wajib menjadi aset Releases bersama installer.
- `SHA256SUMS.txt`: salinan byte-identik dari `SHA256SUMS` dengan baris akhir LF; juga wajib diunggah sebagai aset Releases.
- `build-info.json`: versi, hash executable/installer/bootstrapper, status Authenticode (`app_signature_status`, `app_signature`, `installer_signature`), penerbit bootstrapper, dan versi compiler yang terpakai. `release_manifest.py verify` memvalidasi file ini bersama `SHA256SUMS`.
- `update-manifest.json`: manifest update otomatis berisi `version`, `required`, `release_notes`, `download_url`, `sha256`, dan `published_at` (UTC, format `YYYY-MM-DDTHH:MM:SSZ`). `release_manifest.py generate` membuat file ini dari bagian changelog versi terkait; `verify --require-update-manifest` mewajibkan dan memvalidasinya.

Tandai rilis wajib update di bagian versi `CHANGELOG.md` dengan `[required]` pada heading atau baris, baris `Required-Update: true` / `Required: true`, atau komentar HTML `<!-- required: true -->`. Nilai `false` (misalnya `<!-- required: false -->` atau `Required-Update: false`) menandai rilis opsional secara eksplisit; tanpa penanda, `required` bernilai `false`. `release_manifest.py generate` melewati pembuatan `update-manifest.json` bila changelog tidak memiliki bagian untuk versi tersebut.

Untuk uji siklus instalasi otomatis, gunakan akun Windows uji bersih dengan WebView2 sudah ada:

```powershell
powershell -NoProfile -File tools\verify_installer.ps1 -InstallTest
.venv\Scripts\python.exe tools\verify_update_handoff.py --installer artifacts\release\GTA-Script-Hub-Setup-1.3.5.exe
```

Perintah ini benar-benar memasang, memasang ulang, dan menghapus aplikasi uji. Pemeriksaan sentinel membuktikan file data uji tetap ada; ini tidak menggantikan pemeriksaan profil nyata atau upgrade lintas versi. Lengkapi matriks [CLIENT_TESTING.md](CLIENT_TESTING.md), termasuk Windows tanpa Python, runtime yang belum ada, offline, shortcut, dan pemeliharaan data pengguna.

`verify_update_handoff.py` memakai installer yang sudah dibangun, direktori sementara, serta worker frozen untuk menjalankan helper update sebenarnya. Tool memeriksa penantian bootloader, setup, pembukaan ulang WebView2, dan profil/config yang tetap identik, kemudian uninstall instalasi uji. Tool menolak berjalan bila aplikasi sudah terdaftar agar tidak menimpa instalasi pengguna. Uji ini memasang ulang versi sama; unduhan GitHub dan aksi konfirmasi UI diuji terpisah.

## CI dan kesamaan artefak

[`checks.yml`](../.github/workflows/checks.yml) berjalan pada push branch dan pull request: Windows, Python 3.13 x64, dependency development, audit `pip-audit` terhadap `requirements.txt`, Chromium, lalu `pytest -q`. [`release.yml`](../.github/workflows/release.yml) berjalan saat tag `v*.*.*` di-push ke repository ini: mencocokkan tag dengan `APP_VERSION`, mengambil catatan versi dari changelog, menjalankan audit dependency dan tes, build executable/installer, uji siklus install, menjalankan `release_manifest.py generate` untuk `SHA256SUMS` + `SHA256SUMS.txt` + `update-manifest.json`, lalu memverifikasi semuanya dengan `verify --require-update-manifest` bersama `build-info.json`. Action dipin ke commit SHA. Adanya workflow tidak membuktikan run berhasil; catat hasil run nyata.

Job build menyimpan installer, `SHA256SUMS`, `SHA256SUMS.txt`, `build-info.json`, dan `update-manifest.json` sebagai artefak `release-assets` selama tujuh hari. Job rilis mengunduh artefak yang sama, memverifikasi hash/versi/metadata build dengan `--require-update-manifest`, mencatat status signature (dan memberi peringatan bila unsigned), membuat draft, lalu otomatis menerbitkannya sebagai latest di repository publik. Tag dengan sufiks pre-release (misalnya `v1.3.0-rc.1`) diterbitkan sebagai pre-release, bukan latest, sehingga tidak ditawarkan oleh pemeriksaan `/releases/latest`. Push tag berarti memulai publikasi otomatis; tidak ada gerbang persetujuan laptop di workflow saat ini. Bila secret `SIGN_CERT_PFX_B64` dan `SIGN_CERT_PFX_PASSWORD` di-set pada repo, job build menandatangani app dan installer secara otomatis; tanpa secret, artefak tetap dibangun unsigned. Lihat [CODE_SIGNING.md](CODE_SIGNING.md).

Kontrak rilis CI:

1. Checkout commit SHA yang akan diberi tag dan catat SHA itu pada run. Pin action pihak ketiga ke commit SHA serta versi tool yang digunakan. Catat hash bootstrapper WebView2 karena isi unduhan Microsoft dapat berubah.
2. Jalankan tes, build, serta verifikasi. Promosikan installer dan manifest dari satu run yang berhasil; simpan metadata build serta bukti uji untuk penelusuran sesuai hasil yang tersedia.
3. Upload **file yang sama** ke GitHub Release untuk tag pada commit SHA yang sama. Jangan rebuild di antara verifikasi dan publikasi. Pada jalur CI, job rilis melakukan promosi otomatis; pengujian manual laptop memakai aset rilis tersebut dan dicatat terpisah sebagai belum diuji sampai ada hasil nyata. Aset rilis berisi installer, `SHA256SUMS`, `SHA256SUMS.txt`, `update-manifest.json`, dan `build-info.json` (versi, hash, status signature, penerbit input).
4. Unduh kembali aset rilis dari halaman Releases publik. Bandingkan SHA-256 dengan checksum, metadata build, dan file yang diuji. Jika berbeda, hentikan distribusi dan periksa sumber perbedaannya.

Kesamaan hash berasal dari promosi file yang sama. Dokumen ini tidak menjanjikan build ulang dari sumber menghasilkan byte identik. Metadata build dan checksum harus ikut diperbarui bila file berubah; file yang berubah wajib diuji ulang.

## Rilis 1.3.5 secara manual

Setelah commit final dan pemeriksaan, gunakan workflow rilis dengan tag pada commit yang diuji. Ganti placeholder SHA sebelum menjalankan perintah berikut. Karena `release.yml` aktif untuk tag, push memulai build dan publikasi publik otomatis; jangan menjalankan `gh release create` kedua untuk tag itu.

```powershell
git tag -a v1.3.5 <COMMIT_SHA_YANG_DIUJI> -m "GTA Script Hub v1.3.5"
git push origin v1.3.5
```

Untuk jalur manual bila workflow rilis tidak aktif pada commit tersebut, siapkan installer, manifest checksum, serta tag yang cocok. Buat catatan dari changelog dengan tool yang sama:

```powershell
.venv\Scripts\python.exe tools\release_manifest.py notes --tag v1.3.5 --output artifacts/release/release-notes.md
gh release create v1.3.5 --repo LukizCookiez/gta-script-hub --verify-tag --draft --title "GTA Script Hub v1.3.5" --notes-file artifacts/release/release-notes.md artifacts/release/GTA-Script-Hub-Setup-1.3.5.exe artifacts/release/SHA256SUMS artifacts/release/SHA256SUMS.txt artifacts/release/build-info.json artifacts/release/update-manifest.json
```

## Label beta untuk rilis v1.0.0 sampai v1.2.0

Changelog menandai ketiga rilis tersebut dengan `(beta)`. Tag yang sudah dibagikan tidak dipindahkan atau diganti nama karena akan memutus tautan unduhan dan riwayat commit. Untuk menandai Release GitHub lama sebagai pre-release tanpa mengubah aset, buka halaman Releases, pilih **Edit release** pada tag terkait, centang **Set as a pre-release**, lalu simpan. Judul rilis dapat diubah menjadi `GTA Script Hub v1.x.0 (beta)`. Setelah itu `releases/latest` hanya akan menunjuk rilis stabil terbaru. Langkah ini memerlukan akses maintainer ke GitHub dan tidak dapat dijalankan dari mesin tanpa kredensial.

Catatan versi mencakup perubahan, nama installer, kebutuhan WebView2/internet, status unsigned, lokasi data, batas yang diketahui, dan hasil uji aktual. Hapus kata calon rilis hanya setelah statusnya benar. Jangan menyertakan log pribadi atau data test akun.

Pada jalur manual, periksa draft, aset, hash, tag/commit, dan akses sebelum menerbitkannya di GitHub. Pada jalur CI, tunggu run selesai dan periksa aset terbit; jangan mengunggah build lokal berbeda di atasnya. Jangan memindahkan tag rilis yang sudah dibagikan atau menimpa aset diam-diam; terbitkan versi perbaikan baru.

## Rilis berikutnya dan popup pembaruan

Naikkan `APP_VERSION`, tulis detail perubahan yang sesuai versi tujuan, dan ulangi build/verifikasi. Publikasikan installer, `SHA256SUMS`, `SHA256SUMS.txt`, `update-manifest.json`, dan `build-info.json` dari run yang sama, lalu uji upgrade dari versi yang sedang dipakai pengguna.

Aplikasi memeriksa `https://api.github.com/repos/LukizCookiez/gta-script-hub/releases/latest` secara publik saat startup (bila `auto_check` aktif), setiap enam jam, dan lewat **Check for updates** di Settings / Build. Tidak ada token yang diminta, disimpan, atau dikirim ke frontend. Respons offline, timeout, atau rate limit ditampilkan sebagai kegagalan update tanpa mengganggu pemakaian lokal.

Kartu notifikasi di sudut kanan bawah menampilkan nama dan versi baru, badge **Required update** bila manifest atau catatan rilis menandainya wajib, maksimal enam poin changelog lalu `... and N more`, serta catatan bahwa config, profil, dan log tetap aman. Tombol **Update** mengunduh installer ke folder sementara dengan progres dan memverifikasi SHA-256 sebelum dipasang. **Later** dan tombol tutup menyembunyikan kartu untuk sesi ini; **Skip this version** menyimpan `skipped_version` ke `update-preferences.json` dan tidak ditampilkan untuk update wajib. Konfirmasi instalasi dihentikan bila config belum tersimpan; setelah konfirmasi, aplikasi menghentikan worker, menutup diri, menjalankan installer Inno Setup secara senyap, dan membuka kembali aplikasi. Uji pembatalan, kegagalan jaringan, unduhan terputus, validasi hash, update wajib, dan pelestarian profil. Jangan menganggap publish release otomatis membuktikan alur ini berhasil.

Preferensi update (`skipped_version`, `last_check_at`, `auto_check`) berada di `update-preferences.json` pada folder data pengguna dan tidak ditimpa installer. Mode uji lokal: `python app.py --mock-update --preview` atau `GTA_SCRIPT_HUB_MOCK_UPDATE=1`; tambahkan `--mock-update-required` atau `GTA_SCRIPT_HUB_MOCK_UPDATE_REQUIRED=1` untuk menguji update wajib. Mode mock tidak mengunduh atau memasang file dan tidak memanggil GitHub.

Jangan menanam token maintainer, PAT, atau secret bersama ke executable, frontend, URL rilis, maupun log. `GITHUB_TOKEN` CI hanya untuk job rilis dengan hak minimum dan tidak boleh menjadi kredensial pengguna aplikasi. Berkas data lokal tidak termasuk aset rilis atau bukti uji yang dibagikan.

Dokumentasikan akses gagal sebagai kegagalan update, bukan versi terbaru. Offline harus mempertahankan pemakaian lokal dan memberikan pesan kegagalan update yang jelas. Pengujian startup/enam jam, skip, update wajib, dan instalasi lintas versi menggunakan matriks manual [CLIENT_TESTING.md](CLIENT_TESTING.md); jangan menandainya lulus sebelum ada hasil nyata.

## Tanda tangan dan peringatan SmartScreen

EXE dan installer rilis 1.1.0 belum ditandatangani sertifikat code-signing, sehingga Windows SmartScreen dapat menampilkan peringatan "unrecognized app". Cara sah memperbaikinya (tanpa teknik penghindaran AV): metadata versi PE yang lengkap, infrastruktur `signtool` yang siap di `build.bat`, `tools/build_installer.ps1`, dan `release.yml` (otomatis aktif bila sertifikat/secret tersedia), sertifikat EV/OV bila ingin SmartScreen lebih cepat, serta publikasi `build-info.json` + `SHA256SUMS` + `SHA256SUMS.txt` + `update-manifest.json` untuk provenance. Langkah mengaktifkan, memverifikasi signature, dan melaporkan false-positive ke vendor ada di [CODE_SIGNING.md](CODE_SIGNING.md).
