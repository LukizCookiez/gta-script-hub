# Auto Mining (menambang)

## Rancangan dan bahan kalibrasi

Mulai di depan tembok peleburan, dengan kamera menghadap tembok dan prompt ALT terlihat. Sensitivitas mouse dan posisi awal menentukan apakah belokan mengarah ke gundukan di bawah ZIP; navigasi memakai koordinat di radar, bukan durasi detik.

| File | Tanggung jawab |
| --- | --- |
| `scripts/auto_mine.py`, `automine/hub.py` | Argumen worker, sinyal siap/berhenti, log, dry-run dan pemutaran video lokal. |
| `automine/config.py`, `automine/config.example.json` | Baca snapshot JSON, validasi hotkey, kalibrasi, batas waktu, dan retry. |
| `automine/vision.py` | Skor template, deteksi lingkaran dan beacon, sampel gerakan latar. |
| `automine/engine.py` | Transisi state berdasarkan koordinat radar dan pengamatan. Keluaran per frame: tahan/lepas W, geser mouse, ALT, atau klik. |
| `automine/radar.py` | Deteksi bingkai minimap (bulat/oval), arah utara, dan posisi relatif terhadap peta tambang. |
| `automine/windows.py` | Capture area client GTA, cek fokus, kirim input, lepas tombol dan tutup sumber. |
| `launcher/mining.py` | Entri lokal `automine`, pengaturan per profil dan izin input untuk satu sesi. |
| `assets/automine/`, `tests/automine/` | Template terpisah dan pengujian tanpa mengendalikan game. |

Snapshot memakai `target_process` di tingkat teratas dan objek `automine` tersendiri. Lihat [config.example.json](config.example.json) untuk semua nilai awal. Ukur `dx_per_degree` langsung karena perpindahan mouse fisik tidak terekam di video. Runner memakai nilai bawaan untuk opsi yang tidak ada di dialog. Untuk mengubah opsi lanjutan, gunakan salinan konfigurasi worker mandiri. Menambahkan kunci asing ke `automine.json` profil akan membuat launcher menolak preset.

### PNG yang perlu diambil jika UI berbeda

Gunakan screenshot PNG **area client pada resolusi main**, tanpa resize. Potong rapat dengan sedikit tepi, tanpa kursor atau nama pemain. Contoh di bawah diukur pada `Screen Recording 2026-12-23 015445.mp4`, 1918 × 1078, 30 fps. Format kotak: **x, y, lebar, tinggi** dalam piksel dari kiri atas, khusus frame referensi. Pencarian saat berjalan menggunakan area relatif terhadap client.

| PNG di `assets/automine/` | Isi | Waktu | Kotak referensi |
| --- | --- | --- | --- |
| `prompt_mine.png` | Tekan ALT Untuk Menambang | 00:12 | 821, 592, 212, 19 |
| `prompt_smelt.png` | Tekan ALT Untuk Meleburkan Batu | 00:06 | 811, 659, 247, 18 |
| `scanner.png` | Judul PEMINDAI GEOLOGIS, tanpa bilah progres | 00:54 | 801, 304, 318, 23 |
| `close.png` | Tombol merah dan X putih utuh | 00:54 | 1199, 293, 63, 44 |
| `smelter.png` | Judul SISTEM PELEBURAN yang tetap saat memuat dan memproses | 01:18 | 804, 304, 312, 23 |
| `rock.png` | Bagian bawah ikon item dan kata Batu, tanpa jumlah | 00:30 | 1011, 833, 83, 93 |
| `success.png` | Batuan berhasil didapatkan! tanpa awalan chat | 00:30 | 98, 189, 225, 21 |
| `radar.png` | Radar di tembok peleburan, huruf N di atas; dipakai mode otomatis | Tangkapan langsung 1920 × 1080 | 72, 822, 200, 200 |

Simpan tujuh PNG antarmuka dan `radar.png` dalam satu folder. Popup Batu bersifat sementara. Chat sukses bisa bertahan beberapa putaran, sehingga hanya pertambahan jumlah baris yang menjadi bukti baru. Jika ada indikator khusus batu yang terus tampil setelah popup hilang, ambil juga screenshot penuh saat membawa batu dan sesudah melebur untuk membandingkannya. Rekaman ini belum menunjukkan indikator permanen yang unik.

