# Hasil verifikasi

## Penataan folder, 18 Desember 2026

Executable aplikasi sekarang hanya `gta-script-hub.exe` pada root. Spec pindah ke `tools/`; file perantara build, cache tool, coverage, dan data uji manual berada di `artifacts/`. Dua executable lama dan folder `dist/` dihapus setelah build root lolos smoke test. Cache lama pada folder source dibersihkan; Python dapat membuatnya lagi saat dijalankan.

| Pemeriksaan | Hasil aktual |
| --- | --- |
| `cmd /c build.bat` | Build root berhasil; worker custom dan selftest Auto Fishing exit 0; resource bundle tersedia |
| `pytest -q --cov --cov-fail-under=80 --cov-report=json:artifacts/coverage/coverage.json` melalui `.venv` | 73 passed, coverage 82,26% |
| `tools/verify_desktop.py --exe` melalui `.venv` | Windows WebView2; 2 worker, streaming, Restart, Stop All, selftest dari UI berhasil; browser_errors kosong |
| `node --check web/app.js` | Exit 0 |
| `pip check` melalui `.venv` | No broken requirements found |
| `git diff --check` | Tidak ada masalah whitespace |
| Git ignore dan pemindaian pola secret | Executable, artifacts, virtualenv, dan `.env.local` diabaikan; tidak ada kecocokan pola private key/token pada file tracked yang dipindai |

UI E2E memeriksa path executable baru di Settings. Enam halaman diperiksa pada 1380×960, 1024×768, dan 390×844 tanpa overflow horizontal; Escape dan pengembalian fokus tetap lulus. Bukti baru: `artifacts/build-smoke.json`, `artifacts/coverage/coverage.json`, `artifacts/desktop/exe-report.json`, `artifacts/ui/workflows.json`, dan `artifacts/ui/responsive.json`. Laporan coverage lama dipindah ke `artifacts/coverage/baseline.json`.

Pemeriksaan secret berbasis pola dan `pip check` bukan audit seluruh kerentanan dependency. Penataan ini tidak mengubah endpoint, autentikasi, validasi input, atau perilaku engine. Tidak ada push GitHub dalam pekerjaan ini.

## Baseline integrasi sebelumnya

Versi integrasi Auto Fishing: lihat [MIGRATION_AUTOFISH.md](MIGRATION_AUTOFISH.md). Suite terbaru mencakup 73 tes dan coverage 82,26% untuk launcher + autofish. Build final hanya membundel Auto Fishing; `verify_build` pada salinan integrasi dan `verify_desktop --exe` pada `dist\gta-script-hub.exe` lulus. Uraian di bawah menyimpan baseline launcher sebelum migrasi; angka baseline tidak mewakili cakupan terbaru.

Lingkungan pengujian: Windows 11 x64, Python 3.13.18, PyWebView 6.1, PyInstaller 6.20.0, Chromium Playwright dan Microsoft Edge WebView2.

Path `dist` dan perintah PyInstaller pada baseline di bawah merekam struktur lama. Struktur saat ini memakai `build.bat`, spec di `tools/gta-script-hub.spec`, output `gta-script-hub.exe` pada root, serta file perantara di `artifacts/build/`. Tool verifikasi secara default memakai executable pada root.

## Perintah dan hasil

| Pemeriksaan | Perintah | Hasil aktual |
| --- | --- | --- |
| Unit, proses, keamanan, UI | `.venv\Scripts\python.exe -m pytest -q --cov --cov-fail-under=80 --cov-report=json:artifacts\coverage.json` | 32 passed, coverage Python 82,59% |
| Sintaks JavaScript | `node --check web\app.js` | Exit 0 |
| Build | `.venv\Scripts\python.exe -m PyInstaller --noconfirm gta-script-hub.spec` | `.exe` berhasil dibuat |
| Worker frozen | `.venv\Scripts\python.exe tools\verify_build.py` | Aset/config ditemukan, exit worker 0, 8 baris log |
| Desktop development | `.venv\Scripts\python.exe tools\verify_desktop.py` | 2 worker bersamaan, streaming, Stop All, 0 error browser |
| Desktop `.exe` | `.venv\Scripts\python.exe tools\verify_desktop.py --exe` | WebView2 membuka bundle `_MEI…`, 2 worker dan Stop All berhasil |
| Kontras teks sekunder | Skill `contrast-check.py`, `#99A5B8` / `#171C27` | 6,84:1, AA normal text |

Coverage di atas menghitung source Python pada proses pytest. Cabang bootstrap GUI dan kode worker frozen diuji terpisah lewat probe desktop/build; hasilnya tidak digabungkan menjadi angka coverage. Cakupan JavaScript bukan bagian dari angka 82,59%.

## Bukti alur klik

