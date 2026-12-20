# Kompatibilitas Resolusi Auto Fishing

Dokumen ini menjelaskan cara kerja Auto Fishing setelah refactor agar tidak
bergantung pada satu resolusi, DPI, atau mode layar, serta checklist uji manual
di Windows/VMware.

## Akar masalah yang diperbaiki

1. **Klik "Cacing" terlalu cepat.** Dulu bot mengklik sel umpan pada tick
   pertama saat panel inventaris terdeteksi. Panel SA-MP masih dalam proses
   render (grid, border seleksi, dan panel aksi kanan belum selesai digambar),
   sehingga klik jatuh sebelum item benar-benar bisa dipilih. Sekarang ada fase
   `WAIT_INV_READY` (settle + beberapa frame stabil), lalu `SELECT_WORM` dan
   `VERIFY_WORM` memastikan border seleksi/panel aksi muncul sebelum lanjut.
2. **ALT/N/Y tidak terbaca setelah memancing.** Penyebab gabungan:
   - keystroke dikirim sebagai virtual key singkat (~55 ms) tanpa
     `KEYEVENTF_SCANCODE`, sehingga banyak game DirectInput/GTA SA mengabaikan
     atau melewatkannya;
   - tidak ada jeda antar tombol, sehingga ALT masih "tertahan" saat N/Y dikirim;
   - urutan dikirim tanpa memastikan prompt pasca-mancing benar-benar muncul,
     dan tanpa retry bila prompt belum berubah/tertutup.

   Sekarang input memakai scan code, hold dan gap dapat diatur, dan tiap tombol
   diverifikasi lewat perubahan prompt sebelum lanjut, dengan retry terbatas.

## Ringkasan perubahan

- **DPI awareness di awal proses**: `autofish.winput` mengaktifkan
  `SetProcessDpiAwarenessContext` (Per-Monitor V2) saat modul diimpor, dengan
  fallback Per-Monitor dan System DPI. Klik memakai koordinat piksel fisik area
  client dan dinormalisasi ke seluruh virtual desktop
  (`MOUSEEVENTF_VIRTUALDESK`).
- **Ukuran client dinamis**: ukuran frame `W x H` dibaca tiap tick dari area
  client window game (bukan resolusi monitor). Jika ukuran berubah (resize,
  resolusi beda, DPI beda), `Bot.prepare()` dihitung ulang dan metrik client
  dicatat ke log.
- **Koordinat relatif + anchor struktural**:
  - Semua ROI (bar, prompt tombol mini-game, judul inventaris, umpan, tombol,
    band prompt pasca-mancing) disimpan sebagai fraksi 0..1 dan dikonversi ke
    piksel client saat dipakai. Tiap elemen punya beberapa kandidat ROI yang
    diurutkan sesuai bucket aspek (`4:3`, `16:10`, `16:9`, `ultrawide`).
  - Grid inventaris dan empat tombol aksi dideteksi dari struktur gambar
    (`detect_inventory_layout`), bukan posisi absolut.
  - Label umpan dicocokkan per sel dengan template multi-skala; tombol Gunakan
    diambil dari pusat tombol hasil deteksi struktur.
- **Skala template mengikuti tinggi**: `uniform_scale = tinggi / 1078` (HUD GTA
  SA tidak direntangkan vertikal). Untuk teks buatan server saat widescreen,
  kandidat skala horizontal tambahan disertakan (`hud_scales`), sehingga
  pencocokan tetap bekerja di 4:3, 16:9, dan ultrawide tanpa template gepeng.
- **Profil kalibrasi**: setiap kombinasi `lebar x tinggi | bucket aspek | ws-on/off`
  disimpan di `calibration_profiles` pada config. Profil berisi titik relatif
  `bait`, `use`, kotak `grid`, dan `buttons` (bila terdeteksi). Profil lama
  tetap kompatibel; entri baru digabung tanpa menghapus yang lain.
- **Mode layar lebar**: pengaturan `widescreen` bernilai `auto`, `on`, atau
  `off`. Saat `on`/`off`, profil dengan status tersebut diutamakan. Saat
  `auto`, profil yang cocok untuk resolusi dan bucket aspek dipakai, dan
  kandidat skala horizontal widescreen ikut diuji.
- **Fallback berlapis**:
  1. anchor struktural (grid/tombol),
  2. profil kalibrasi untuk resolusi tersebut,
  3. pencocokan template label/tombol (multi-skala),
  4. koordinat cadangan relatif (`bait_cell` / `use_button`).
- **Input keyboard**:
  - mode default `input_mode="scan"`: `SendInput` dengan `KEYEVENTF_SCANCODE`
    (ALT scan `0x38`, extended flag otomatis untuk tombol navigasi);
  - `input_mode="vk"` mempertahankan perilaku lama (virtual key + scan) sebagai
    fallback;
  - hold per tombol (`post_fish_hold_ms`, default 90 ms) dan jeda antar tombol
    (`post_fish_gap_ms`, default 260 ms) dapat diatur dari Config Editor.
