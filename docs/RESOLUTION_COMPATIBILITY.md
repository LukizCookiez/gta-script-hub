# Kompatibilitas Resolusi Auto Fishing

Dokumen ini menjelaskan cara kerja Auto Fishing setelah refactor agar tidak
bergantung pada satu resolusi, DPI, atau mode layar, serta checklist uji manual
di Windows/VMware.

## Ringkasan perubahan

- **DPI awareness di awal**: engine memanggil `SetProcessDpiAwarenessContext`
  (Per-Monitor V2), lalu fallback ke Per-Monitor dan System DPI. Klik memakai
  koordinat piksel fisik area client dan dinormalisasi ke seluruh virtual
  desktop (`MOUSEEVENTF_VIRTUALDESK`).
- **Ukuran client dinamis**: ukuran frame `W x H` dibaca tiap tick. Jika ukuran
  berubah (window resize, resolusi beda, DPI beda), `Bot.prepare()` dihitung
  ulang otomatis.
- **Koordinat relatif + anchor struktural**:
  - ROI mini-game, judul, umpan, dan tombol memakai fraksi lebar/tinggi.
  - Grid inventaris dan empat tombol aksi dideteksi dari struktur gambar
    (`detect_inventory_layout`), bukan posisi absolut.
  - Label umpan dicocokkan per sel dengan template multi-skala relatif ukuran
    sel; tombol Gunakan diambil dari pusat tombol kedua hasil deteksi struktur.
- **Profil kalibrasi**: setiap kombinasi `lebar x tinggi | bucket aspek | ws-on/off`
  disimpan di `calibration_profiles` pada config. Bucket aspek: `4:3`, `16:10`,
  `16:9`, `ultrawide`. Profil berisi titik relatif `bait`, `use`, kotak
  `grid`, dan `buttons` (bila terdeteksi).
- **Mode layar lebar**: pengaturan `widescreen` bernilai `auto`, `on`, atau
  `off`. Saat `on`/`off`, profil dengan status tersebut diutamakan. Saat
  `auto`, profil yang cocok untuk resolusi dan bucket aspek dipakai.
- **Fallback berlapis**:
  1. anchor struktural (grid/tombol),
  2. profil kalibrasi untuk resolusi tersebut,
  3. pencocokan template label/tombol,
  4. koordinat cadangan relatif (`bait_cell` / `use_button`).
- **State machine eksplisit**:
  `IDLE -> OPEN_INV -> LOCATE_ITEM -> CLICK_USE -> CONFIRM_ACTION -> WAIT_BITE -> BITE -> RECAST`.
  Nama lama (`OPENING`, `INVENTORY`, `PENDING`, `CASTING`, `COOLDOWN`) tetap
  tersedia sebagai alias agar kode lama dan tes tetap berjalan.
- **Retry, timeout, verifikasi, fail-safe**:
  - buka inventaris diulang sampai `open_attempts`, chat box dibersihkan dengan
    `ESC` bila masih terbuka;
  - klik Gunakan diverifikasi dengan menunggu panel tertutup; bila belum,
    klik ulang sampai 2 kali lalu siklus dianggap gagal;
  - timeout mini-game diperpanjang mengikuti `latency_scale` dari pacing;
  - setelah `max_failed_cycles` bot berhenti dengan status gagal, bukan
    mengirim input buta tanpa akhir.
- **Pacing adaptif**: `AdaptivePacer` menargetkan `target_fps` (30) dan
  menurunkan laju hingga `min_fps` (10) saat proses lambat, serta memperpanjang
  skala timeout visual 1.0–2.5. Dapat dimatikan lewat `adaptive_pacing=false`.
- **Target proses**: default `["gta_sa.exe", "vmware.exe"]` sehingga bot tetap
  bekerja saat jendela VMware host berada di depan. Untuk VMware, jendela VM
  harus menampilkan area client game tanpa toolbar/letterbox yang mengubah
  geometri; kalibrasi ulang bila ukuran jendela VM berubah.
- **Overlay debug**: PNG beranotasi (ROI, grid, nomor sel, tombol, titik
  umpan/Gunakan, fase) ditulis ke `data/debug/autofish` (dapat diubah lewat
  `GTA_HUB_DEBUG_DIR`). Aktifkan lewat `debug_overlay=true` di Config Editor
  atau environment `GTA_HUB_DEBUG_OVERLAY=1`. Saat live, overlay dibatasi satu
  per detik; saat replay, satu per perubahan fase.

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
4. Jalankan mode **Tes umpan**: bot membuka chat/inventaris, mengklik Cacing,
   mengklik Gunakan, panel tertutup, dan selesai tanpa input liar.
5. Jalankan mode **Mini-game saja** dan **Lengkap**: pastikan urutan state di
   log masuk akal, tombol mini-game ditekan saat `[ KEY ]` muncul, tidak ada
   `error tick:` berulang, dan stop lewat F8/F10 atau tombol Stop berfungsi.
6. Saat `debug_overlay` aktif, cek PNG terbaru di folder debug: grid, tombol,
   titik, dan fase sesuai frame.
7. Untuk VMware, ulangi setelah mengganti ukuran jendela VM (resize/fullscreen)
   dan pastikan `Bot.prepare` mengikuti ukuran frame baru (profil baru atau
   fallback struktural tetap bekerja).

## Uji otomatis

```powershell
.venv\Scripts\python.exe -m pytest tests/autofish -q
.venv\Scripts\python.exe -m pytest tests/autofish/test_resolution.py -q
```

`test_resolution.py` mencakup geometri relatif, pacing adaptif, normalisasi
klik virtual desktop, deteksi struktur sintetis pada 7 resolusi, pembuatan
profil + overlay untuk setiap resolusi x widescreen, validasi/penggabungan
profil, serta pemakaian profil dan tombol struktural oleh `Bot`.