| Kontrol | Hasil yang diamati |
| --- | --- |
| Sidebar, enam halaman | Judul dan konten tujuan berubah; label aktif sesuai |
| Run tanpa akun | Error meminta sign in lokal, tidak membuat worker |
| Buat profil | Modal menyimpan profil; kartu sidebar berubah |
| Dua tombol Run | Auto Fishing dan Inventory memiliki PID berbeda; console menerima output |
| Restart | PID berubah dan worker lama selesai |
| Stop All | Jumlah aktif menjadi 0; cleanup tercatat |
| Slider skrip | Modal mode terbuka; mode crash-test dapat dipilih |
| Crash/retry | Stderr masuk console; jumlah retry berhenti pada batas |
| Form delay | JSON berubah mengikuti input |
| Input angka tidak valid | Pesan validasi muncul dan Save nonaktif |
| JSON tidak valid | Badge INVALID, Save nonaktif; JSON valid mengisi form |
| Save Config | Preset disimpan; penanda perubahan hilang |
| Switch akun | Delay akun baru 300 ms; kembali ke akun lama memuat preset 555 ms |
| Sign out | Kartu berubah menjadi Belum masuk |
| Cari/filter/favorit | Hasil menyusut sesuai filter; kondisi kosong menampilkan petunjuk |
| Buat template | Modul baru muncul pada registry dan library |
| Add Script | File `.py` disalin; worker custom menjalankan output yang dipilih |
| Deskripsi mengandung HTML | Ditampilkan sebagai teks, tidak mengeksekusi handler |
| Filter console | Skrip dan level ERROR menyaring log |
| Export | File `.log` dibuat pada data aplikasi |
| Clear | Tampilan menjadi 0 baris |
| Auto-scroll | Tombol mengubah status follow |
| Expand | `aria-expanded` berubah dan tinggi panel bertambah |
| Ciutkan sidebar | Lebar sidebar berubah dan dapat dikembalikan |
| Settings animasi | Class no-motion aktif/nonaktif |
| Quick search | Fokus pindah ke input pencarian |
| Modal | Fokus masuk ke form; Escape menutup dan mengembalikan fokus |
| Drawer pada 390 px | Membuka navigasi, fokus ke link, Escape kembali ke tombol menu |

Reset form, browse file native, stop melalui wheel/keyboard, dan validasi form kosong juga memiliki implementasi yang ditinjau. Dialog file Windows belum diautomasi dengan klik pemilih file; E2E import menggunakan path lengkap.

## Regresi proses dan TDD

Pengujian awal: 19 passed dan satu kegagalan `test_worker_exit_cleans_spawned_descendants`. Worker induk keluar normal, tetapi child yang dibuatnya masih hidup. Solusi awal berbasis pencarian turunan PID tidak dapat menjamin cleanup setelah induk keluar.

Perbaikan memakai Windows Job Object dan ready-file handshake: launcher memasukkan worker ke job sebelum entry custom mulai. Job memiliki `KILL_ON_JOB_CLOSE`. Pengujian berikut menemukan race karena `TerminateJobObject` kembali sebelum Windows selesai melepas proses. Perbaikan menunggu penghitung active-process job menjadi 0 sebelum status Stopped dipublikasikan. Regresi child cleanup dan forced stop lalu lulus, diikuti seluruh suite 31 pengujian.

Test baru `test_desktop_bridge_exposes_only_allowlisted_invoke` awalnya gagal karena wrapper belum ada. Wrapper `DesktopBridge` ditambahkan setelah RED. Hasil GREEN membuktikan hanya `invoke` yang tersedia; ini juga diperiksa melalui JavaScript pada `.exe` asli. PyWebView menginspeksi atribut publik secara rekursif, sehingga controller internal sengaja tidak dipasang sebagai `js_api`.

Pengujian fitur utama ditambahkan setelah implementasi awal. Karena itu proyek ini tidak diklaim dibangun sepenuhnya dengan tests-first. RED/GREEN di atas merupakan regresi yang benar-benar diamati.

Regresi metrik tambahan membuktikan CPU harus memakai baseline yang sama meskipun callback bridge datang dari thread berbeda. Pemanggilan `cpu_percent()` yang baseline-nya per thread diganti dengan selisih `cpu_times()` milik controller. Test awal menghasilkan 0% saat seharusnya 30%; test terakhir membuktikan sampel 30% lalu 40% melalui dua thread berbeda. Suite akhir: 32 passed.

## Keamanan dan batas pengujian

Frontend memakai CSP dan escape HTML untuk data skrip, profil, serta log. Bridge desktop hanya menyediakan dispatcher allowlist. Preview development mengikat `127.0.0.1`, memeriksa Host/Origin/token, membatasi body request, dan tidak menyajikan file proyek di luar aset yang diizinkan. Subprocess memakai array argumen, tanpa shell. Path registry dibatasi root scripts dan config divalidasi kembali oleh backend. Penulisan JSON memakai temporary file dan atomic replace. File JSON rusak tidak ditimpa diam-diam.

Skrip custom adalah kode Python tepercaya dengan hak akun pengguna, tanpa sandbox. Profil lokal bukan autentikasi backend; data lokal belum dienkripsi. Dua instance dengan satu direktori data belum didukung. Arsip runs belum memiliki retensi total otomatis. Build belum code-signed. Tidak ada pemeriksaan langsung di server SAMP atau sesi game GTA; satu-satunya modul bawaan adalah Auto Fishing, yang belum diuji pada sesi server nyata. Tidak ada klaim audit WCAG penuh, pengukuran 60 fps, atau verifikasi komputer Windows bersih tanpa dependency development.

## Lokasi bukti

- `artifacts/build-smoke.json`
- `artifacts/coverage.json`
- `artifacts/desktop/development-report.json`
- `artifacts/desktop/exe-report.json` dan `exe-running.png`
- `artifacts/ui/workflows.json`, `responsive.json`, serta screenshot per halaman/viewport
- `artifacts/ui/design-evidence.json`
