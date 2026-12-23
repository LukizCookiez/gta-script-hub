# Migrasi Auto Fishing

Sumber: `D:\opencode\macro-sanandreas`. Tujuan: `D:\opencode\gta-script-hub`. Folder sumber diperlakukan sebagai read-only. Tidak ada penghapusan atau pemindahan destruktif; file yang relevan disalin dan diverifikasi dengan SHA-256.

## Pemetaan file

| Sumber | Tujuan | Penanganan |
| --- | --- | --- |
| `autofish/bot.py` | `autofish/bot.py` | Semua kelas dan fungsi state machine identik secara AST. Import default diekspor eksplisit untuk kompatibilitas tes lama. |
| `autofish/engine.py` | `autofish/engine.py` | Mode dan timing dipertahankan; cleanup capture dalam finally, hotkey keluar ditandai cancellation, error capture/tick empat kali berturut-turut menjadi error worker. |
| `autofish/vision.py` | `autofish/vision.py` | Matching tetap; pembacaan file PNG menggunakan bytes+imdecode agar path Unicode Windows bekerja, dan capture memiliki close(). |
| `autofish/winput.py` | `autofish/winput.py` | Input Win32 dan deteksi fokus dipertahankan; key-up/mouse-up dalam finally. |
| `autofish/config.py` | `autofish/config.py` | Normalizer legacy dan tes kompatibilitas dipertahankan; bridge memakai validasi strict tambahan. |
| `autofish/paths.py` | `autofish/paths.py` | Aset dari resource bundle atau folder editable; worker membaca snapshot dari environment, sedangkan config standalone disalin ke folder data pengguna. |
| `auto_fish.py` | `scripts/auto_fish.py` + `autofish/hub.py` | Adapter standar `--config`, `--stop-file`, `--mode`; tidak membuka GUI Tkinter. |
| `assets/*.png` | `assets/autofish/*.png` | Delapan file identik. Startup membuat salinan editable di data pengguna. |
| `config.json` | `data/autofish-config.json` | Salinan identik berisi 29 pengaturan sumber. Menjadi seed preset fishing read-only di bundle. |
| `tests/mock_test.py` | `tests/autofish/scenarios.py` | Simulator lama; lima skenario dibungkus menjadi tes pytest. |
| `tests/test_config.py` | `tests/autofish/legacy_config.py` | Uji sanitasi config sumber dipanggil melalui pytest. |
| `tests/test_paths.py` | `tests/autofish/test_integration.py` | Ekspektasi path ditulis ulang untuk kontrak hub, bukan config di sebelah executable. |
| `gui.py`, `runner.py`, `cli.py`, `run.py`, GUI smoke lama | Tidak disalin | GUI lama digantikan shell PyWebView dan supervisor hub. |
| `build/`, `dist/`, `AutoFishing.spec`, `selftest.log` | Tidak disalin | Build baru memakai spec hub dan folder output sendiri. |

Peta persis 18 file salinan awal tercatat di `artifacts/migration/file-map.json`. Modul `hub`, `settings`, `resources`, `diagnostics`, serta tes integrasi adalah kode adapter baru.

## Config tanpa duplikasi

Empat field bersama tetap berada di root preset launcher: `inventory_command`, `chat_t_delay_ms`, `chat_char_delay_ms`, `chat_enter_delay_ms`. Dua puluh lima field lainnya berada di objek `autofish`.

```json
{
  "inventory_command": "i",
  "chat_t_delay_ms": 300,
  "chat_char_delay_ms": 130,
  "chat_enter_delay_ms": 480,
  "autofish": {
    "target_processes": ["gta_sa.exe"],
    "open_attempts": 3,
    "open_timeout_ms": 1800,
    "match_threshold": 0.7
  }
}
```

Cuplikan di atas hanya memperlihatkan sebagian field. Preset lengkap dihasilkan oleh `ConfigStore`; `data/config.json` memuat contoh lengkap. `fishing_config()` menyatukannya kembali menjadi 29 key engine, dan tes membuktikan hasil default sama dengan JSON sumber. Slash awal pada field inventory diterima UI, lalu dihapus adapter karena engine sudah mengetik `/` sendiri.

Preset lama hub yang belum memiliki `autofish` memperoleh default migrasi ketika dibaca. Delay root dan favorit milik akun tetap dipertahankan. Save berikutnya menulis format lengkap secara atomik. File lama tidak ditulis ulang hanya karena dibaca. Validasi bridge menolak tipe keliru, NaN, koordinat di luar 0..1, nama file dengan traversal, key tak dikenal, serta hotkey jeda/keluar yang sama. Normalizer legacy masih tersedia untuk kompatibilitas API lama, tetapi bridge tidak mengganti nilai invalid secara diam-diam.

Registry pengguna diperbarui hanya jika entri `auto-fishing` masih menunjuk bundled `auto_fish.py`, `custom: false`, dan `demo: true`. Sebelum perubahan dibuat backup `scripts.before-autofish-v1.bak`. Entri demo bawaan `auto-mining`, `auto-inv`, dan `custom-macro` dihapus jika masih `custom: false`, dengan backup `scripts.before-demo-removal.bak`. Entri custom lain dipertahankan, termasuk yang memakai ID serupa. Registry yang rusak menghasilkan error, bukan ditimpa.

## Runtime dan path

Run dan Restart menerima snapshot config akun aktif pada folder `runs/<session>/config.json`. Save ketika worker berjalan berlaku untuk Run/Restart berikutnya. Engine dipanggil dalam proses terpisah; stdout/stderr dibaca supervisor dan tampil di Live Console.