Target memakai warna dan bentuk, tanpa PNG. Beacon merah hanya dipakai pemutaran dry-run lama tanpa radar. Pada 01:39,7 pusat target berada di sekitar y=680 (63% tinggi layar), jadi batas bawah ROI perlu mencapai 66%. Tombol X berada di sekitar y=29%. Area klik target selalu dibatasi di bawah header. Hanya pemulihan timeout yang boleh mengklik X setelah judul dan tombol terdeteksi bersamaan.

### Alur

1. Setelah F8 dan stabilisasi fokus, `CHECK_INITIAL_ROCK` menunggu panel atau prompt peleburan. Jika perlu, lebur batu lebih dulu. `VERIFY_UNSTUCK` menguji rotasi kamera sebelum berangkat.
2. `TURN_TO_MINE` → `WALK_TO_MINE` → `START_MINING`: putar kamera sampai arah radar menuju gundukan, lalu jalan sambil menekan ALT berkala. W dilepas saat pemindai terbuka.
3. `MINIGAME_LOOP` → `CONFIRM_ROCK`: cari satu lingkaran merah solid, tunggu pergantian target, periksa hilangnya panel dan hasil. Jika macet, tutup lewat X yang terverifikasi dan tunggu panel hilang sebelum ALT lagi.
4. `TURN_TO_SMELTER` → `WALK_TO_SMELTER`: berbalik menjauhi gundukan sambil tetap di luar zona batu, ikuti arah radar kembali ke tembok, lalu berhenti di titik peleburan. ALT berkala baru aktif lagi setelah karakter keluar dari area batu dan terus ditekan selama beberapa meter terakhir sampai panel peleburan terbuka, karena area yang diterima server lebih lebar dari titik acuan radar. Sesampainya di tembok, kamera diputar kembali menghadap peleburan sampai prompt ALT terbaca sebelum ALT ditekan.
5. `START_SMELTING` → `WAIT_SMELTING` → `VERIFY_UNSTUCK`: bila panel belum muncul, `NUDGE_SMELT` maju sedikit sebelum mengulang ALT. Tunggu panel hilang stabil lalu uji rotasi. Pesan **Anda tidak membawa batu.** menghentikan retry ALT dan memicu pemeriksaan kamera. Pesan ini tidak membuktikan hadiah diterima, sehingga penghitung siklus tidak bertambah. Bila kamera tidak bergerak saat diarahkan ke tembok, sesi dijeda dengan pesan periksa kalibrasi DX.

Uang HUD, banner promosi, rompi, helm, dan bentuk karakter tidak dipakai sebagai bukti hasil.

## Launcher lokal

Auto Mining tersedia di kode lokal. Installer v1.3.5 yang sudah terbit belum memuatnya. Tutup launcher lain, lalu jalankan dari root repo di PowerShell:

```powershell
.\.venv\Scripts\python.exe -B app.py
```

1. Pilih profil lokal. Periksa **Config Editor → Target process** (biasanya `gta_sa.exe`). Hentikan sesi Auto Fishing yang memakai hotkey game sebelum membuka sesi Auto Mining.
2. **Dashboard → Auto Mining → Dry-run** memulai sesi tanpa input. Tombol restart di kartu juga selalu memilih dry-run. Buka **Runner** lewat ikon terminal untuk memilih mode dan melihat log. Di GTA, tekan **F8** di depan prompt peleburan. Saat dry-run, lakukan gerakan, ALT, dan klik sendiri. Tekan **F10** untuk mengakhiri sesi.
3. Di Runner pilih **Kalibrasi · geser kamera → Mulai**. Setelah log siap, fokuskan GTA. Tekan dan lepas **F8** per langkah sampai kamera berputar **180° ke kanan** dari tembok menuju koridor. Setiap tekanan menggeser mouse sebesar `calibration_dx` (awal `20`). Jika arah terbalik, keluar dengan **F10**, ganti langkah menjadi `-20` di **Kalibrasi & hotkey**, kembalikan kamera ke posisi awal, lalu ulangi dari sesi baru.
4. Tekan **F10**. Salin `dx_per_degree` terakhir dari log, termasuk tandanya, ke **Kalibrasi & hotkey → DX per derajat** dan simpan. Sesuaikan waktu jalan, hotkey, ambang deteksi, atau opsi PNG debug bila perlu. Mode dan pengaturan Auto Mining terkunci selama sesi berjalan. Tombol **Ulangi** di Runner memakai mode sesi aktif.
5. Kembali ke tembok. Pilih **Otomatis · input game → Mulai** di Runner. **Mulai** menyiapkan sesi. Fokuskan GTA dan tekan **F8** saat teks **Tekan ALT Untuk Meleburkan Batu** terlihat. Pastikan jalan di sepanjang tembok bebas dari pemain lain. Untuk jeda gunakan **F8** agar W dilepas. Kembali ke posisi awal sebelum melanjutkan. **Stop** atau **F10** mengakhiri sesi. Perubahan sensitivitas mouse atau game memerlukan kalibrasi ulang.

