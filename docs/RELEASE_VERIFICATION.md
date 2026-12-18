# Verifikasi rilis 1.0.0

Tanggal: 18 Desember 2026. Lingkungan lokal Windows x64, Python 3.13.18, WebView2 tersedia. Hasil di sini berlaku untuk pemeriksaan yang disebutkan; laptop pengguna tetap memerlukan uji terpisah.

| Pemeriksaan | Hasil |
| --- | --- |
| Suite Python dan UI Playwright | 200 lulus, 2 dilewati karena izin symlink Windows |
| Coverage suite | 83,42%, melewati batas 80% |
| JavaScript | `node --check web/app.js` lulus |
| Ruff 0.14.10 | File Python terkait rilis dan updater lulus |
| Dependency | `pip check` lulus |
| Workflow | actionlint 1.7.12 lulus; action dipin ke commit SHA |

Uji updater mencakup versi numerik, penolakan metadata/aset tidak valid, batas ukuran, unduhan terputus, checksum berbeda, perubahan file sebelum pemasangan, penghapusan Authorization saat redirect lintas host, pembatalan pekerjaan, serta penyimpanan DPAPI Windows nyata. Respons error dan snapshot tidak mengembalikan token.

Uji browser mencakup detail rilis sebagai teks, penolakan HTML aktif, progres tanpa mengganti fokus, Nanti, pemulihan lewat Settings, kolom PAT kosong kembali pada sukses/gagal, konfirmasi sebelum instalasi, serta config belum tersimpan. Screenshot lokal tersedia pada `artifacts/ui/update-card-{1380,1024,390}.png`; ini memakai rilis tiruan untuk pengujian.

Review keamanan menemukan dan memperbaiki penafsiran tanda kutip Unicode pada path PowerShell, perlombaan startup dengan setup, dan status error yang menghalangi percobaan ulang instalasi. Tes regresi serta review Python lanjutan lulus. Review antislop tercatat pada [audit-002](anti-slop/audit-002-2026-12-18.md).

Build PyInstaller dan smoke test frozen 1.0.0 lulus, termasuk worker, seluruh resource, dan selftest Auto Fishing tanpa input game. Verifikasi UI WebView2 lulus dengan dua worker bersamaan, restart mengganti PID, Stop All, dan nol browser error.

Pengujian helper nyata menemukan PowerShell keluar tanpa mengeksekusi perintah ketika diluncurkan memakai `DETACHED_PROCESS`. Reproduksi kecil membandingkan flag proses dan mengisolasi penyebabnya. Helper memakai `CREATE_NO_WINDOW`, handshake kesiapan, mutex update, dan reset environment PyInstaller untuk pembukaan aplikasi baru. Tes regresi menjalankan PowerShell nyata dan memastikan helper siap sambil menunggu parent, tanpa mengeksekusi installer tiruan.

Installer Inno Setup 6.7.4 berhasil dibangun; versi, SHA-256, executable x64, dan hash input bundle terverifikasi. Bootstrapper WebView2 bertanda tangan Microsoft Corporation.

`tools/verify_installer.ps1 -InstallTest` lulus: setup diblokir saat mutex desktop ada, pemasangan dan upgrade silent berhasil, kedua executable terpasang lulus smoke test, lalu uninstall mempertahankan sentinel data di `%APPDATA%\gta-script-hub`.

`tools/verify_update_handoff.py` lulus terhadap paket final: instalasi ke direktori sementara, pembukaan desktop, worker frozen menjalankan helper bawaan, helper menunggu worker beserta parent bootloader keluar, installer memasang ulang, lalu WebView2 terbuka kembali. Hash profil/config dan skrip custom tetap identik; uninstall dan pembersihan proses selesai. Bukti lokal: `artifacts/update-handoff/report.json`. Uji ini memakai versi sama dan melewati aksi download/konfirmasi UI; tidak dinyatakan sebagai bukti update GitHub lintas versi.

Hasil CI dan publikasi akan dicatat setelah verifikasinya selesai.

Belum diuji pada laptop pengguna, Windows tanpa WebView2, upgrade antar dua versi berbeda, atau server GTA nyata. Installer dan aplikasi belum ditandatangani sertifikat code-signing. Hash rilis memeriksa integritas berkas; akses penerbit berasal dari repository GitHub privat melalui HTTPS.
