# gta-script-hub

Launcher desktop Windows untuk mengelola banyak skrip Python dari satu dashboard. Tersedia Run, Stop, Restart, retry saat crash, live console, import skrip, editor config, dan profil lokal dengan preset terpisah.

Unduh installer dari [Releases publik](https://github.com/LukizCookiez/gta-script-hub/releases) tanpa perlu login GitHub. Untuk versi `1.4.1`, nama installernya `GTA-Script-Hub-Setup-1.4.1.exe`. Unduh `SHA256SUMS`, `SHA256SUMS.txt`, `update-manifest.json`, dan `build-info.json` dari rilis yang sama, cocokkan hash, lalu jalankan setup. Versi `v1.0.0` sampai `v1.2.0` berstatus beta. Python tidak diperlukan. Installer memasang aplikasi per pengguna dan menawarkan bootstrapper Microsoft bila WebView2 belum tersedia; pengunduhan runtime memerlukan internet. Build belum ditandatangani sertifikat code-signing dan dapat memunculkan peringatan SmartScreen. Lihat [panduan uji laptop](docs/CLIENT_TESTING.md) sebelum memasang.

Developer tetap dapat membuat satu executable portable `gta-script-hub.exe` pada root melalui `build.bat`. Tutup launcher dan worker sebelum mengganti file tersebut. Sumber versi aplikasi adalah `APP_VERSION` pada `launcher/version.py`. Rilis dari CI dan pengujian manual laptop tetap dicatat terpisah; pengujian di laptop pengguna belum dinyatakan selesai oleh panduan ini.

**Auto Fishing memakai engine dari `macro-sanandreas`**, berikut delapan template dan seluruh preset sumber. Mode lengkap membuka inventaris lewat chat, mencari label Cacing, menekan Gunakan, lalu membaca mini-game N/Y/ALT. Mode Tes umpan dan Mini-game saja juga tersedia. Pilih **Selftest tanpa input game** dari pengaturan kartu untuk menguji dependency, template, urutan input, dan capture tanpa mengirim tombol. Engine menyesuaikan resolusi, DPI, dan mode widescreen lewat koordinat relatif, deteksi struktur, profil kalibrasi (`--calibrate`), serta pacing adaptif; detail dan checklist uji ada di [RESOLUTION_COMPATIBILITY.md](docs/RESOLUTION_COMPATIBILITY.md).

**Auto Mining** tersedia di Runner dengan mode dry-run, kalibrasi kamera, dan otomatis. Mulai di tembok peleburan saat petunjuk ALT dan radar terlihat. Periksa log dry-run: `radar=Radar(...)` menunjukkan posisi dan arah terbaca. Kalibrasi ulang DX bila sensitivitas mouse berubah.

Mode otomatis mengikuti koordinat relatif pada peta tambang. Karakter menekan ALT berkala dalam perjalanan ke batu, melepas input saat pemindai terbuka, lalu berbalik setelah batu terkonfirmasi. ALT baru aktif lagi setelah jeda (bawaan 1,8 detik sejak mulai berjalan pulang) dan karakter menjauh dari gundukan. Di tembok, karakter menyesuaikan posisi dan menunggu panel peleburan selesai. Durasi simulasi hanya berlaku untuk dry-run tanpa radar. Batas tanpa kemajuan menjeda rute bila jarak ke tujuan tidak berkurang.

Deteksi menyesuaikan ukuran gambar dan koordinat klik serta mengenali radar bulat dan oval. Mod yang menyembunyikan arah utara, mengganti tata letak peta, atau mengubah teks panel bisa mengganggu deteksi. Jika radar hilang saat navigasi, mode otomatis melepas tombol dan menjeda sesi bila radar tetap tidak terbaca.

Pemetaan file, perubahan adapter, serta bukti bahwa sumber tetap utuh tersedia di [MIGRATION_AUTOFISH.md](docs/MIGRATION_AUTOFISH.md).

## Update dari repository publik

Repository dan aset rilis publik, sehingga installer dan pembaruan dapat diunduh tanpa login atau token GitHub. Aplikasi memeriksa `https://api.github.com/repos/LukizCookiez/gta-script-hub/releases/latest` secara publik saat startup (bila `auto_check` aktif), setiap enam jam, dan lewat **Check for updates** di Settings / Build. Tidak ada PAT yang diminta, disimpan, atau dikirim ke frontend.

Alur update memeriksa rilis saat startup dan setiap enam jam selama aplikasi berjalan. Tombol **Check for updates** menjalankan pemeriksaan manual. Kartu di sudut aplikasi menampilkan versi, detail rilis, badge **Required update** bila wajib, maksimal enam poin changelog, serta tombol **Update**, **Later**, dan **Skip this version** (disembunyikan untuk update wajib). Unduhan diverifikasi SHA-256 sebelum dipasang. Instalasi memerlukan konfirmasi; aplikasi menghentikan worker dan menutup dirinya sebelum setup berjalan. Simpan perubahan Config Editor terlebih dahulu karena UI mencegah instalasi saat config belum disimpan. Profil dan preset di `%APPDATA%\gta-script-hub` dipertahankan, dan preferensi update disimpan terpisah di `update-preferences.json`.

Mode uji lokal: `python app.py --mock-update --preview` atau environment `GTA_SCRIPT_HUB_MOCK_UPDATE=1`; tambahkan `--mock-update-required` atau `GTA_SCRIPT_HUB_MOCK_UPDATE_REQUIRED=1` untuk menguji update wajib. Mode mock tidak mengunduh atau memasang file dan tidak memanggil GitHub.

Alur ini masih memerlukan [pengujian laptop online/offline dan upgrade lintas versi](docs/CLIENT_TESTING.md). Tidak adanya jaringan atau rate limit GitHub harus tampil sebagai kegagalan pemeriksaan, bukan bukti bahwa versi sudah terbaru. Catatan perubahan tersedia di [CHANGELOG.md](CHANGELOG.md); maintainer mengikuti [panduan rilis](docs/RELEASING.md).

## Mulai memakai aplikasi

1. Buka `.exe`, lalu klik kartu akun atau **Buat profil**.
2. Isi username lokal dan server target. Profil ini tidak melakukan login ke server game.
3. Klik **Run** pada kartu skrip. UI memakai **Mode Satu Skrip**: hanya satu skrip aktif pada satu waktu, sehingga hentikan skrip berjalan sebelum menjalankan skrip lain. Backend tetap menolak lebih dari 16 proses aktif.
4. Pantau stdout dan stderr di halaman **Live Console**, lalu buka halaman **Runner** per skrip untuk memilih mode, melihat PID/path/retry, serta memakai Jeda, Lanjutkan, atau Ulangi.
5. Klik Stop, Restart, atau Stop All. Saat berpindah profil atau sign out, semua worker harus sudah berhenti.
6. Atur delay dan auto-restart default melalui Config Editor. Auto-restart juga dapat diaktifkan per skrip lewat sakelar di kartu Dashboard; pengaturan disimpan per profil dan berlaku pada Run/Restart berikutnya. Buka bagian **Auto Fishing · pengaturan hasil migrasi** untuk hotkey, threshold, target proses fishing, koordinat, retry inventory, widescreen, pacing adaptif, overlay debug, dan profil kalibrasi. Form dan JSON dapat diedit dua arah. Klik Save Config untuk menyimpan. Reset mengisi ulang form; Save tetap diperlukan.

`Ctrl+K` membuka pencarian skrip. Favorit mengikuti profil aktif. Export log menulis file ke folder `exports` pada data aplikasi. Clear hanya membersihkan tampilan; export tetap mengambil riwayat engine yang tersimpan di memori.

Indikator topbar memeriksa keberadaan nama pada `target_process`. Target engine fishing diatur terpisah melalui `autofish.target_processes`; default `gta_sa.exe` dan `vmware.exe` agar bot dapat berjalan saat jendela VMware host berada di depan. Bot hanya bekerja ketika jendela proses target berada di depan. Indikator topbar **bukan pemeriksaan koneksi jaringan ke server game**. CPU berasal dari penggunaan sistem; angka RAM menjumlahkan proses launcher dan worker langsung, tidak termasuk seluruh proses render WebView2.

## Stack

Python 3.13 menjalankan backend dan worker. PyWebView memakai WebView2 untuk HTML/CSS/JavaScript lokal. Stack ini dipilih karena cocok dengan prototype HTML, mendukung animasi CSS, dialog, grid responsif, serta integrasi Python dan PyInstaller. UI tidak memakai CDN, font eksternal, Node.js, atau framework frontend saat runtime.

Electron juga cocok untuk HTML/CSS, tetapi membawa runtime Chromium sendiri. PySide6/QML memerlukan penulisan ulang bahasa UI dari prototype. PyWebView memanfaatkan WebView2 yang tersedia di Windows.

## Development

Gunakan Windows 10/11 x64, Python 3.13 x64, dan WebView2 Runtime.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe app.py
```

Preview browser memakai backend yang sama dan hanya dibuka melalui flag development:

```powershell
.venv\Scripts\python.exe app.py --preview --port 8765
```

Buka `http://127.0.0.1:8765`. Preview memvalidasi Host, Origin, dan token per proses. Dialog file native tersedia pada aplikasi desktop; preview menerima path lengkap melalui form Add Script.

## Struktur proyek

```text
gta-script-hub/
├── .github/
│   ├── ISSUE_TEMPLATE/bug_report.yml # Form bug tanpa log pribadi
│   └── workflows/                  # checks.yml dan release.yml
├── app.py                         # Bootstrap desktop, allowlisted bridge, preview HTTP, worker dispatch
├── autofish/                      # Engine asli, vision, input Win32, adapter hub, validasi, path
├── assets/autofish/                # Delapan template PNG hasil migrasi
├── launcher/
│   ├── paths.py                   # Path resource bundle dan data pengguna
│   ├── storage.py                 # JSON read + atomic write
│   ├── config_store.py            # Schema, validasi, default config
│   ├── profile_store.py           # Profil dan config.json per akun
│   ├── script_registry.py         # Manifest, import, validasi path
│   ├── process_manager.py         # Supervisor per skrip, state, retry, streaming log
│   ├── process_job.py             # Windows Job Object untuk seluruh turunan worker
│   ├── version.py                 # APP_VERSION dan repository update
│   ├── updater.py                 # Periksa rilis GitHub dan unduh installer
│   ├── update_credentials.py      # Kompatibilitas kredensial lama (updater publik tidak memakai token)
│   ├── update_install.py          # Handoff instalasi setelah aplikasi ditutup
│   ├── desktop_instance.py        # Penguncian instance desktop
│   └── smoke.py                   # Probe worker dalam build frozen
├── scripts/
│   ├── auto_fish.py               # Adapter worker Auto Fishing
│   └── standalone_template.py     # Template untuk tombol Buat template
├── data/
│   ├── config.json                # Contoh default yang ikut bundle
│   ├── autofish-config.json       # Salinan identik config sumber, read-only reference
│   └── scripts.json               # Registry awal
├── web/
│   ├── index.html                 # Shell, navigasi, console, dialog
│   ├── styles.css                 # Tokens, komponen, animasi, responsive, reduced motion
│   ├── app.js                     # Views, bridge client, polling, validasi UI
│   └── lucide.min.js              # Ikon Lucide 0.468.0, lokal
├── tests/                         # Unit, integrasi proses, keamanan preview, UI Playwright
├── tools/
│   ├── gta-script-hub.spec          # Konfigurasi bundle PyInstaller
│   ├── build_installer.ps1        # Bungkus executable menjadi installer Windows
│   ├── installer.iss              # Setup Inno per pengguna dan bootstrapper WebView2
│   ├── verify_installer.ps1       # Verifikasi hash serta siklus install/uninstall
│   ├── verify_build.py            # Jalankan worker frozen dari direktori berbeda
│   ├── verify_desktop.py          # Verifikasi UI development/.exe pada WebView2
│   ├── verify_migration.py        # Hash sumber/aset/config dan kesetaraan AST bot
│   └── diagnose_process_cleanup.py # Probe handle descendant Windows
├── docs/
│   ├── MIGRATION_AUTOFISH.md
│   ├── DESIGN.md
│   ├── SCRIPT_CONTRACT.md
│   ├── CLIENT_TESTING.md
│   ├── RELEASING.md
│   └── VERIFICATION.md
├── CHANGELOG.md
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml
├── build.bat
├── gta-script-hub.exe              # Satu executable lokal, tidak masuk Git
└── artifacts/                     # Hasil lokal, tidak masuk Git
    ├── build/                     # File perantara PyInstaller
    ├── cache/                     # Cache pytest dan Ruff
    ├── coverage/                  # Database dan laporan coverage
    ├── test-data/                 # Data uji manual yang diarsipkan
    ├── desktop/                   # Report dan screenshot WebView2
    ├── migration/                 # Bukti migrasi Auto Fishing
    ├── release/                   # Installer, checksum, dan metadata build
    └── ui/                        # Report dan screenshot browser
```

`data/` berisi default bawaan yang masuk Git. Profil, preset pribadi, dan script hasil import disimpan di `%APPDATA%\gta-script-hub`, terpisah dari proyek. `.venv/` tetap di root untuk interpreter lokal. Cache bytecode `__pycache__` dapat dibuat ulang oleh Python dan diabaikan Git.

## Build `.exe`

```powershell
build.bat
```

Script menyiapkan dependency, menjalankan PyInstaller dengan `tools/gta-script-hub.spec`, lalu menguji worker frozen menggunakan data sementara. Hasil berada di `gta-script-hub.exe` pada root; file perantara berada di `artifacts/build/`. Build memakai `console=False`, sehingga tidak membuka CMD untuk setiap worker. Spec hanya membundel daftar file generik yang diizinkan; `tools/verify_build.py` memeriksa arsip `.exe` agar tidak memuat profil, preset pribadi, log, atau file runtime lain, lalu memastikan smoke test menulis hanya ke folder data terisolasi.

Tutup launcher dan worker sebelum build agar Windows mengizinkan file utama ditimpa. `build.bat` tidak menerima argumen lokasi output. Setiap build memperbarui file utama yang sama; versi kode disimpan melalui Git.

Untuk verifikasi UI desktop tambahan:

```powershell
.venv\Scripts\python.exe -m playwright install chromium
.venv\Scripts\python.exe tools\verify_desktop.py --exe
```

Tool tersebut membuka jendela aplikasi sementara dengan port debugging lokal yang dipilih otomatis, menguji dua worker, lalu menutupnya. Mode biasa tidak mengaktifkan port debugging. Build saat ini belum ditandatangani dengan sertifikat code-signing.

Untuk membuat installer dari source, jalankan `powershell -NoProfile -File tools\build_installer.ps1`; hasilnya berada di `artifacts/release/`. Jalankan `powershell -NoProfile -File tools\verify_installer.ps1` untuk memeriksa versi dan hash. Instruksi CI, uji siklus instalasi, dan promosi file yang sama ke Releases ada di [RELEASING.md](docs/RELEASING.md).

## Riwayat update dengan Git

Git menyimpan versi kode, aset bawaan, dokumentasi, dan pengujian. File `.exe`, folder `artifacts/`, environment Python, serta cache diabaikan. Simpan perubahan yang sudah diperiksa sebagai commit:

```powershell
git status
git diff
git add .
git diff --cached
git commit -m "fix(autofish): perbaiki deteksi mini-game"
```

Sesuaikan pesan commit dengan perubahan yang dibuat. Lihat riwayat memakai `git log --oneline`. Git menyimpan riwayat ketika commit dibuat; penyimpanan file saja belum mencatat versi baru.

Saat mengembangkan aplikasi, jalankan `.venv\Scripts\python.exe app.py` dan buka ulang setelah mengubah kode. Jalankan `build.bat` saat ingin memperbarui `.exe` untuk dipakai atau dibagikan. Perubahan launcher, tampilan, engine bawaan, atau dependency bundle tetap memerlukan build ulang; hasilnya mengganti `gta-script-hub.exe` pada root.

Script yang diimpor melalui Add Script berada di `%APPDATA%\gta-script-hub\scripts`, di luar repository. Simpan sumber script tersebut di repository bila ingin riwayatnya tercatat juga. Add Script menyalin file; perubahan pada sumber di repository tidak otomatis memperbarui salinan yang sudah diimpor.

Remote `origin` mengarah ke repository publik `LukizCookiez/gta-script-hub`. Hanya commit yang sudah di-push tersimpan di remote; profil, preset, token lokal, executable, dan artefak yang diabaikan Git memerlukan penanganan terpisah. Installer dibagikan melalui Releases publik.

## Data pengguna dan pemulihan

Lokasi default: `%APPDATA%\gta-script-hub\`.

```text
config.json                         # Default untuk profil baru/reset
profiles.json                       # Metadata dan profil aktif
profiles/<id>/config.json            # Preset + favorite_scripts
scripts.json                        # Registry lokal
autofish-config.json                 # Config standalone Auto Fishing (disalin dari seed bundle)
scripts/custom-<id>.py               # Salinan script hasil import
assets/autofish/*.png                # Template editable; startup tidak menimpa file yang ada
scripts.before-autofish-v1.bak       # Backup sebelum upgrade entri fishing lama
scripts.before-demo-removal.bak      # Backup sebelum entri demo bawaan dihapus
runs/<session>/config.json           # Snapshot config worker
runs/<session>/output.log            # Log sesi, dibatasi 10 MB
runs/<session>/stop                  # Sinyal cooperative stop
exports/hub-<timestamp>.log          # Export log
launcher.log                        # Log diagnostik berotasi, 3 x 1 MB
```

Override data untuk pengujian:

```powershell
$env:GTA_SCRIPT_HUB_DATA_DIR = "D:\HubTestData"
.venv\Scripts\python.exe app.py
```

Backup folder data untuk memindahkan profil dan skrip. Berkas `update-preferences.json` menyimpan preferensi pemeriksaan update dan ikut tersalin bersama data lain. JSON rusak menghasilkan error yang terlihat dan tidak ditimpa dengan default. Pulihkan file dari backup atau perbaiki JSON, lalu buka ulang aplikasi. Hindari dua proses development memakai direktori data yang sama. Folder `runs` menyimpan arsip sesi dan dapat dibersihkan saat aplikasi ditutup; retensi total disk belum otomatis. Upgrade dan uninstall mempertahankan data pengguna; penghapusan data pribadi dilakukan terpisah oleh pemiliknya.

## Menambah skrip

Pakai **Script Library → Buat template** untuk membuat file mandiri yang mengikuti kontrak. Salin atau edit file pada path yang ditampilkan melalui Kelola skrip. Untuk entry lain, pilih **Add Script**, isi metadata, dan pilih file `.py` tepercaya.

Detail argumen, konfigurasi, batas dependency, dan manifest tersedia di [SCRIPT_CONTRACT.md](docs/SCRIPT_CONTRACT.md).

## Verifikasi

```powershell
.venv\Scripts\python.exe -m playwright install chromium
.venv\Scripts\python.exe -m pytest -q --cov --cov-fail-under=80
node --check web\app.js
.venv\Scripts\python.exe tools\verify_build.py
```

Coverage disimpan di `artifacts/coverage/`. `verify_build.py` memerlukan executable yang sudah dibuat melalui `build.bat`. Verifikasi migrasi historis memakai `tools/verify_migration.py`; tool ini memerlukan proyek sumber asli `macro-sanandreas` dan snapshot lokal `artifacts/migration/source-before.json`, yang tidak disertakan dalam Git.

Hasil aktual, cakupan interaksi, screenshot, dan batas pengujian tercatat di [VERIFICATION.md](docs/VERIFICATION.md).