- **State machine eksplisit**:
  `IDLE -> OPEN_INV -> WAIT_INV_READY -> SELECT_WORM -> VERIFY_WORM ->
  CLICK_USE -> VERIFY_USE -> WAIT_BITE -> BITE -> POST_FISH_ALT ->
  POST_FISH_N -> POST_FISH_Y -> VERIFY_RESET -> RECAST`.
  Nama lama (`OPENING`, `INVENTORY`, `LOCATE_ITEM`, `CONFIRM_ACTION`,
  `PENDING`, `CASTING`, `COOLDOWN`) tetap tersedia sebagai alias.
- **Verifikasi seleksi umpan**: `VERIFY_WORM` mendeteksi sel dengan border
  terang (cincin border vs isi sel) dan panel aksi kanan. Bila visual tidak
  tersedia (mis. panel hanya terdeteksi lewat judul), bot menunggu
  `worm_verify_timeout_ms` lalu lanjut; bila highlight terlihat di sel lain,
  bot mengklik ulang umpan sampai `worm_select_retries`.
- **Verifikasi Gunakan**: panel harus tertutup atau bar MEMANCING muncul. Bila
  belum, bot memilih ulang umpan lalu mengklik Gunakan lagi sampai
  `use_retry_ms`/`worm_select_retries` habis, baru siklus dinyatakan gagal.
- **Prompt pasca-mancing**: urutan ALT -> N -> Y hanya dikirim bila prompt
  terdeteksi (template tombol atau tinta teks pada band prompt). Setelah tiap
  tombol, prompt harus berubah/tertutup; bila belum, tombol diulang sampai
  `post_fish_attempts`, lalu lanjut. Bila tidak ada prompt sama sekali, urutan
  dilewati dan bot langsung ke `VERIFY_RESET`.
- **Retry, timeout, fail-safe**:
  - buka inventaris diulang sampai `open_attempts`, chat box dibersihkan dengan
    `ESC` bila masih terbuka;
  - timeout mini-game dan verifikasi diperpanjang mengikuti `latency_scale` dari
    pacing;
  - `phase_stuck_timeout_ms` mencegah fase macet selamanya;
  - saat fokus jendela hilang, bot menunggu `window_grace_ms` sebelum
    melanjutkan; jika jendela hilang/macet lebih lama, siklus digagalkan dengan
    aman;
  - setelah `max_failed_cycles` bot berhenti dengan status gagal, bukan
    mengirim input buta tanpa akhir.
- **Pacing adaptif**: `AdaptivePacer` menargetkan `target_fps` (30) dan
  menurunkan laju hingga `min_fps` (10) saat proses lambat (VMware/RDP), serta
  memperpanjang skala timeout visual 1.0–2.5. Dapat dimatikan lewat
  `adaptive_pacing=false`.
- **Target proses**: default `["gta_sa.exe", "vmware.exe"]` sehingga bot tetap
  bekerja saat jendela VMware host berada di depan. Untuk VMware, jendela VM
  harus menampilkan area client game tanpa toolbar/letterbox yang mengubah
  geometri; kalibrasi ulang bila ukuran jendela VM berubah.
- **Diagnostik**: overlay PNG beranotasi (ROI, grid, nomor sel, tombol, titik
  umpan/Gunakan, fase) ditulis ke `data/debug/autofish` (dapat diubah lewat
  `GTA_HUB_DEBUG_DIR`). Saat overlay aktif, transisi state + hasil eksekusi
  ALT/N/Y juga disimpan sebagai JSON
  (`autofish-transitions-*.json`) di folder yang sama.

## Parameter tuning utama

| Kunci | Default | Fungsi |
| --- | --- | --- |
| `key_hold_ms` | 80 | Lama tahan tombol chat/mini-game |
| `key_gap_ms` | 120 | Jeda umum antar tombol |
| `mouse_move_settle_ms` | 60 | Jeda setelah gerak kursor sebelum klik |
| `inv_settle_ms` | 420 | Settle setelah panel inventaris terdeteksi |
| `inv_ready_frames` | 2 | Frame stabil tambahan sebelum klik umpan |
| `worm_verify_timeout_ms` | 700 | Batas tunggu border seleksi |
| `worm_select_retries` | 2 | Retry klik umpan / pilih ulang |
| `worm_click_hold_ms` | 70 | Lama tahan klik kiri saat pilih umpan |
| `use_verify_timeout_ms` | 1200 | Batas tunggu panel tertutup setelah Gunakan |
| `phase_stuck_timeout_ms` | 6000 | Batas fase macet sebelum gagal aman |
| `window_grace_ms` | 500 | Toleransi kehilangan fokus jendela |
| `post_fish_enabled` | `true` | Aktifkan urutan ALT/N/Y |
| `post_fish_settle_ms` | 260 | Jeda sebelum tombol pertama |
| `post_fish_hold_ms` | 90 | Lama tahan tiap tombol post-fishing |
| `post_fish_gap_ms` | 260 | Jeda ALT -> N -> Y |
| `post_fish_verify_ms` | 450 | Batas tunggu prompt berubah |
| `post_fish_attempts` | 2 | Retry per tombol bila prompt belum berubah |
| `post_fish_timeout_ms` | 2500 | Batas tunggu prompt muncul |
| `reset_stable_ms` | 350 | Layar harus bersih sebelum recast |
| `input_mode` | `scan` | `scan` (DirectInput-safe) atau `vk` (lama) |

