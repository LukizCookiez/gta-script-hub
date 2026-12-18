"""Self-contained custom script example, no third-party dependencies."""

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
print("[INFO] Template aktif. Tidak ada input game yang dikirim.", flush=True)
try:
    while not Path(args.stop_file).exists():
        print(f"[OK] Preset terbaca: {config['chat_t_delay_ms']} ms", flush=True)
        for _ in range(20):
            if Path(args.stop_file).exists():
                break
            time.sleep(0.1)
finally:
    print("[OK] Cleanup template selesai.", flush=True)