Launcher menyimpan pengaturan di `profiles/<id>/automine.json` dalam folder data (`%APPDATA%\gta-script-hub` secara default). Berkas ini hanya berisi nilai pengaturan yang ada di dialog. Mode input dipilih per sesi. Entri lokal tidak ditulis ke `scripts.json`. Biarkan `config.json` profil mengikuti format v1.3.5. Hanya salinan sesi di `runs/<id>/config.json` yang memuat objek `automine`. Log dan folder `debug` berada di samping salinan itu. Jika berkas pengaturan rusak, pulihkan atau pindahkan berkas tersebut dan pilih **Muat ulang config** di Runner.

## Worker mandiri

Gunakan PowerShell dari root repo, Python 3.13 dan dependensi `requirements.txt`. Konfigurasi mandiri menggunakan format snapshot lengkap seperti `automine/config.example.json`.

### 1. Replay tanpa input

Tujuh PNG sudah dipotong langsung dari video terlampir. Untuk menguji ulang deteksi dengan berkas yang sama:

```powershell
.\.venv\Scripts\python.exe -B scripts\auto_mine.py `
  --config automine\config.example.json `
  --stop-file artifacts\automine\replay.stop `
  --output artifacts\automine\replay\output.log `
  --video "$HOME\Downloads\Screen Recording 2026-12-23 015445.mp4" --start-sec 6.7
```

`--video` selalu memaksa dry-run. Worker membaca sekitar 10 frame/detik video, mulai saat prompt peleburan terlihat tepat sebelum kamera berputar. Waktu mengikuti rekaman. Aksi simulasi tidak memengaruhi video. Periksa `Siklus` dan `Replay selesai` di log. Akhir video dapat memotong siklus yang sedang berjalan.

Hasil acuan: tiga siklus, masing-masing 6, 7, dan 7 target merah. Pada siklus pertama, tepat di detik 21, satu bulatan langsung terlihat hijau. Worker melewatinya dan mengonfirmasi hasil lewat popup Batu serta baris chat baru pada detik 29,9.

### 2. Periksa tampilan game

```powershell
New-Item -ItemType Directory -Force artifacts\automine | Out-Null
Copy-Item automine\config.example.json artifacts\automine.local.json
$worker = @('scripts\auto_mine.py', '--config', 'artifacts\automine.local.json',
            '--stop-file', 'artifacts\automine\stop', '--output', 'artifacts\automine\output.log')
.\.venv\Scripts\python.exe -B @worker --dry-run
```

Salin contoh hanya sekali agar kalibrasi yang sudah diisi tetap tersimpan. `template_dir` relatif terhadap folder JSON. Jika kunci ini dihapus, worker memakai `assets/automine` di root repo. Pencarian dua prompt ALT memakai tepi huruf di kanal hijau pada skala 80–120% dan mencakup bagian bawah layar. Akhir kalimat membantu membedakan kedua prompt saat sebagian teks tertutup. Ambil ulang PNG jika font atau ukuran UI berbeda jauh.

Fokuskan GTA, berdiri di depan prompt peleburan, lalu tekan **F8**. Dalam dry-run layar, lakukan sendiri gerakan, ALT, dan klik mengikuti alur. Jika diam, uji gerak dapat memicu retry dan jeda. **F8** menjeda dan melepas W. Untuk mulai lagi, kembali ke tembok lalu tekan **F8**. **F10** keluar. Gunakan dua tombol berbeda dalam rentang F1–F24 jika hotkey bentrok dengan game. Hindari menjalankan dua worker sekaligus.

