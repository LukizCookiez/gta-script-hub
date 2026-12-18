# Kontrak modul Python

Setiap entri registry menunjuk satu file `.py`. Worker menjalankannya sebagai `__main__` dengan argumen berikut:

```text
--config <absolute-path-to-snapshot.json>
--stop-file <absolute-path-to-stop-marker>
--mode <registered-mode-id>
```

Environment `GTA_HUB_CONFIG` dan `GTA_HUB_STOP_FILE` juga tersedia. Working directory adalah folder file entry. `sys.path[0]` menunjuk folder tersebut. Gunakan `Path(__file__).resolve().parent` untuk aset milik modul, bukan working directory launcher.

Modul Auto Fishing bawaan memakai adapter `autofish.hub`. Ia menyatukan empat field chat/inventory root dengan bagian `autofish`, lalu memanggil engine sumber. `GTA_HUB_ASSET_DIR` menunjuk salinan template yang dapat diedit pada data pengguna. Detail pemetaan 29 pengaturan dan mode tersedia di [MIGRATION_AUTOFISH.md](MIGRATION_AUTOFISH.md).

```python
import argparse
import json
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--config", required=True)
parser.add_argument("--stop-file", required=True)
parser.add_argument("--mode", default="default")
args = parser.parse_args()
config = json.loads(Path(args.config).read_text(encoding="utf-8"))
stop = Path(args.stop_file)

try:
    while not stop.exists():
        print(f"[INFO] Delay chat: {config['chat_t_delay_ms']} ms", flush=True)
        for _ in range(10):
            if stop.exists():
                break
            time.sleep(0.1)
finally:
    print("[OK] Cleanup selesai.", flush=True)
```

Tempatkan pelepasan tombol, penutupan file, dan cleanup milik skrip di `finally`. Stop memberi waktu 2,5 detik untuk cooperative cleanup. Setelah timeout, launcher memaksa terminasi. Windows Job Object menampung worker dan semua turunannya; job ditutup saat worker selesai atau launcher keluar. Kode di `finally` tidak dijamin berjalan ketika proses dipaksa berhenti.

Launcher memberi snapshot config per run. Menyimpan preset saat skrip aktif tidak mengubah snapshot tersebut. Restart memuat preset terbaru.

## Level log dan exit code

Prefix yang dikenali: `[INFO]`, `[OK]`, `[WARN]`, `[ERROR]`, `[ACTION]`. Baris tanpa prefix masuk sebagai INFO. Gunakan `flush=True`. Stdout dan stderr masuk file log yang sama dan dibaca setiap sekitar 40 ms; UI mengambil batch setiap 500 ms. Log terlambat jika skrip sendiri melakukan buffering.

Exit code 0 berarti selesai normal dan tidak memicu retry. Exit code selain 0 memicu auto-restart jika diaktifkan dan batas retry belum habis. Exception Python ditulis sebagai traceback. Stop manual membatalkan retry yang sedang menunggu. Kegagalan membuat proses dilaporkan sebagai Error dan tidak diulang otomatis.

Buffer engine menampung 2.000 baris, UI 500 baris terbaru, dan satu baris maksimal 4.000 karakter. File output per sesi dibatasi 10 MB; worker dihentikan ketika batas tercapai.

## Import dan dependency

Add Script menyalin **satu file entry**, maksimal 2 MB, ke folder data pengguna. Import tidak langsung menjalankan file. Untuk modul dengan sibling imports/aset tambahan, salin dependency tersebut ke folder `scripts` pengguna atau bundel melalui spec. Path entry harus tetap berada di root scripts, relatif, dan tidak boleh traversal.

Worker memakai interpreter yang sama dengan launcher. Pada development, dependency dipasang pada `.venv`. Pada `.exe`, interpreter dan dependency berasal dari bundle PyInstaller. `pip install` pada Python sistem pengguna tidak menambah modul ke `.exe`. Tambahkan dependency ke requirements, hidden imports/data bila diperlukan, lalu build ulang. Tidak ada instalasi otomatis dari UI.

Pada build frozen, `sys.executable` adalah `gta-script-hub.exe`. Skrip custom tidak boleh menganggap `sys.executable -c ...` adalah Python CLI biasa. Gunakan worker mandiri untuk otomasi atau kelola executable eksternal secara eksplisit. Akses kode Python custom tidak disandbox; kode memiliki hak akses akun Windows yang menjalankan launcher.

## Manifest

Registry awal berada di `data/scripts.json`; pada penggunaan pertama registry disalin ke data pengguna. UI library dan kartu dibangun dari registry ini.

```json
{
  "id": "my-module",
  "name": "My Module",
  "description": "Menjalankan tugas lokal.",
  "category": "Custom",
  "icon": "code",
  "path": "my_module.py",
  "custom": true,
  "demo": false,
  "modes": [{"id": "default", "label": "Default"}]
}
```

`custom: true` memilih folder scripts pengguna. `custom: false` memilih folder scripts bundle. ID mode diverifikasi backend sebelum peluncuran. Untuk menambah mode pada skrip yang sudah diimport, tutup aplikasi dan edit registry data pengguna. Enum ikon bawaan: `fish`, `mining`, `inventory`, `code`; ikon tak dikenal memakai fallback `code`.
