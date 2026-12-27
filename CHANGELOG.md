# Changelog

## v1.4.1: Auto Fishing menekan tombol setelah bacaan stabil

- Tombol mini-game memancing hanya ditekan setelah terbaca sama pada dua frame berurutan (0,12 detik), atau langsung bila bacaan hampir sempurna (skor 0,90). Salah baca satu frame karena mod/resolusi tidak lagi mengirim tombol yang salah.
- Pengulangan tombol yang sama tetap memakai `retry_same_key_ms` 550 ms, jadi irama tekanan tidak berubah dan tidak memicu spam.
- Verifikasi: 339 tes Auto Fishing lulus, `ruff` bersih, dan uji langsung di GTA:SA:MP 1920 x 1080 tidak lagi memunculkan chat "Kamu tidak menekan tombol selama ... detik" selama mini-game. Auto Mining tidak diubah.

## v1.4.0: Auto Mining mengikuti radar, bukan timer

- Auto Mining membaca bingkai minimap, huruf N, dan pola halaman langsung, sehingga tetap mengenali posisi dan arah pada mod grafik low-texture dengan radar bulat maupun oval.
- Resolusi selain 1920 x 1080 dinormalisasi sebelum pembacaan layar; koordinat klik dikembalikan ke ukuran jendela asli.
- Rute ke tambang dan peleburan memakai koordinat target serta umpan balik arah radar, bukan durasi detik. `walk_mine_sec` dan `walk_smelter_sec` kini hanya dipakai pada pemutaran dry-run tanpa radar.
- ALT ditekan berkala sambil berjalan ke batu, berhenti saat pemindai terbuka, lalu menyala lagi setelah karakter berbalik 180 derajat, menjauh dari area batu, dan mendekati peleburan.
- ALT tetap ditekan selama beberapa meter terakhir sampai panel peleburan terbuka, karena area yang diterima server lebih lebar daripada titik acuan radar.
- Sesampainya di tembok, kamera diputar kembali menghadap peleburan sebelum ALT di tempat; bila kamera tidak bergerak selama 8 detik, sesi dijeda dengan pesan periksa kalibrasi DX.
- Bila jarak ke tujuan tidak berkurang selama `max_walk_sec` atau radar tidak terbaca, Auto Mining melepas tombol dan menjeda sesi alih-alih mengirim input buta.
- Verifikasi: 817 tes lulus, 5 dilewati; `ruff` bersih; build lokal lolos `verify_build`; uji langsung di mod low-texture 1920 x 1080 menyelesaikan dua siklus tambang, pemindaian, dan peleburan tanpa intervensi. Auto Fishing tidak diubah.

## v1.3.9: Perbaikan Auto Fishing dan Auto Mining

- Auto Fishing mengenali inventaris dari susunan slot dan tombol Gunakan saat nama karakter berbeda dari contoh.
- Auto Fishing mencari label Cacing di slot mana pun. Jika slot terlihat tetapi label tidak terbaca, bot membatalkan siklus kecuali ada koordinat umpan yang sudah diatur.
- Auto Fishing mengurangi penggunaan memori dengan menghindari penyalinan gambar layar tambahan pada setiap frame.
- Auto Mining mengenali panel pemindai dari tombol X merah ketika judul panel sulit terbaca, sehingga panel tidak dibuka ulang.
- Saat mendekati peleburan, Auto Mining menyesuaikan arah berdasarkan radar, melangkah pendek, lalu berhenti sebelum menekan ALT di titik interaksi.
- Saat pesan "Peleburan masih berjalan" muncul di chat, Auto Mining menunggu tanpa mengulang ALT. Setelah peleburan selesai, karakter mundur sebentar sebelum kembali ke tambang.

## v1.3.7: Auto Mining di Runner dan perbaikan alur

- Auto Mining tersedia di Runner dalam mode dry-run, kalibrasi kamera, dan otomatis.
- Kalibrasi dan hotkey tersimpan per profil; F8 memulai atau menjeda sesi, F10 menghentikannya. Log sesi memuat pemeriksaan kamera, perjalanan, pemindaian, dan peleburan.
- Launcher mencegah Auto Mining dan Auto Fishing memakai input game bersamaan.
- Mini-game pemindai tidak lagi menunggu timeout 7 detik saat target tertutup hover hijau; kursor digeser agar target merah terbaca.
- Prompt peleburan membaca kata "Tekan" di kiri dan dorongan W di zona merah dibatalkan bila prompt tidak terbaca, lalu menunggu frame segar.
- Perjalanan ke peleburan memakai koreksi sudut bertahap dekat tembok; koreksi beacon dibatasi 45 px dan menunggu bacaan beacon segar.

