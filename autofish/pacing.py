"""Penjadwal adaptif berbasis FPS dan waktu proses nyata."""

from __future__ import annotations

import math
import time


def _clamp(value, low: int, high: int, default: int) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return default
    return max(low, min(high, number))


class AdaptivePacer:
    """Hitung jeda antar-tick dan skala timeout dari latensi frame.

    Saat mesin lambat (VMware/RDP), target FPS diturunkan sampai batas min_fps
    dan timeout visual diperpanjang agar tidak gagal karena frame terlambat.
    """

    def __init__(
        self,
        cfg: dict | None = None,
        *,
        target_fps=None,
        min_fps=None,
        clock=None,
    ):
        cfg = cfg if isinstance(cfg, dict) else {}
        tf = _clamp(
            target_fps if target_fps is not None else cfg.get("target_fps", 30),
            5,
            60,
            30,
        )
        mf = _clamp(
            min_fps if min_fps is not None else cfg.get("min_fps", 10),
            2,
            30,
            10,
        )
        self.target_fps = tf
        self.min_fps = min(mf, tf)
        self._clock = clock or time.monotonic
        self._scale = 1.0
        self._work = 0.0

    @property
    def nominal_interval(self) -> float:
        return 1.0 / self.target_fps

    @property
    def max_interval(self) -> float:
        return 1.0 / self.min_fps

    @property
    def timeout_scale(self) -> float:
        return self._scale

    @property
    def last_work(self) -> float:
        return self._work

    def observe(self, work_seconds: float) -> float:
        try:
            work = float(work_seconds)
        except (TypeError, ValueError):
            work = 0.0
        if not math.isfinite(work) or work < 0.0:
            work = 0.0
        work = min(work, 10.0)
        self._work = work
        ratio = work / max(self.nominal_interval, 1e-6)
        target = max(1.0, min(2.5, ratio))
        if target >= self._scale:
            self._scale = self._scale + 0.35 * (target - self._scale)
        else:
            self._scale = self._scale + 0.08 * (target - self._scale)
        self._scale = max(1.0, min(2.5, self._scale))
        if self._scale >= 2.5 - 1e-6:
            self._scale = 2.5
        elif self._scale <= 1.0 + 1e-6:
            self._scale = 1.0
        return self._scale

    def delay(self, work_seconds: float | None = None) -> float:
        if work_seconds is None:
            work = self._work
        else:
            try:
                work = max(0.0, float(work_seconds))
            except (TypeError, ValueError):
                work = 0.0
        interval = self.nominal_interval
        if work > interval:
            interval = min(self.max_interval, max(interval, work * 1.15))
        pause = interval - work
        if pause < 0.004:
            pause = 0.004
        return round(min(pause, self.max_interval), 6)

    def snapshot(self) -> dict:
        return {
            "target_fps": self.target_fps,
            "min_fps": self.min_fps,
            "work": round(self._work, 4),
            "timeout_scale": round(self._scale, 3),
            "delay": self.delay(),
        }