### 3. Kalibrasi putaran sebelum mengaktifkan loop

1. Di `artifacts/automine.local.json`, ubah `dry_run` ke `false` dan biarkan `dx_per_degree` bernilai `null`. Loop otomatis akan menolak input sampai kalibrasi diisi.
2. Jalankan perintah berikut dengan variabel `$worker` dari langkah 2. Angka `20` adalah besar satu geseran uji dalam satuan mouse relatif Windows. Mode ini hanya menggeser kamera satu langkah tiap kali tombol toggle ditekan. Mode ini tidak menahan W, menekan ALT, atau mengklik.

   ```powershell
   .\.venv\Scripts\python.exe -B @worker --calibrate-turn 20
   ```

3. Hadapkan kamera ke tembok. Tekan dan lepas F8 berulang sampai berputar 180° ke koridor. Pastikan arah kamera ke kanan saat mengukur; jika terbalik, mulai ulang dari posisi semula dengan `--calibrate-turn -20`. Gunakan langkah lebih kecil bila sulit membidik. Tekan F10. Ambil nilai `dx_per_degree` terakhir dari log (`total_dx / 180`). Simpan angka bertanda itu di JSON. Pertahankan sensitivitas game dan mouse yang sama.
4. Kembalikan karakter ke titik awal. Jalankan `.\.venv\Scripts\python.exe -B @worker` dan tekan F8 saat GTA aktif. Pantau putaran serta jarak dua arah pada siklus pertama. Untuk kembali ke simulasi, gunakan `--dry-run` atau setel `dry_run` ke `true`.

### Batas dan diagnosis