Versi v1.0.0 sampai v1.2.0 berstatus beta. Ketiganya dirilis untuk uji terbatas di laptop dan VMware, belum lolos verifikasi manual penuh, dan belum ditandatangani sertifikat code-signing. Hasil uji yang sudah diamati dicatat di [catatan verifikasi rilis](docs/RELEASE_VERIFICATION.md).

## v1.3.5: Perbaikan layar kosong setelah F10 dan Alt+Tab

- Memperbaiki layar kosong setelah F10 lalu Alt+Tab dari GTA:SA:MP. Tampilan kembali normal atau maksimal tanpa kehilangan perubahan konfigurasi yang belum disimpan.
- Hanya jendela utama launcher yang diminimalkan, sekali per sesi Auto Fishing. Logika mancing dan tombol kontrol tetap sama.
- `launcher.log` kini mencatat perubahan status jendela, kegagalan proses WebView2, dan error JavaScript.
- Replay offline Auto Fishing kini membaca JPG dan PNG dengan OpenCV. Aplikasi tidak lagi menyertakan Pillow.

## v1.3.4: Auto Fishing prototype stabil, fokus hub, dan fresh install bersih

- Alur Auto Fishing kembali mengikuti prototype: buka inventaris lewat chat, klik Cacing dan Gunakan, deteksi gigitan, lalu tekan N/Y/ALT; input default memakai VK + scancode.
- Koordinat memakai anchor relatif dan template multi-resolusi untuk 4:3, 16:9, 16:10, dan ultrawide; prompt tetap terbaca dengan widescreen on/off/auto.
- Hub otomatis minimize saat Auto Fishing dimulai dan helper fokus hanya menyentuh jendela game allowlist, sehingga `gta-script-hub.exe` tidak lagi memblokir input ke `gta_sa.exe`.
- Profil, config, log, dan debug runtime dipindah ke `%APPDATA%\gta-script-hub`; fresh install mulai tanpa profil/preset pribadi dan build hanya membundel allowlist data generik.
- Verifikasi: 585 tes lulus, 5 dilewati; `ruff` dan `compileall` bersih; live 1280x1024 dan 1920x1080 masing-masing 2 ikan, 0 gagal final; build `.exe` lolos `verify_build` tanpa artefak pribadi.

## v1.3.3: Auto Fishing prompt lebih akurat dan retry terkendali

- Pembaca prompt `N`/`Y`/`ALT` memakai skala HUD 4:3 dan ambang confidence; crop debug `key_stuck_*.png` disimpan setelah 3 retry tanpa perubahan.
- Retry tombol mini-game dibatasi `key_retry_max` dengan backoff, interval maksimum, dan jeda reset `key_stuck_reset_ms`; parameter baru tersedia di Config Editor.
- Guard fokus mengabaikan proses hub sendiri dan menghentikan input serta timer bot saat jendela game tidak aktif.
- Alur inventaris `Cacing` -> seleksi -> `Gunakan` memakai anchor dari template yang cocok dan verifikasi seleksi lebih konsisten di 4:3.
- Metadata varian template diperbaiki agar skala mendekati 1.0 tidak memicu `IndexError`; ditambah regression test log lapangan, prompt, dan fixture 1280x1024.
- Verifikasi: 494 tes lulus, 5 dilewati; `ruff` dan `compileall` bersih; live 1280x1024 2 ikan, 0 gagal, 47 tekanan; 76/76 prompt offline benar. Live 1024x768 belum diuji.

## v1.3.2: Auto Fishing kembali ke alur macro dan verifikasi inventaris

