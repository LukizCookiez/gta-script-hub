# Uji installer di laptop

Panduan penerimaan rilis Windows v1.1.0. Semua kotak di bawah adalah pekerjaan uji, bukan hasil yang sudah lulus. Catat hasil aktual untuk setiap laptop; pengujian di komputer developer tidak menggantikan pengujian ini.

## Persiapan

- Gunakan akun Windows biasa. Unduh `GTA-Script-Hub-Setup-1.1.0.exe`, `SHA256SUMS`, dan `build-info.json` dari Releases publik tanpa perlu login GitHub. Di PowerShell, bandingkan `Get-FileHash .\GTA-Script-Hub-Setup-1.1.0.exe -Algorithm SHA256` dengan `SHA256SUMS`, dan periksa `build-info.json` mencatat versi `1.1.0` serta status signature yang sesuai. Python, Git, dan environment development tidak diperlukan pada laptop penguji.
- Catat versi/build Windows, arsitektur x64, RAM, resolusi, skala layar, versi aplikasi, dan SHA-256 installer. Hindari serial perangkat, nama akun asli, serta alamat IP.
- Hash membuktikan kesamaan file; pastikan sumber unduhannya juga tepercaya.
- Tutup GTA dan semua worker untuk uji awal. Jika sudah pernah memakai aplikasi, tutup aplikasinya dan backup `%APPDATA%\gta-script-hub` ke lokasi pribadi sebelum menguji upgrade.

## Matriks minimum

Isi satu baris per lingkungan nyata. Gunakan akun Windows uji atau VM bersih untuk kondisi WebView2 belum terpasang; jangan menghapus runtime bersama dari laptop utama hanya untuk pengujian.

| Windows x64 | Python | WebView2 sebelum instalasi | Jaringan | Skenario | Hasil aktual |
| --- | --- | --- | --- | --- | --- |
| Windows 10 | Tidak terpasang | Ada | Online | Install, selftest, update, uninstall | Belum diuji |
| Windows 11 | Tidak terpasang | Ada | Online | Install, selftest, update, uninstall | Belum diuji |
| Windows 10 atau 11 | Tidak terpasang | Belum ada | Online | Persetujuan pemasangan runtime dan buka aplikasi | Belum diuji |
| Windows 10 atau 11 | Tidak terpasang | Belum ada | Offline | Kegagalan runtime jelas, coba lagi setelah online | Belum diuji |
| Windows 10 atau 11 | Tidak terpasang | Ada | Offline | Buka aplikasi, selftest, penanganan update offline | Belum diuji |

Tambahkan pemeriksaan tampilan pada resolusi laptop dan skala 100%, 125%, atau 150% yang digunakan. Windows 10 termasuk target uji kompatibilitas; tabel ini tidak menyatakan status dukungan keamanan Windows dari Microsoft.

## Instalasi pertama

1. Jalankan installer sebagai pengguna biasa. Lokasi default adalah `%LOCALAPPDATA%\Programs\GTA Script Hub`; instalasi aplikasi berlaku untuk akun tersebut.
2. Build rilis 1.1.0 belum ditandatangani. SmartScreen mungkin menampilkan peringatan aplikasi yang belum dikenal atau penerbit tidak dikenal. Pastikan nama file, sumber, dan hash benar sebelum melanjutkan melalui opsi yang disediakan Windows. Jika kebijakan perangkat memblokirnya, berhenti dan minta bantuan pengelola perangkat. Jangan mematikan antivirus atau perlindungan Windows.
3. Jika WebView2 belum ada, installer meminta izin menjalankan bootstrapper resmi Microsoft. Bootstrapper mengunduh runtime sehingga memerlukan internet. Tolak sekali dan pastikan ada petunjuk yang jelas; ulangi lalu setujui saat online.
4. Pada kondisi offline tanpa WebView2, catat pesan kegagalan dan pastikan tidak ada klaim instalasi berhasil yang menyesatkan. Sambungkan internet, atau pasang Evergreen Standalone Installer x64 resmi Microsoft yang sudah diperoleh sebelumnya, lalu ulangi setup. Unduhan runtime resmi: <https://developer.microsoft.com/microsoft-edge/webview2/>.
5. Periksa shortcut Start Menu. Shortcut Desktop hanya diharapkan jika opsi pembuatannya dipilih. Buka dari shortcut dan periksa aplikasi tercatat di Settings Windows untuk uninstall.

