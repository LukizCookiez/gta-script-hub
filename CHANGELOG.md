# Changelog

## v1.2.0: Auto Fishing kompatibel resolusi dan widescreen

- Auto Fishing tidak lagi bergantung pada satu resolusi atau DPI: DPI awareness per-monitor-v2, klik dinormalisasi ke virtual desktop, geometri relatif, deteksi struktur inventaris dan tombol, serta profil kalibrasi per resolusi/aspect ratio/mode widescreen dengan fallback berlapis.
- Kalibrasi baru melalui `scripts/auto_fish.py --calibrate [--widescreen auto|on|off]`; profil disimpan di `calibration_profiles` dan overlay debug PNG dapat ditulis untuk pemeriksaan.
- Bot memakai state machine eksplisit dengan retry, timeout, verifikasi aksi, dan fail-safe. Target proses default mencakup `gta_sa.exe` dan `vmware.exe` agar dapat bekerja saat jendela VMware host berada di depan.
- Pacing adaptif (`adaptive_pacing`), overlay debug (`debug_overlay`), mode `widescreen`, target proses, dan profil kalibrasi dapat diatur melalui Config Editor; validasi form dan JSON diperbarui.
- Panduan kompatibilitas dan checklist uji manual tersedia di `docs/RESOLUTION_COMPATIBILITY.md`.
- Installer Windows `GTA-Script-Hub-Setup-1.2.0.exe` dan aset rilis tetap memerlukan WebView2 (bootstrapper memerlukan internet bila runtime belum tersedia), belum ditandatangani sertifikat code-signing, dan dapat memunculkan peringatan SmartScreen. Data pengguna tetap disimpan di `%APPDATA%\gta-script-hub`. Pengujian manual di laptop pengguna dan VMware nyata belum dinyatakan lulus; checklist tersedia di `docs/RESOLUTION_COMPATIBILITY.md` dan `docs/CLIENT_TESTING.md`.

## v1.1.0: Command Hub dan rilis publik

- Identitas Command Hub baru: logo dan ikon aplikasi untuk UI, executable, dan installer, serta sapaan sidebar `COMMAND HUB / SAMP`.
- Sakelar Auto-restart per skrip di Dashboard yang disimpan per profil (`script_auto_restart`) dan divalidasi di backend/frontend. Nilai default tetap diatur di Config Editor; perubahan berlaku pada Run/Restart berikutnya, sedangkan Stop manual dan selesai normal tidak memicu retry.
- Metadata PE dan installer dilengkapi (CompanyName, ProductName, versi, copyright, original filename). `tools/version_info.txt` dibangkitkan dari `APP_VERSION` dan diperiksa `tools/verify_build.py`.
- Hook code-signing opsional melalui `signtool.exe` di `build.bat`, `tools/build_installer.ps1`, dan workflow rilis (secret `SIGN_CERT_PFX_B64`, `SIGN_CERT_PFX_PASSWORD`). Tanpa sertifikat, artefak tetap dibangun unsigned dan workflow memberi peringatan SmartScreen.
- `build-info.json` dan `SHA256SUMS` diterbitkan bersama installer dan divalidasi terhadap artefak; `pip-audit` ditambahkan ke CI.
- Repository kini publik. Installer dan aset rilis dapat diunduh tanpa login GitHub. Updater dalam aplikasi tetap memakai fine-grained GitHub PAT dengan izin **Contents: Read-only** yang dihubungkan sekali di Settings dan disimpan dengan Windows DPAPI.
- Build belum ditandatangani sertifikat code-signing. Pengujian di laptop pengguna, upgrade lintas versi, dan jalur signing dengan sertifikat nyata belum diuji.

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