- State machine Auto Fishing kembali memakai alur `macro-sanandreas`: buka inventaris lewat chat `/i`, klik **Cacing**, klik **Gunakan**, tunggu bar `MEMANCING`, lalu baca prompt mini-game dan tekan tombol `N`/`Y`/`ALT` yang benar-benar terlihat. Alur prioritas v1.3.1 yang lama tidak dipakai lagi.
- Delapan template asli macro dipulihkan di `assets/autofish/`: judul inventaris, label Cacing, tombol Gunakan, bar `MEMANCING`, bar `IKAN MENGGIGIT`, dan tiga tombol mini-game.
- Pencocokan template pada resolusi selain referensi kini menaikkan ROI ke ukuran referensi `1918x1078`, mencoba template asli lebih dulu, lalu memakai template berskala sebagai fallback dengan ambang `0.70`.
- Alur inventaris tidak lagi mengklik koordinat cadangan saat panel masih memuat. Bot menunggu label Cacing terbaca, memverifikasi sel Cacing terpilih dari isi cyan, menunggu `bait_click_delay_ms` setelah seleksi terkonfirmasi, dan memeriksa ulang seleksi sebelum menekan Gunakan. Bila seleksi hilang, Cacing dipilih ulang; retry Gunakan memakai jeda `use_retry_ms` 1500 ms.
- Deteksi kotak chat dibuat independen terhadap resolusi. Deteksi judul inventaris juga diperiksa lebih awal agar panel yang terbuka terlambat tidak dikirimi ulang rangkaian tombol chat.
- Default timing diselaraskan dengan macro: `use_retry_ms` 1500, `key_gap_ms` 110, dan `inv_ready_timeout_ms` 8000. `target_processes` default mencakup `gta_sa.exe` dan `vmware.exe`.
- `app.py` mendapat penjaga `sys.path` untuk Python 3.13.1 non-frozen agar modul lokal tetap terbaca saat source dijalankan langsung.
- Tes otomatis: 422 lulus, 5 dilewati; `ruff` dan `compileall` bersih; smoke test aplikasi dengan direktori data sementara lulus. Verifikasi live 1280x1024 mode penuh melalui source: 2 ikan tertangkap, 44 tekanan tombol, 0 kegagalan, dan siklus ketiga dimulai untuk memastikan recast. Build lokal `gta-script-hub.exe` 1.3.2.0 lolos `verify_build.py`.

## v1.3.1: Auto Fishing memprioritaskan mini-game dan memakai template baru

- Auto Fishing kini memakai prioritas state yang tegas: mini-game aktif (`IKAN MENGGIGIT` atau prompt N/Y/ALT) lebih dulu, lalu fase menunggu ikan (`MEMANCING`), baru kemudian buka tas dan pakai umpan. Perintah `/i`, klik inventaris, dan klik umpan diblokir saat mini-game aktif.
- Prompt mini-game dibaca dari layar dan tombol yang benar-benar terlihat yang ditekan. Chat atau inventaris ditutup lebih dulu sebelum tombol dikirim. Bila prompt tidak terbaca, bot memakai fallback `key_pool` setelah timeout, bukan urutan buta ALT/N/Y.
- Input memakai scan code `SendInput` yang kompatibel DirectInput, dengan hold dan jeda antar tombol yang terukur, retry tombol yang sama, serta log untuk huruf terdeteksi, confidence, metode input, dan alasan skip.
- Template HUD diregenerasi dari rekaman SA-MP 1918x1078 dan diberi fallback skala 0.90. ROI tombol dan bar diperlebar agar prompt `[N]`, `[Y]`, `[ALT]`, `MEMANCING`, dan `IKAN MENGGIGIT` terbaca pada resolusi rekaman.
- Alur buka tas dan pakai umpan dibuat lebih cepat: settle inventaris, jumlah frame siap, jeda klik umpan, dan retry Gunakan diturunkan. `post_fish_enabled` dimatikan secara default karena urutan pasca-mancing buta sudah tidak dipakai.
- Tes baru mencakup prioritas mini-game, penutupan chat/inventaris sebelum input, fallback prompt tidak terbaca, dan replay N/Y/ALT. Hasil otomatis: 415 passed, 5 skipped; replay video menekan N lalu Y tanpa klik dan tanpa kegagalan. Verifikasi manual GTA SA tetap belum dilakukan.

## v1.3.0: Update otomatis publik, Runner per skrip, dan Auto Fishing stabil

### Update otomatis publik dan notifikasi rilis