| Mode launcher | Entry engine |
| --- | --- |
| `full` | `run_fishing()` |
| `bait` | `run_inventory()` |
| `minigame` | `run_minigame()` |
| `selftest` | Diagnostik dependency, 8 template, urutan input, capture 32×32; tanpa input keyboard/mouse |

Stop membuat file marker yang dibaca melalui event adapter. Engine memeriksanya pada setiap iterasi, menutup capture, dan keluar 0 untuk cancellation. F10 juga merupakan cancellation; F8 masih jeda/lanjut. Hotkey dapat diubah per profil. Hasil gagal dari engine dan exception keluar non-zero sehingga supervisor menjalankan retry sesuai `auto_restart`, `retry_limit`, `restart_delay_ms`. Penghentian manual tidak diulang.

Windows Job Object mencakup worker dan turunannya. Untuk cleanup, supervisor menunggu proses benar-benar selesai sebelum mempublikasikan Stopped. Penantian handle ditambahkan setelah diagnosis menunjukkan penghitung active-process job dapat nol lebih cepat daripada handle proses menjadi signaled.

Resource immutable berasal dari `Path(__file__).resolve()` dan `_MEIPASS` pada build frozen. Mutable config dan template berada di `%APPDATA%\gta-script-hub`, atau override `GTA_SCRIPT_HUB_DATA_DIR`. Pemanggilan standalone `load_config()`/`save_config()` tanpa snapshot worker memakai `%APPDATA%\gta-script-hub\autofish-config.json` yang disalin sekali dari seed bundle bila belum ada, sehingga tidak pernah menulis ke folder instalasi atau source. Tidak ada ketergantungan ke path sumber `macro-sanandreas` saat runtime. Delapan PNG bundled disalin hanya jika file tujuannya belum ada. Kalibrasi dapat dilakukan pada file dengan nama yang sama di `assets/autofish` data pengguna; backup sebelum mengganti. Jika template hilang, startup mengisi ulang file yang belum ada dari bundle. Template yang korup tidak ditimpa; engine mengeluarkan error.

## Menguji dan memakai build

Saat migrasi, build integrasi ditulis ke `dist/fishing-integration/gta-script-hub.exe` karena executable utama masih dipakai. Setelah proses lama ditutup, build dipromosikan ke `dist/gta-script-hub.exe` dengan hash identik dan diverifikasi. Lokasi tersebut adalah riwayat migrasi. Setelah penataan folder, executable aktif berada di `gta-script-hub.exe` pada root; salinan integrasi dan backup demo lama dihapus. Build berikutnya memakai `build.bat` setelah launcher ditutup.

1. Buka launcher versi integrasi, buat/pilih profil.
2. Periksa Config Editor. Pengaturan sumber menjadi default; preset akun lama tetap memakai delay yang sudah disimpan.
3. Buka pengaturan kartu Auto Fishing. Pilih **Selftest tanpa input game**, lalu Run / Restart. Tunggu pesan seluruh template dan capture berhasil.
4. Pilih **Tes umpan** atau **Memancing lengkap**. Buka game windowed/borderless dan fokuskan jendelanya. Saat launcher atau aplikasi lain di depan, engine menunggu.
5. Stop melalui UI atau F10. Aktifkan auto-restart hanya jika ingin kegagalan teknis/siklus diulang sesuai batas.

Build menyertakan OpenCV, NumPy, dan MSS. Sejak 1.3.5, OpenCV juga membaca frame JPG/PNG untuk replay offline. Build tidak menyertakan Pillow, Tkinter, imageio-ffmpeg, build lama, atau rekaman frame pengujian. Versi dependensi dikunci di `requirements.txt`.

## Bukti verifikasi

Perintah verifikasi (path executable disesuaikan dengan struktur saat ini):

```powershell
# Baseline sumber, -B mencegah penulisan __pycache__:
D:\opencode\gta-script-hub\.venv\Scripts\python.exe -B tests\mock_test.py
# Dari root hub:
.venv\Scripts\python.exe -m pytest -q --cov --cov-fail-under=80 --cov-report=json:artifacts\coverage.json
.venv\Scripts\python.exe tools\verify_migration.py
.venv\Scripts\python.exe tools\diagnose_process_cleanup.py
.venv\Scripts\python.exe tools\verify_build.py
.venv\Scripts\python.exe tools\verify_desktop.py --exe
```

Baseline sumber: lima skenario lulus. Suite gabungan setelah adaptasi: 73 tes lulus, coverage Python 82,26% termasuk paket autofish. Hash 35 file sumber tidak berubah; delapan aset dan config migrasi identik; AST seluruh kelas/fungsi bot tetap sama. Snapshot bukti berada di `artifacts/migration`, `artifacts/ui/fishing-config.png`, `artifacts/build-smoke.json`, dan `artifacts/desktop`.

Tes otomatis memakai target `hub-verification-no-game.exe` agar worker live tidak mengirim input ke game. Urutan normal yang terukur tetap T pada 0,31 s, `/` pada 0,61 s, `i` pada 0,74 s, Enter pada 1,22 s, klik umpan 1,38 s, dan Gunakan 1,66 s dalam simulasi sumber. Lima skenario pemulihan memberi hasil yang sama sesudah migrasi. Pembacaan aset Unicode, form ↔ JSON, save/reload, Stop/Restart, bounded retry akibat template hilang, dan capture cleanup juga diuji.

Pengujian ini belum membuktikan hasil tangkapan pada sesi SAMP nyata setelah migrasi. Template, koordinat, dan algoritma berasal dari proyek yang sudah teruji, tetapi perubahan tampilan server atau fokus game tetap perlu diperiksa pada sesi pengguna. Tidak ada klaim bahwa pengujian otomatis mengoperasikan akun game.
