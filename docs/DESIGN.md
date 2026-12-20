# Arah tampilan

Dashboard ini dipakai operator berulang untuk menemukan modul, mengirim perintah proses, dan memeriksa output. Acuan: HTML prototype pengguna dan screenshot sidebar Account & Profiles. Struktur sidebar dan aksen teal mengikuti screenshot; kartu aksi dan pilihan mode mengikuti prototype. Grid mendukung banyak worker sesuai brief.

## Kontrak visual

Tampilan tetap berupa workspace gelap yang padat dan terbaca. Sidebar 236 px, topbar 79 px. Dashboard memakai header status ringkas (kunci sesi satu skrip, target proses, profil, build), grid kartu skrip tiga kolom yang responsif, dan footer konteks. Live Console tidak lagi menetap di Dashboard: log penuh berada di halaman Console terpisah, sedangkan halaman Runner per skrip menampilkan log sesi itu saja. Konten utama memiliki scroll sendiri. Grid dashboard menjadi dua kolom di bawah 1.170 px, satu kolom di bawah 800 px; di bawah 560 px navigasi memakai drawer.

Background `#0B0D12`, sidebar `#0F1219`, panel `#12161F`, teks primer `#F1F5F9`, sekunder `#99A5B8`, aksen `#00DFCA`. Border panel memakai putih kebiruan dengan opacity rendah; input memiliki border lebih terang agar batas kontrol terbaca. Radius panel 12–14 px dan tombol 8 px. Efek transparansi dan gradient pada kartu dibatasi agar label tetap stabil.

UI memakai Segoe UI Variable/Segoe UI. Console, JSON, metrik, dan angka memakai Cascadia Code/Consolas. Tidak ada font jaringan. Ikon Lucide 0.468.0 dibundel lokal beserta lisensinya. Avatar memakai inisial profil yang dibuat pengguna. Sistem tidak membuat profil atau aktivitas palsu.

Running dan paused memakai teal/emerald, starting/restarting teal dengan spinner, stopped/error merah lembut, dan idle abu dingin. Semua status memiliki teks, sehingga warna tidak menjadi satu-satunya penanda. Amber hanya dipakai untuk favorit dan aksen kecil, bukan status sesi.

## Interaksi

Navigasi halaman memakai fade dan pergeseran 5 px selama 180 ms. Kartu naik 2 px pada hover; tombol mengecil ke 0,97 ketika ditekan. Modal memakai animasi masuk 180 ms dan keluar 140 ms. Native dialog mengelola fokus dan backdrop. Escape menutup dialog dan fokus kembali ke pemicunya. CSS reduced motion dan preferensi Settings mematikan transisi.

Halaman Runner menyediakan pemilih mode, Mulai/Stop/Jeda/Lanjutkan/Ulangi, sakelar auto-restart per profil, opsi suara notifikasi, muat ulang config, dan log sesi skrip tersebut. Jeda memakai suspend proses (psutil), sehingga status menjadi `paused` dan tombol Lanjutkan me-resume proses yang sama.

Console (halaman terpisah) memberi warna per level, menyediakan filter, export, clear tampilan, dan expand. Auto-scroll dijeda oleh wheel ke atas, keyboard navigasi ke atas, atau interaksi pointer dengan area log. Tombol auto-scroll melanjutkan pengikutan output.

## Bukti dan batas

Screenshot seluruh halaman pada 1.380×960, 1.024×768, dan 390×844 ada di `artifacts/ui`. Screenshot WebView2 asli berada di `artifacts/desktop`. Pemeriksaan otomatis membuktikan tidak ada overflow horizontal pada viewport tersebut, semua halaman dapat dibuka, dan modal pas di viewport. Transisi telah diimplementasikan; frame rate 60 fps tidak diukur sehingga tidak diklaim.

Audit antislop menjaga komponen yang diminta pengguna: kartu modular, border halus, aksen gaming, sidebar, dan indikator. Auto Fishing kini memakai engine asli dan memiliki keterangan input game serta mode Selftest tanpa input. Tidak ada modul demo bawaan; hanya Auto Fishing yang terdaftar, sedangkan skrip lain diimpor pengguna sebagai custom. Config Editor menambahkan details/summary native untuk semua preset fishing; validasi form dan JSON memakai model config yang sama. Tidak ada ilustrasi AI, testimonial, atau metrik sintetis. Detail yang bisa diperbaiki lebih lanjut: beberapa label diagnostik sengaja kecil untuk densitas desktop; uji pembaca layar dan keyboard ponsel fisik belum dilakukan.