- Pemeriksaan update kini memakai GitHub Releases publik (`/releases/latest` dan aset rilis) tanpa token atau PAT. UI tidak lagi meminta kredensial GitHub; unduhan installer diverifikasi SHA-256 sebelum dipasang.
- `release.yml` pada tag `v*.*.*` membangkitkan `SHA256SUMS`, `SHA256SUMS.txt`, dan `update-manifest.json` (versi, `required`, `release_notes`, `download_url`, `sha256`, `published_at`) dari changelog, memverifikasinya, lalu mengunggahnya bersama installer dan `build-info.json` ke Release publik.
- Kartu notifikasi sudut kanan bawah memakai palet emerald/slate dengan ikon aplikasi, judul `GTA Script Hub <versi> is available`, tombol tutup, badge rose `Required update`, maksimal 6 poin changelog lalu `... and N more`, catatan bahwa config/profil/log tetap aman, tombol `Update`, `Later`, `Skip this version` (disembunyikan untuk update wajib), progres unduhan, dan status `Installing...`.
- Preferensi update disimpan di `update-preferences.json` pada folder data pengguna: `skipped_version`, `last_check_at`, dan `auto_check`. Versi yang di-skip tetap ditawarkan bila rilis berikutnya bertanda wajib.
- Settings / Build menyediakan **Check for updates** dan sakelar pemeriksaan otomatis (saat startup dan tiap 6 jam). Mode uji `--mock-update` atau environment `GTA_SCRIPT_HUB_MOCK_UPDATE=1` (plus `--mock-update-required` / `GTA_SCRIPT_HUB_MOCK_UPDATE_REQUIRED=1`) menampilkan alur update tanpa mengunduh atau memasang file.
- Tes baru mencakup perbandingan semver termasuk pre-release (`-beta.2`) dan build metadata, verifikasi SHA-256, skip dan update wajib, parsing manifest dan penolakan manifest yang diubah, persistensi preferensi, mode mock, serta alur UI kartu dan Settings.
- Versi v1.0.0, v1.1.0, dan v1.2.0 kini dilabeli beta di changelog dan dokumentasi rilis. Prosedur untuk menandai Release lama sebagai pre-release di GitHub dicatat di [docs/RELEASING.md](docs/RELEASING.md).

### Dashboard modular dan Runner per skrip

- Dashboard kini memakai header status ringkas: indikator kunci sesi **0 / 1 Skrip Aktif (Mode Satu Skrip)**, target `gta_sa.exe`, profil, build, serta banner sesi aktif dengan aksi Buka Runner dan Stop. Panel **Live Console** beserta bar filter, tombol export/clear/expand, dan baris "0 baris | stdout + stderr" dihapus dari tampilan awal Dashboard.
- Grid kartu skrip dirombak: kategori, nama, path `.py`, badge Berhenti/Berjalan/Jeda, ringkasan, jumlah mode, auto-restart per profil, dan aksi Run/Stop/Restart/Detail plus tautan **Buka Runner**. Slot "Tambahkan skrip kamu" tetap menyatu di grid.
- Halaman **Runner** baru per skrip (`#runner/<id>`): pemilih mode, tombol Mulai/Stop/Jeda/Lanjutkan/Ulangi, auto-restart per profil, opsi suara notifikasi, muat ulang config, ringkasan sesi (PID/mode/mulai/retry/exit), dan log khusus skrip tersebut. Backend mendapat operasi `pause`/`resume` berbasis suspend proses (psutil) dengan status `paused`.
- Live Console dipindah ke halaman terpisah dan tetap mempertahankan filter skrip/level, export, clear, expand, serta auto-scroll. Footer Dashboard hanya memuat info ringkas (config, build, jumlah aktif).
- Aksen amber/gold dari prototipe diselaraskan ke palet emerald/slate repo; status Berjalan/Jeda memakai emerald, amber dibatasi untuk favorit. Layout responsif diuji untuk desktop, 1.024×768, dan 1.280×720.
- Tes UI diperbarui (Dashboard tanpa Live Console, kunci satu skrip, pause/resume Runner) dan tes baru `tests/test_script_pause.py` untuk siklus pause/resume proses.

### Auto Fishing stabil di inventory dan input pasca-mancing