WebView2 adalah komponen bersama. Kebijakan Windows atau pemasangan runtime dapat memerlukan tindakan administrator meskipun aplikasi dipasang per pengguna.

## Profil pertama dan selftest tanpa game

1. Buka aplikasi tanpa GTA berjalan. Buat profil dengan nama uji dan server contoh; profil bersifat lokal dan bukan login ke server GTA.
2. Buka pengaturan kartu Auto Fishing dan pilih **Selftest tanpa input game** sebelum menekan Run. Pastikan mode tersebut tetap terpilih.
3. Jalankan sekali. Catat apakah pemeriksaan template, dependency, dan capture selesai. Hasil sukses di console berakhir dengan pesan bahwa tidak ada input keyboard/mouse dikirim. Selftest tidak membuktikan keberhasilan memancing di game.
4. Pastikan worker berhenti dan status aktif kembali nol. Uji Stop, buka console, dan pindah halaman. Jika proses tidak berhenti, tutup aplikasi dan laporkan.
5. Ubah satu nilai preset yang mudah dikenali, simpan, tutup, lalu buka ulang. Profil dan preset harus tetap ada. Gunakan nilai itu sebagai pembanding saat upgrade dan uninstall.

## Uji GTA opsional

Lakukan hanya pada lingkungan game yang mengizinkan penggunaan skrip. Pilih mode game dengan sengaja setelah selftest selesai, gunakan preset sesuai resolusi, dan siapkan tombol Stop. Auto Fishing hanya boleh mengirim input saat jendela proses GTA target berada di depan. Alihkan fokus ke aplikasi lain dan pastikan input game berhenti; kembalikan fokus dan periksa perilakunya. Hentikan segera bila input masuk ke aplikasi lain. Tidak ada fitur bermain atau mengirim input ke GTA di background yang menjadi kriteria rilis ini.

## Pembaruan online dan offline

Repository dan aset rilis kini publik, sehingga installer manual dapat diunduh tanpa login GitHub. Updater dalam aplikasi tetap memerlukan koneksi PAT: hubungkan laptop sekali dari aplikasi desktop. Buat fine-grained PAT di Settings GitHub, Developer settings, Personal access tokens, Fine-grained tokens. Pilih resource owner `LukizCookiez`, **Only select repositories** untuk `gta-script-hub`, dan **Contents: Read-only** (Metadata read-only dapat ditambahkan otomatis). Di Settings aplikasi, bagian **Pembaruan aplikasi**, masukkan token ke kolom password **GitHub PAT** dan pilih **Hubungkan GitHub**. Jangan mengirim token di chat, issue, screenshot, atau log. Token disimpan dengan DPAPI untuk pengguna Windows yang sedang masuk; login GitHub di browser saja tidak mengautentikasi updater. Token yang kedaluwarsa/dicabut perlu diganti melalui pengaturan yang sama.

Gunakan rilis yang tersedia di halaman Releases publik. Untuk v1.1.0 tanpa rilis lebih baru, hasil yang diharapkan adalah informasi versi terbaru atau pesan akses/jaringan yang sesuai. Jangan mengubah versi atau memasang file acak agar popup muncul.

