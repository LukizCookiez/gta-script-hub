# Review integrasi Auto Fishing

## Batas keamanan

Review mencakup entry worker, pembacaan preset, validasi bridge, asset resolver, serta input Win32. Tidak ada endpoint baru untuk menjalankan perintah arbitrer dari config. Kontrol tetap melewati dispatcher allowlist dan registry; subprocess memakai array argumen tanpa shell. Kode custom tetap merupakan kode tepercaya lokal, bukan sandbox.

Preset lengkap divalidasi ulang sebelum worker dijalankan. `autofish` menolak key asing, path proses, label traversal, tipe boolean sebagai angka, angka non-finite, koordinat di luar rentang, dan hotkey yang bertabrakan. `inventory_command` tetap dibatasi karakter aman dan dipakai sebagai input chat, bukan perintah shell. Migrasi registry membuat backup, mengganti entri fishing lama yang dikenali, dan menghapus tiga entri demo bawaan tanpa menyentuh skrip custom. Sumber lama tidak digunakan sebagai lokasi write atau dependency runtime.

Engine mempertahankan pengecekan proses foreground sumber sebelum tiap tick. Pelepasan tombol/mouse memakai finally dan engine menutup capture pada penghentian maupun exception. Empat error capture/tick berurutan menghasilkan exit non-zero; retry dibatasi supervisor. Stop atau F10 menghasilkan cancellation dan tidak memicu retry. Selftest dan replay tidak mengirim input game, diuji dengan input layer yang akan melempar assertion jika dipanggil.

Aset immutable disertakan pada build; salinan editable tidak ditimpa saat startup. PNG dibaca sebagai bytes agar nama direktori Unicode dapat dipakai di Windows. User tetap perlu menyediakan file gambar tepercaya; modifikasi file lokal dilakukan dengan hak akun Windows yang sama. Tidak ada kredensial atau integrasi jaringan baru. Pemeriksaan dependency yang dijalankan adalah kompatibilitas paket, bukan klaim audit kerentanan eksternal lengkap.

## Pemulihan kegagalan yang diamati

Build awal gagal dengan `PermissionError: [WinError 5]` pada `dist/gta-script-hub.exe`. Pemeriksaan proses menemukan executable itu masih dibuka. Output berikutnya dialihkan ke `dist/fishing-integration`; proses pengguna dibiarkan berjalan dan pengujian memakai folder data sementara. Setelah launcher lama ditutup, build integrasi dipromosikan ke `dist/gta-script-hub.exe`, hash-nya dibandingkan dengan salinan integrasi, dan `verify_build` diulang pada path final. Build demo lama tetap tersedia sebagai `dist/gta-script-hub.pre-autofish.exe`.

Catatan lokasi di atas merekam kondisi saat migrasi. Penataan folder berikutnya menyisakan satu `gta-script-hub.exe` pada root, menghapus salinan lama, dan memindahkan file perantara build ke `artifacts/build/`.

Tes descendant cleanup gagal sesekali meskipun penghitung active-process Job Object sudah nol. Probe 12 percobaan menggunakan `WaitForSingleObject` menemukan dua kondisi Stopped ketika handle belum signaled. Supervisor diperbaiki untuk membuka handle anggota job sebelum terminasi dan menunggu handle tersebut, lalu mengecek akuntansi job. Probe berikutnya 12/12 signaled saat Stopped, dan regresi suite lulus. Bukti lokal: `artifacts/migration/cleanup-diagnostic.json`.

Tes aset pada folder `Pemain ümpan` membuktikan `cv2.imread` gagal membaca path tersebut di Windows. Pembacaan file Python + `cv2.imdecode` memperbaikinya, tanpa mengubah data template maupun algoritma matching. Tes kemudian menemukan template pada koordinat sisipan yang tepat dengan skor lebih dari 0,99.

## Antislop dan interaksi

Review dilakukan setelah implementasi sesuai mode global `after`. Struktur gelap, kartu modular, aksen teal, console, dan sidebar tetap mengikuti brief. Kartu demo dihapus; hanya Auto Fishing yang tampil sebagai modul bawaan. Modal fishing menjelaskan engine asli, fokus game, hotkey, dan mode Selftest. Bagian config lanjutan memakai details/summary native, label input, focus ring, serta pesan validasi yang terlihat. Nilai JSON yang diedit dipertahankan ketika field form lain berubah.

E2E mencakup save/reload pengaturan fishing, form ↔ JSON, invalid hotkey, seluruh halaman pada tiga viewport, Escape/focus return, serta alur launcher yang sudah ada. Screenshot config berada di `artifacts/ui/fishing-config.png`. Tidak ada klaim audit pembaca layar penuh atau hasil sesi memancing langsung setelah migrasi.