- Memperbaiki klik **Cacing** yang terlalu cepat: panel inventaris kini menunggu settle (`inv_settle_ms`) dan beberapa frame stabil (`inv_ready_frames`) sebelum klik, lalu fase `SELECT_WORM`/`VERIFY_WORM` memverifikasi border seleksi dan panel aksi kanan sebelum menekan **Gunakan**. Bila highlight tidak muncul, umpan diklik ulang sampai `worm_select_retries`; bila panel tetap terbuka setelah Gunakan, umpan dipilih ulang dan diklik lagi.
- Memperbaiki input **[ALT] -> [N] -> [Y]** yang sering tidak terbaca: keystroke memakai scan code `SendInput` (kompatibel DirectInput/GTA SA), dengan hold (`post_fish_hold_ms`) dan jeda (`post_fish_gap_ms`) yang dapat diatur, deteksi prompt sebelum mengirim, verifikasi perubahan prompt setelah tiap tombol, dan retry sampai `post_fish_attempts`. Urutan dilewati bila prompt tidak ada.
- State machine eksplisit diperluas: `WAIT_INV_READY`, `VERIFY_WORM`, `VERIFY_USE`, `POST_FISH_ALT/N/Y`, dan `VERIFY_RESET`, lengkap dengan timeout fase, toleransi kehilangan fokus jendela, dan diagnostik transisi JSON.
- Skala template HUD kini seragam mengikuti tinggi layar dengan kandidat rentang horizontal untuk widescreen, sehingga 1024x768, 1280x720, 1366x768, 1600x900, 1920x1080, dan ultrawide memakai template yang tidak gepeng. ROI punya kandidat per bucket aspek dan band prompt baru.
- DPI awareness Per-Monitor V2 aktif sejak modul input diimpor (bukan hanya saat loop berjalan), dan ukuran client window dibaca ulang tiap tick.
- Config Editor / `data/autofish-config.json` mendapat field baru: `input_mode` (`scan`/`vk`), `post_fish_enabled`, serta parameter timing settle, hold, gap, retry, dan verifikasi.
- Tes baru: `tests/autofish/test_coordinates.py` (konversi koordinat termasuk 1024x768, ROI per aspek, scan code ALT, urutan tombol) dan `tests/autofish/test_inventory_flow.py` (settle, verifikasi seleksi, retry Gunakan, urutan ALT/N/Y). Panduan dan checklist diperbarui di `docs/RESOLUTION_COMPATIBILITY.md`.

## v1.2.0 (beta): Auto Fishing kompatibel resolusi dan widescreen

- Auto Fishing tidak lagi bergantung pada satu resolusi atau DPI: DPI awareness per-monitor-v2, klik dinormalisasi ke virtual desktop, geometri relatif, deteksi struktur inventaris dan tombol, serta profil kalibrasi per resolusi/aspect ratio/mode widescreen dengan fallback berlapis.
- Kalibrasi baru melalui `scripts/auto_fish.py --calibrate [--widescreen auto|on|off]`; profil disimpan di `calibration_profiles` dan overlay debug PNG dapat ditulis untuk pemeriksaan.
- Bot memakai state machine eksplisit dengan retry, timeout, verifikasi aksi, dan fail-safe. Target proses default mencakup `gta_sa.exe` dan `vmware.exe` agar dapat bekerja saat jendela VMware host berada di depan.
- Pacing adaptif (`adaptive_pacing`), overlay debug (`debug_overlay`), mode `widescreen`, target proses, dan profil kalibrasi dapat diatur melalui Config Editor; validasi form dan JSON diperbarui.
- Panduan kompatibilitas dan checklist uji manual tersedia di `docs/RESOLUTION_COMPATIBILITY.md`.
- Installer Windows `GTA-Script-Hub-Setup-1.2.0.exe` dan aset rilis tetap memerlukan WebView2 (bootstrapper memerlukan internet bila runtime belum tersedia), belum ditandatangani sertifikat code-signing, dan dapat memunculkan peringatan SmartScreen. Data pengguna tetap disimpan di `%APPDATA%\gta-script-hub`. Pengujian manual di laptop pengguna dan VMware nyata belum dinyatakan lulus; checklist tersedia di `docs/RESOLUTION_COMPATIBILITY.md` dan `docs/CLIENT_TESTING.md`.

