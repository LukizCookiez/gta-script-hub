# gta-script-hub

Launcher desktop Windows untuk mengelola banyak skrip Python dari satu dashboard. Tersedia Run, Stop, Restart, retry saat crash, live console, import skrip, editor config, dan profil lokal dengan preset terpisah.

**Executable:** `gta-script-hub.exe`, langsung di folder utama proyek. Jalankan `build.bat` untuk membuat atau memperbaruinya setelah clone. Tutup launcher yang sedang berjalan sebelum mengganti `.exe`. Windows memerlukan Microsoft Edge WebView2 Runtime. Python tidak diperlukan pada komputer pengguna untuk menjalankan build tersebut.

**Auto Fishing kini memakai engine asli dari `macro-sanandreas`**, berikut delapan template dan seluruh preset sumber. Mode lengkap membuka chat/inventory, memakai Cacing, lalu membaca mini-game N/Y/ALT. Mode Tes umpan dan Mini-game saja juga tersedia. Pilih **Selftest tanpa input game** dari pengaturan kartu untuk menguji dependency, template, urutan input, dan capture tanpa mengirim tombol. Hanya Auto Fishing yang dibundel; tidak ada modul demo. Skrip lain dapat diimpor melalui Script Library.

Pemetaan file, perubahan adapter, serta bukti bahwa sumber tetap utuh tersedia di [MIGRATION_AUTOFISH.md](docs/MIGRATION_AUTOFISH.md).

## Mulai memakai aplikasi

1. Buka `.exe`, lalu klik kartu akun atau **Buat profil**.
2. Isi username lokal dan server target. Profil ini tidak melakukan login ke server game.
3. Klik **Run Script** pada satu atau beberapa kartu. Maksimal 16 worker aktif bersamaan.
4. Pantau stdout dan stderr di Live Console. Tombol slider kartu membuka pilihan mode, PID, path, dan retry.
5. Klik Stop, Restart, atau Stop All. Saat berpindah profil atau sign out, semua worker harus sudah berhenti.
6. Atur delay dan auto-restart melalui Config Editor. Buka bagian **Auto Fishing · pengaturan hasil migrasi** untuk hotkey, threshold, target proses fishing, koordinat, dan retry inventory. Form dan JSON dapat diedit dua arah. Klik Save Config untuk menyimpan. Reset mengisi ulang form; Save tetap diperlukan.

`Ctrl+K` membuka pencarian skrip. Favorit mengikuti profil aktif. Export log menulis file ke folder `exports` pada data aplikasi. Clear hanya membersihkan tampilan; export tetap mengambil riwayat engine yang tersimpan di memori.

Indikator topbar memeriksa keberadaan nama pada `target_process`. Target engine fishing diatur terpisah melalui `autofish.target_processes`; default keduanya `gta_sa.exe`. Bot hanya bekerja ketika jendela proses target berada di depan. Indikator topbar **bukan pemeriksaan koneksi jaringan ke Arsy Asia GTA**. CPU berasal dari penggunaan sistem; angka RAM menjumlahkan proses launcher dan worker langsung, tidak termasuk seluruh proses render WebView2.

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
│   ├── verify_build.py            # Jalankan worker frozen dari direktori berbeda
│   ├── verify_desktop.py          # Verifikasi UI development/.exe pada WebView2
│   ├── verify_migration.py        # Hash sumber/aset/config dan kesetaraan AST bot
│   └── diagnose_process_cleanup.py # Probe handle descendant Windows
├── docs/
│   ├── MIGRATION_AUTOFISH.md
│   ├── DESIGN.md
│   ├── SCRIPT_CONTRACT.md
│   └── VERIFICATION.md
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
    └── ui/                        # Report dan screenshot browser
```

`data/` berisi default bawaan yang masuk Git. Profil, preset pribadi, dan script hasil import disimpan di `%APPDATA%\gta-script-hub`, terpisah dari proyek. `.venv/` tetap di root untuk interpreter lokal. Cache bytecode `__pycache__` dapat dibuat ulang oleh Python dan diabaikan Git.

## Build `.exe`

```powershell
build.bat
```

Script menyiapkan dependency, menjalankan PyInstaller dengan `tools/gta-script-hub.spec`, lalu menguji worker frozen menggunakan data sementara. Hasil berada di `gta-script-hub.exe` pada root; file perantara berada di `artifacts/build/`. Build memakai `console=False`, sehingga tidak membuka CMD untuk setiap worker. Aset dan modul bawaan masuk ke bundle; data pengguna berada di luar bundle.

Tutup launcher dan worker sebelum build agar Windows mengizinkan file utama ditimpa. `build.bat` tidak menerima argumen lokasi output. Setiap build memperbarui file utama yang sama; versi kode disimpan melalui Git.

Untuk verifikasi UI desktop tambahan:

```powershell
.venv\Scripts\python.exe -m playwright install chromium
.venv\Scripts\python.exe tools\verify_desktop.py --exe
```

Tool tersebut membuka jendela aplikasi sementara dengan port debugging lokal yang dipilih otomatis, menguji dua worker, lalu menutupnya. Mode biasa tidak mengaktifkan port debugging. Build saat ini belum ditandatangani dengan sertifikat code-signing.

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

Repository lokal belum merupakan backup di GitHub. Untuk backup jarak jauh, hubungkan remote dan push ke repository tujuan.

## Data pengguna dan pemulihan

Lokasi default: `%APPDATA%\gta-script-hub\`.

```text
config.json                         # Default untuk profil baru/reset
profiles.json                       # Metadata dan profil aktif
profiles/<id>/config.json            # Preset + favorite_scripts
scripts.json                        # Registry lokal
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

Backup folder data untuk memindahkan akun dan skrip. JSON rusak menghasilkan error yang terlihat dan tidak ditimpa dengan default. Pulihkan file dari backup atau perbaiki JSON, lalu buka ulang aplikasi. Jangan menjalankan dua instance menggunakan folder data yang sama karena penyimpanan belum memakai kunci lintas proses. Folder `runs` menyimpan arsip sesi dan dapat dibersihkan saat aplikasi ditutup; retensi total disk belum otomatis.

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
