from __future__ import annotations

import ctypes
import json
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import AppController


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel.WaitForSingleObject.restype = wintypes.DWORD
kernel.CloseHandle.argtypes = [wintypes.HANDLE]
records = []
with tempfile.TemporaryDirectory(prefix="hub-cleanup-") as directory:
    root = Path(directory)
    controller = AppController(root / "data")
    controller.invoke("add_profile", {"username": "Cleanup test", "server": "No game"})
    source = root / "spawns.py"
    source.write_text(
        "import subprocess,sys,time\np=subprocess.Popen([sys.executable,'-c','import time;time.sleep(10)'])\nprint(f'CHILD_PID={p.pid}',flush=True)\ntime.sleep(.3)"
    )
    entry = controller.registry.add({"name": "Cleanup diagnostic"}, source)
    try:
        for attempt in range(12):
            since = controller.manager.sequence
            controller.invoke("start", {"script_id": entry["id"]})
            deadline = time.monotonic() + 10
            child = None
            while time.monotonic() < deadline:
                rows = controller.manager.snapshot(since)["logs"]
                line = next((r for r in rows if "CHILD_PID=" in r["message"]), None)
                if line:
                    child = psutil.Process(int(line["message"].split("CHILD_PID=")[1]))
                    break
                time.sleep(0.01)
            if child is None:
                raise RuntimeError("No child PID")
            handle = kernel.OpenProcess(0x100000, False, child.pid)
            try:
                while controller.manager.active() and time.monotonic() < deadline:
                    time.sleep(0.01)
                signaled = kernel.WaitForSingleObject(handle, 0) == 0
                immediate = child.is_running()
                record = {
                    "attempt": attempt,
                    "pid": child.pid,
                    "signaled_at_stopped": signaled,
                    "psutil_is_running_at_stopped": immediate,
                }
                if immediate:
                    try:
                        record["process"] = child.as_dict(
                            attrs=["pid", "name", "create_time", "status"]
                        )
                    except psutil.NoSuchProcess:
                        record["process"] = "gone during inspection"
                child.wait(timeout=3)
                record["gone_after_wait"] = not child.is_running()
                records.append(record)
            finally:
                kernel.CloseHandle(handle)
    finally:
        controller.manager.shutdown()
        for handler in controller.logger.handlers[:]:
            handler.close()
out = (
    Path(__file__).resolve().parent.parent
    / "artifacts"
    / "migration"
    / "cleanup-diagnostic.json"
)
out.write_text(json.dumps(records, indent=2), encoding="utf-8")
print(json.dumps(records, indent=2))
if not all(r["signaled_at_stopped"] and r["gone_after_wait"] for r in records):
    raise SystemExit(1)