## v1.1.0 (beta): Command Hub dan rilis publik

- Identitas Command Hub baru: logo dan ikon aplikasi untuk UI, executable, dan installer, serta sapaan sidebar `COMMAND HUB / SAMP`.
- Sakelar Auto-restart per skrip di Dashboard yang disimpan per profil (`script_auto_restart`) dan divalidasi di backend/frontend. Nilai default tetap diatur di Config Editor; perubahan berlaku pada Run/Restart berikutnya, sedangkan Stop manual dan selesai normal tidak memicu retry.
- Metadata PE dan installer dilengkapi (CompanyName, ProductName, versi, copyright, original filename). `tools/version_info.txt` dibangkitkan dari `APP_VERSION` dan diperiksa `tools/verify_build.py`.
- Hook code-signing opsional melalui `signtool.exe` di `build.bat`, `tools/build_installer.ps1`, dan workflow rilis (secret `SIGN_CERT_PFX_B64`, `SIGN_CERT_PFX_PASSWORD`). Tanpa sertifikat, artefak tetap dibangun unsigned dan workflow memberi peringatan SmartScreen.
- `build-info.json` dan `SHA256SUMS` diterbitkan bersama installer dan divalidasi terhadap artefak; `pip-audit` ditambahkan ke CI.
- Repository kini publik. Installer dan aset rilis dapat diunduh tanpa login GitHub. Updater dalam aplikasi tetap memakai fine-grained GitHub PAT dengan izin **Contents: Read-only** yang dihubungkan sekali di Settings dan disimpan dengan Windows DPAPI.
- Build belum ditandatangani sertifikat code-signing. Pengujian di laptop pengguna, upgrade lintas versi, dan jalur signing dengan sertifikat nyata belum diuji.

## v1.0.0 (beta): Rilis awal

Installer Windows pertama untuk uji di laptop dan komputer client. Hasil pengujian laptop dicatat terpisah.

- Launcher desktop Windows untuk menjalankan, menghentikan, dan memantau skrip melalui dashboard dan console.
- Profil lokal, preset terpisah, favorit, impor skrip tepercaya, serta penyimpanan data di `%APPDATA%\gta-script-hub`.
- Auto Fishing bawaan dengan selftest tanpa input keyboard/mouse ke game. Mode game mensyaratkan jendela GTA target berada di depan.
- Installer per pengguna untuk Windows 10/11 x64 tanpa pemasangan Python di laptop pengguna; WebView2 Runtime diperlukan. Bootstrapper Microsoft memerlukan internet bila runtime belum ada.
- Panduan pengujian laptop, pelaporan bug tanpa log pribadi, dan prosedur rilis dengan pemeriksaan SHA-256.

Pembaruan privat mencakup pemeriksaan saat startup/setiap enam jam dan manual, kartu di sudut dengan detail rilis, unduhan/progres, serta konfirmasi instalasi. Instalasi menunggu config tersimpan, menghentikan worker, dan menutup aplikasi sebelum setup berjalan; aplikasi terbuka kembali setelah pemasangan selesai. Skrip bawaan baru disinkronkan saat startup tanpa menimpa skrip custom. Alur laptop dan upgrade lintas versi belum dinyatakan lulus.

Repository serta rilis tetap privat. Pengguna menghubungkan akun sekali melalui **Hubungkan GitHub** dengan fine-grained PAT, hanya repository `LukizCookiez/gta-script-hub`, izin **Contents: Read-only**. Token pada kolom password disimpan memakai Windows DPAPI untuk pengguna yang sedang masuk; login browser saja tidak cukup untuk updater. Token tidak dibundel atau dibagikan lewat chat/log.

Build awal belum code-signed. Keberhasilan build atau selftest tidak membuktikan kompatibilitas seluruh laptop, alur update lintas versi, atau keberhasilan pada server GTA nyata. Isi hasil aktual menggunakan [panduan pengujian laptop](https://github.com/LukizCookiez/gta-script-hub/blob/main/docs/CLIENT_TESTING.md); bukti pengujian tersedia di [catatan verifikasi rilis](https://github.com/LukizCookiez/gta-script-hub/blob/main/docs/RELEASE_VERIFICATION.md).
