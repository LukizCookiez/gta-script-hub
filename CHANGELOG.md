# Changelog

## v1.0.0: Rilis awal

Installer Windows pertama untuk uji di laptop dan komputer client. Hasil pengujian laptop dicatat terpisah.

- Launcher desktop Windows untuk menjalankan, menghentikan, dan memantau skrip melalui dashboard dan console.
- Profil lokal, preset terpisah, favorit, impor skrip tepercaya, serta penyimpanan data di `%APPDATA%\gta-script-hub`.
- Auto Fishing bawaan dengan selftest tanpa input keyboard/mouse ke game. Mode game mensyaratkan jendela GTA target berada di depan.
- Installer per pengguna untuk Windows 10/11 x64 tanpa pemasangan Python di laptop pengguna; WebView2 Runtime diperlukan. Bootstrapper Microsoft memerlukan internet bila runtime belum ada.
- Panduan pengujian laptop, pelaporan bug tanpa log pribadi, dan prosedur rilis dengan pemeriksaan SHA-256.

Pembaruan privat mencakup pemeriksaan saat startup/setiap enam jam dan manual, kartu di sudut dengan detail rilis, unduhan/progres, serta konfirmasi instalasi. Instalasi menunggu config tersimpan, menghentikan worker, dan menutup aplikasi sebelum setup berjalan; aplikasi terbuka kembali setelah pemasangan selesai. Skrip bawaan baru disinkronkan saat startup tanpa menimpa skrip custom. Alur laptop dan upgrade lintas versi belum dinyatakan lulus.

Repository serta rilis tetap privat. Pengguna menghubungkan akun sekali melalui **Hubungkan GitHub** dengan fine-grained PAT, hanya repository `LukizCookiez/gta-script-hub`, izin **Contents: Read-only**. Token pada kolom password disimpan memakai Windows DPAPI untuk pengguna yang sedang masuk; login browser saja tidak cukup untuk updater. Token tidak dibundel atau dibagikan lewat chat/log.

Build awal belum code-signed. Keberhasilan build atau selftest tidak membuktikan kompatibilitas seluruh laptop, alur update lintas versi, atau keberhasilan pada server GTA nyata. Isi hasil aktual menggunakan [panduan pengujian laptop](https://github.com/LukizCookiez/gta-script-hub/blob/main/docs/CLIENT_TESTING.md); bukti pengujian tersedia di [catatan verifikasi rilis](https://github.com/LukizCookiez/gta-script-hub/blob/main/docs/RELEASE_VERIFICATION.md).