- [ ] Hubungkan GitHub, tutup aplikasi, lalu buka ulang pada pengguna Windows yang sama. Status terhubung tetap tersedia tanpa mengetik token lagi. Pastikan token tidak terlihat di UI atau log; jangan membagikan berkas kredensial untuk membuktikannya.
- [ ] Periksa update secara manual melalui **Periksa update**. Periksa juga pemicu saat startup dan interval enam jam selama aplikasi berjalan. Bila interval belum diamati, tandai **Belum diuji**; jangan mengubah jam Windows untuk mempercepatnya.
- [ ] Online dengan akses yang sah: pemeriksaan selesai; kartu di sudut aplikasi untuk versi lebih baru menampilkan versi, detail rilis, serta tindakan unduh/instal. Detail rilis harus cocok dengan rilis tujuan. Menutup kartu tidak memulai instalasi.
- [ ] Pilih Nanti saat mengunduh: kartu tersembunyi dan unduhan dapat dipantau dari Settings. Tutup aplikasi untuk menguji unduhan terputus; buka kembali dan coba unduh ulang. Installer tidak berjalan tanpa konfirmasi dan unduhan terputus tidak dipakai sebagai installer lengkap.
- [ ] Unduhan memperlihatkan progres. File installer dan hash harus sesuai aset installer serta `SHA256SUMS` dari rilis tujuan; ketidakcocokan tidak boleh dilanjutkan ke instalasi.
- [ ] Buat perubahan config tanpa menyimpan. UI harus mencegah instalasi sampai perubahan disimpan. Batalkan konfirmasi instalasi dan pastikan aplikasi tetap terbuka tanpa menjalankan setup.
- [ ] Setelah config disimpan, konfirmasikan instalasi. Aplikasi harus menghentikan worker lalu menutup dirinya sebelum setup mengganti file. Aplikasi terbuka kembali secara otomatis; cocokkan versi baru, profil, preset, dan selftest. Uji ini baru dapat dinyatakan lulus dengan rilis lebih baru yang nyata dan diotorisasi.
- [ ] Offline: aplikasi dan selftest lokal masih dapat dibuka. Pemeriksaan/unduhan update gagal dengan pesan yang dapat dipahami; tidak ada popup sukses palsu. Sambungkan internet dan coba lagi.
- [ ] Putuskan GitHub atau gunakan token uji yang sudah dicabut. Catat kegagalan autentikasi/akses, bukan informasi bahwa versi sudah terbaru. Hubungkan kembali dengan token yang sah tanpa membagikannya kepada pengelola.

## Upgrade dan uninstall

1. Tutup aplikasi dan worker. Jalankan installer di atas instalasi lama pada akun Windows yang sama. Uji pemasangan ulang versi yang sama dahulu; upgrade lintas versi perlu paket versi lebih baru.
2. Periksa shortcut, satu entri uninstall, profil, preset pembanding, favorit, skrip impor uji bila ada, dan template pribadi. Data berada di `%APPDATA%\gta-script-hub`, terpisah dari file program, dan harus dipertahankan.
3. Uninstall melalui Settings Windows. Pastikan executable, shortcut yang dibuat installer, dan entri aplikasi dihapus. Data pengguna dan backup pribadi harus tetap ada; WebView2 bersama tidak perlu dihapus.
4. Pasang kembali dan periksa profil/preset masih terbaca. Bila ingin menghapus data pribadi sepenuhnya, lakukan secara manual hanya setelah backup dan persetujuan pemilik data; penghapusan ini bukan bagian dari uji uninstall biasa.

## Laporan dan log

Laporkan langkah singkat, hasil yang diharapkan/aktual, versi Windows/aplikasi, status internet/WebView2, serta hash installer. Tandai setiap skenario **Lulus**, **Gagal**, atau **Belum diuji** beserta alasannya.

Log lokal dapat berisi path, nama profil, keluaran skrip, dan data pribadi. Lokasi yang relevan: `%APPDATA%\gta-script-hub\launcher.log`, `runs\<sesi>\output.log`, dan hasil Export di `exports`. Log setup Inno berada di folder sementara Windows jika dibuat; tinjau isinya dengan ketelitian yang sama.

Jangan mengunggah log mentah, seluruh folder data, config pribadi, kredensial, token, cookie, atau screenshot yang memperlihatkan akun. Salin hanya beberapa baris error yang relevan ke berkas baru, ganti path/nama/data pribadi dengan `[DIHAPUS]`, dan periksa ulang sebelum membagikan melalui saluran yang disepakati. Jangan memasukkan secret ke log atau menyalakan logging kredensial untuk diagnosis. Jika tidak yakin isinya aman, kirim deskripsi error tanpa lampiran.