- **F8:** tunggu log siap, lepaskan ALT/TAB dan tutup scoreboard. Tekan sekali. F8 yang sudah ditahan saat worker dibuka diabaikan. Mode input memberi nada tinggi untuk `[START]`, sedang untuk `[PAUSE]`, rendah untuk `Dijeda`. Jika game juga mengambil screenshot dengan F8, pilih hotkey kosong dari dialog. Worker memeriksa fokus dan posisi jendela selama `focus_settle_sec` (0,65 detik) sebelum mengirim input pertama.
- **Kamera:** cek `Uji kamera`, `tunggu`, `diff` dan `delta_heading`. Pengukuran pertama setelah minimal 0,5 detik. Jika belum bergerak, tunggu sampai `probe_wait_sec` (0,95 detik per uji), lalu uji sekali ke arah sebaliknya. Perubahan arah radar lebih diutamakan daripada perubahan latar. Tanpa pasangan pembacaan radar, `movement_threshold` (3) berlaku pada dua area latar.
- **Radar:** `radar.png` menyimpan peta acuan 200 × 200 dari depan tembok peleburan. Bingkai minimap dideteksi pada bentuk umum (200 × 200) maupun oval mod (mis. 301 × 199), lalu huruf N menentukan arah dan kecocokan blok lahan menentukan posisi. Resolusi selain 1920 × 1080 dan 1918 × 1078 dinormalisasi dulu, dan klik dikembalikan ke ukuran client asli. `radar=None (...)` menyebut alasan, misalnya `north` (huruf N) atau `peta` (kecocokan lahan). Mode otomatis tidak mengirim putaran buta: bila radar hilang, W dilepas dan sesi dijeda setelah 0,5 detik (2 detik saat pemeriksaan awal).
- **Jalan:** `walk_mine_sec` dan `walk_smelter_sec` kini hanya simulasi untuk pemutaran dry-run tanpa radar; mode otomatis mengikuti koordinat tujuan. `max_walk_sec` menjadi batas tanpa kemajuan: bila jarak radar ke tujuan tidak berkurang 0,45 satuan dalam rentang itu, worker menjeda dengan pesan `macet`. ALT berhenti selama masih di area batu (`y < -13,5`) atau dekat tembok, lalu aktif kembali setelah `smelt_alt_spam_start_delay_sec`.
- **Arah:** `steering_gain` 0,55 mengatur porsi selisih `tujuan` dan `heading` yang dikoreksi per langkah, dibatasi `turn_step_deg` (15°) dan 45 satuan mouse. Saat berbalik, arah tujuan dihitung dari posisi radar (sudut koridor lalu titik peleburan) sehingga utara yang terlipat tetap ditangani. Bila kamera melihat tanah di koridor, `pitch_dy` (−16) mengoreksi sekali per perjalanan. Gunakan 0 untuk mematikannya atau balik tanda jika sumbu vertikal terbalik. Setelah `stall_sec` (1,1 detik) dengan pergeseran radar sangat kecil atau latar diam, cari `Lepas W` di log. `turn_timeout_sec` 6 membatasi putaran; total putaran di atas 225° dijeda sebagai indikasi kalibrasi DX salah.
- **ALT:** ALT ditekan berkala sambil berjalan menuju batu (`alt_spam_interval_sec`, tahan `alt_spam_hold_sec`) sampai pemindai terbuka. Setelah batu terkonfirmasi, ALT berhenti sampai karakter keluar dari area batu, lalu dipakai lagi menuju peleburan. Saat tiba, W dilepas. Jika prompt tertutup, `allow_alt_probe` mengizinkan percobaan di dekat gundukan, atau dekat tembok ketika `merah` pernah mencapai 0,48 dalam 3 detik terakhir. `beacon=None` berarti kolom merah tidak dikenali.
- `match_threshold` 0,84 untuk skor template. ROI target `[0.28, 0.37, 0.70, 0.66]` memakai urutan kiri, atas, kanan, bawah. Worker mengklik satu dot merah solid, dengan jeda minimal 0,35 detik untuk target baru dan 1 detik untuk titik yang sama. Kursor tetap di titik klik kecuali `park_cursor` diaktifkan. `green_target` hanya dicatat di log; `green_target_persist_sec` tetap diterima agar preset lama bisa dibaca.
- `target_timeout_sec` dihitung sejak panel dibuka, posisi dot berubah lebih dari 12 px, atau bilah biru KEPADATAN BATU bertambah atau berkurang. Batas efektif minimal 7 detik, termasuk untuk preset lama. Worker memeriksa ulang panel setelah hover. Progres yang muncul saat itu membatalkan klik X.
- Setelah X menutup panel, worker menunggu `scanner_reopen_delay_sec` (1 detik) lalu mengulang ALT di tempat dengan jeda yang sama. `scanner_reopen_max_retries` membatasi percobaan ALT ulang hingga 12 kali per batu secara default. Popup Batu atau baris chat sukses baru mengonfirmasi hasil dan mereset hitungan ini. F8, F10 dan Stop tetap berlaku selama menunggu.
- **Peleburan:** `alt_hold_sec` 0,11 detik berlaku khusus untuk ALT peleburan. Jika panel belum muncul dalam `panel_timeout_sec` (1,5 detik), `Dorong W` maju selama `smelt_nudge_sec` (0,35 detik) sambil mengoreksi arah ke teks bila terlihat. W dilepas sebelum ALT berikutnya. Panel yang terbuka lebih dari `smelt_timeout_sec` (18 detik) menjeda worker. Deteksi pesan batu kosong menggunakan bentuk tulisan kanan atas di rekaman `215147` pada detik 65; font atau ukuran berbeda bisa luput.
- `retries` 2 per penyebab dalam satu siklus. Kegagalan berulang, perubahan fokus/ukuran/posisi jendela, atau kursor yang meleset membuat worker menjeda. Cek `[WARN]`/`[ERROR]`, skor, `diff`, dan aksi di `output.log`. `save_debug_frames: true` menyimpan PNG saat retry atau kegagalan deteksi di folder `debug` di sebelah log. PNG dapat memuat chat; periksa sebelum dibagikan.
- Jika `--ready-file` dipakai, pemanggil membuat berkas tersebut setelah worker siap dijalankan (batas 15 detik). Untuk berhenti dari luar, buat berkas yang diberikan melalui `--stop-file`, misalnya `New-Item -ItemType File artifacts\automine\stop`. Berkas stop yang masih ada membuat sesi berikutnya langsung keluar. Hapus hanya berkas stop sesi lama sebelum menjalankan ulang.