Jika game berjalan di VMware/RDP yang lambat, naikkan `inv_settle_ms`,
`worm_verify_timeout_ms`, dan `post_fish_verify_ms`; `adaptive_pacing` sudah
memperpanjang timeout secara otomatis lewat `latency_scale`.

## Kalibrasi

1. Buka GTA SA dan buka inventaris sehingga label **Cacing** dan tombol
   **Gunakan** terlihat.
2. Pastikan jendela game (atau jendela VMware yang menampilkan game) berada di
   depan.
3. Jalankan dari root repo:

   ```powershell
   .venv\Scripts\python.exe scripts\auto_fish.py --config data\config.json --calibrate --widescreen off
   ```

   Ganti `--widescreen off` menjadi `--widescreen on` bila setting widescreen
   game aktif, atau hilangkan untuk mengikuti nilai `widescreen` di config.
4. Periksa log: profil yang dibuat, titik umpan/Gunakan, dan lokasi overlay PNG
   di folder debug. Pastikan tanda **bait** berada di sel Cacing dan tanda
   **use** berada di tombol Gunakan, serta kotak grid/tombol pas.
5. Ulangi untuk setiap resolusi/mode layar yang dipakai. Profil digabungkan ke
   `calibration_profiles` tanpa menghapus profil lain. Jika config yang
   diberikan adalah config penuh launcher, profil ditulis di
   `autofish.calibration_profiles`.

Profil juga dapat diperiksa lewat Config Editor (field **Profil kalibrasi
(JSON)** di bagian Auto Fishing).

## Checklist uji manual

Jalankan untuk setiap kombinasi yang relevan:

- Resolusi: `1024x768`, `1280x720`, `1366x768`, `1600x900`, `1920x1080`,
  ultrawide `2560x1080` (atau rasio 21:9 lain), dan satu ukuran jendela non-16:9
  seperti `800x600`.
- DPI Windows: 100%, 125%, 150% (minimal dua nilai; pastikan klik tepat sasaran
  dan tidak bergeser).
- Widescreen game: `off` dan `on`.
- Lingkungan: native `gta_sa.exe` dan VMware host (`vmware.exe` di depan).

Langkah per kombinasi:

1. Pastikan `target_processes` mencakup proses jendela yang aktif
   (`gta_sa.exe`, `vmware.exe`, atau proses lain).
2. Buka inventaris, jalankan `--calibrate` (bila resolusi/widescreen belum ada
   profilnya), lalu cek overlay PNG.
3. Jalankan **Selftest tanpa input game** dari kartu; pastikan tidak ada error
   template/config.
4. Jalankan mode **Tes umpan**: bot membuka chat/inventaris, menunggu panel
   stabil, mengklik Cacing sampai border seleksi terlihat, lalu mengklik
   Gunakan sampai panel tertutup.
5. Jalankan mode **Mini-game saja** dan **Lengkap**, terutama di `1024x768`:
   - setelah mini-game selesai, prompt server muncul;
   - log menunjukkan `Kirim [ALT]`, `Kirim [N]`, `Kirim [Y]` berurutan;
   - prompt benar-benar tertutup sebelum bot recast;
   - bila prompt belum berubah, log menunjukkan retry tombol yang sama.
6. Pastikan tidak ada `error tick:` berulang dan stop lewat F8/F10 atau tombol
   Stop berfungsi.
7. Saat `debug_overlay` aktif, cek PNG terbaru dan JSON transisi di folder
   debug: grid, tombol, titik, fase, serta daftar `post_done` = `ALT, N, Y`.
8. Untuk VMware, ulangi setelah mengganti ukuran jendela VM (resize/fullscreen)
   dan pastikan `Bot.prepare` mengikuti ukuran frame baru (profil baru atau
   fallback struktural tetap bekerja).

## Uji otomatis

```powershell
.venv\Scripts\python.exe -m pytest tests/autofish -q
```

- `test_resolution.py`: geometri relatif, pacing adaptif, normalisasi klik
  virtual desktop, deteksi struktur sintetis pada 7 resolusi, pembuatan profil +
  overlay untuk setiap resolusi x widescreen, validasi/penggabungan profil,
  serta pemakaian profil dan tombol struktural oleh `Bot`.
- `test_coordinates.py`: konversi koordinat relatif/piksel (termasuk
  `1024x768`), urutan kandidat ROI per bucket aspek, skala HUD seragam per
  tinggi + kandidat widescreen, profil kalibrasi bolak-balik, offset klik
  terhadap origin client, serta scan code ALT/N dan urutan `press_sequence`.
- `test_inventory_flow.py`: settle sebelum klik umpan, verifikasi highlight +
  panel aksi, retry seleksi, retry Gunakan, dan urutan ALT/N/Y yang digerbangi
  prompt dengan retry.
