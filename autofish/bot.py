"""State machine bot memancing (template matching, tanpa OCR).

Inti alur berasal dari macro-sanandreas: prompt mini-game dicek paling awal,
lalu bar MEMANCING/IKAN MENGGIGIT, lalu buka inventaris lewat chat.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass

import cv2
import numpy as np

from . import geometry, winput
from .calibration import find_profile, point_from_profile
from .config import DEFAULT_CONFIG as DEFAULT_CONFIG
from .vision import (
    match_variants,
    read_prompt_key,
    read_template,
    rel_map,
    scaled_variants,
    to_gray,
    variants_for,
)

# Semua koordinat template/ROI diukur pada frame referensi 1918x1078.
REF_W, REF_H = 1918, 1078

ROIS = {
    "bar": (0.300, 0.790, 0.545, 0.880),      # judul bar MEMANCING / IKAN MENGGIGIT!
    "key": (0.360, 0.900, 0.540, 0.970),      # blok "[ KEY ]" di baris prompt
    "title": (0.100, 0.200, 0.450, 0.350),    # judul panel "Robertson Wilson"
    "bait": (0.180, 0.290, 0.510, 0.790),     # label umpan di dalam grid
    "use": (0.450, 0.380, 0.700, 0.660),      # tombol menu merah "Gunakan"
}

# Kotak chat input (untuk tahu apakah chat masih terbuka saat mengulang).

# Offset titik klik sel umpan dari pojok kiri-atas template label (skala REF).
BAIT_DX, BAIT_DY = 50.0, 55.0
# Koordinat cadangan bila template label / tombol tidak ditemukan (fraksi layar).
FALLBACK_BAIT = (0.2853, 0.3636)
FALLBACK_USE = (0.5881, 0.4981)


@dataclass
class RunResult:
    mode: str
    ok: bool
    reason: str = ""
    cycles: int = 0
    catches: int = 0
    presses: int = 0
    failures: int = 0
    error: str | None = None
    cancelled: bool = False
    overlay_path: str = ""
    profile_key: str = ""


class NullActuator:
    """Untuk uji replay: hanya mencatat aksi."""

    def __init__(self, bot):
        self.bot = bot

    def press_key(self, name, hold=0.055):
        self.bot.actions.append((round(self.bot.clock(), 2), "key", name))

    def click(self, x, y, hold=0.045):
        self.bot.actions.append((round(self.bot.clock(), 2), "click", int(x), int(y)))


class LiveActuator:
    """Kirim input sungguhan; koordinat bot relatif area client game."""

    def __init__(self, bot):
        self.bot = bot

    def _focus_ok(self) -> bool:
        probe = getattr(self.bot, "focus_probe", None)
        if not callable(probe):
            return True
        try:
            return bool(probe())
        except Exception:
            return False

    def press_key(self, name, hold=0.055):
        if not self._focus_ok():
            return
        winput.send_key(name, hold)
        self.bot.actions.append((round(self.bot.clock(), 2), "key", name))

    def click(self, x, y, hold=0.045):
        if not self._focus_ok():
            return
        ox, oy = self.bot.client_origin
        winput.send_click(ox + x, oy + y, hold, self.bot.mouse_settle)
        self.bot.actions.append((round(self.bot.clock(), 2), "click", int(x), int(y)))


class Bot:
    IDLE, OPENING, INVENTORY, PENDING, CASTING, BITE, COOLDOWN = (
        "IDLE", "OPENING", "INVENTORY", "PENDING", "CASTING", "BITE", "COOLDOWN")

    # Alias untuk API lama Hub dan tes yang masih memakai nama fase rinci.
    OPEN_INV = OPENING
    WAIT_INV_READY = INVENTORY
    SELECT_WORM = INVENTORY
    VERIFY_WORM = INVENTORY
    CLICK_USE = INVENTORY
    VERIFY_USE = INVENTORY
    WAIT_BITE = PENDING
    POST_FISH_ALT = BITE
    POST_FISH_N = BITE
    POST_FISH_Y = BITE
    VERIFY_RESET = COOLDOWN
    RECAST = IDLE

    def __init__(self, cfg: dict, actuator=None, clock=None, quiet=False, log=None):
        self.cfg = cfg
        self.W = self.H = 0
        self.sx = self.sy = 1.0
        self.roi = {}
        self.clock = clock or time.monotonic
        self.act = actuator or LiveActuator(self)
        self.quiet = quiet
        self._log = log or (lambda msg: print(msg, flush=True))
        self.client_origin = (0, 0)
        self.mouse_settle = float(cfg.get("mouse_move_settle_ms", 60)) / 1000.0
        self.key_gap = float(cfg.get("key_gap_ms", 110)) / 1000.0
        self.latency_scale = 1.0
        self.debug_sink = None
        self.prompt_crop_hook = None
        self.save_prompt_crop = None
        self.focus_probe = None
        self._last_frame = None
        self._last_prompt_result = None
        self.last_layout = None
        self.last_bait_point = None
        self.last_use_point = None
        self._layout_ready = False
        self._last_gray = None
        self._ref_cache = None
        self._focus_lost_at = None

        self.thr = float(cfg.get("match_threshold", 0.70))

        self.base = {
            "bar_memancing": read_template("bar_memancing"),
            "bar_menggigit": read_template("bar_menggigit"),
            "inv_title": read_template("inv_title"),
            "use": read_template("inv_gunakan"),
        }
        bait_name = str(cfg.get("bait_label", "Cacing")).strip().lower() or "cacing"
        self.bait_asset = "bait_" + bait_name
        try:
            self.base["bait"] = read_template(self.bait_asset)
        except (RuntimeError, ValueError):
            self.log("Template %s tidak ada - pakai bait_cacing" % self.bait_asset)
            self.bait_asset = "bait_cacing"
            self.base["bait"] = read_template("bait_cacing")
        self.key_pool = []
        self.base_keys = {}
        for k in cfg.get("key_pool", ["N", "Y", "ALT"]):
            nm = str(k).upper()
            if nm in self.base_keys:
                continue
            try:
                tpl = read_template("key_" + nm.lower())
            except (RuntimeError, ValueError):
                self.log("Template tombol %s tidak ada - dilewati" % nm)
                continue
            self.base_keys[nm] = tpl
            self.key_pool.append(nm)
        if not self.key_pool:
            for nm in ("N", "Y", "ALT"):
                self.base_keys[nm] = read_template("key_" + nm.lower())
                self.key_pool.append(nm)

        c = cfg
        self.key_hold = c.get("key_hold_ms", 55) / 1000.0
        self.t_delay = c.get("chat_t_delay_ms", 300) / 1000.0
        self.char_delay = c.get("chat_char_delay_ms", 130) / 1000.0
        self.enter_delay = c.get("chat_enter_delay_ms", 480) / 1000.0
        # urutan tombol buka inventaris: T, "/", isi inventory_command, Enter
        self.open_seq = [("t", 0.0), ("/", self.t_delay)]
        for ch in str(c.get("inventory_command", "i") or ""):
            self.open_seq.append(("SPACE" if ch == " " else ch, self.char_delay))
        self.open_seq.append(("ENTER", self.enter_delay))
        self.open_attempts = max(1, int(c.get("open_attempts", 3)))
        self.open_timeout = c.get("open_timeout_ms", 1800) / 1000.0
        self.reset_delay = c.get("reset_delay_ms", 350) / 1000.0
        self.bait_delay = c.get("bait_click_delay_ms", 280) / 1000.0
        self.use_retry = c.get("use_retry_ms", 1500) / 1000.0
        self.inv_ready_timeout = c.get("inv_ready_timeout_ms", 8000) / 1000.0
        self.worm_verify = c.get("worm_verify_timeout_ms", 700) / 1000.0
        self.worm_retries = max(0, int(c.get("worm_select_retries", 2)))
        self.retry_same = c.get("retry_same_key_ms", 550) / 1000.0
        self.retry_max = max(0, min(10, int(c.get("key_retry_max", 3))))
        self.retry_backoff = c.get("key_retry_backoff_ms", 350) / 1000.0
        self.retry_max_interval = c.get("key_retry_max_interval_ms", 2000) / 1000.0
        self.key_stuck_reset = c.get("key_stuck_reset_ms", 1500) / 1000.0
        self.bite_gap = c.get("bite_end_gap_ms", 450) / 1000.0
        self.pending_timeout = c.get("pending_timeout_ms", 3000) / 1000.0
        self.cast_loss = c.get("cast_loss_timeout_ms", 800) / 1000.0
        self.after_catch = c.get("after_catch_delay_ms", 1500) / 1000.0
        self.idle_delay = c.get("idle_delay_ms", 300) / 1000.0
        self.fail_pause = c.get("fail_retry_delay_ms", 900) / 1000.0
        self.max_fail = int(c.get("max_failed_cycles", 4))

        self.phase = self.IDLE
        self.phase_time = self.clock()
        self.open_idx = 0
        self.open_wait = False
        self.stage_time = 0.0
        self.attempts = 0
        self.inv_step = None
        self.inv_step_time = 0.0
        self.inv_title_seen = -10.0
        self.inv_bait_point = None
        self.inv_select_retries = 0
        self.inv_ready_logged = False
        self.inv_use_point = None
        self.inv_use_retries = 0
        self.inv_use_clicked = False
        self.cur_key = None
        self.last_press = -10.0
        self.last_press_start = -10.0
        self.key_retry_count = 0
        self.key_stuck_until = 0.0
        self.key_retry_exhausted = False
        self.key_unchanged_count = 0
        self.key_debug_saved = False
        self.last_bar = -10.0
        self.last_bite = -10.0

        self.actions = []
        self.press_log = []
        self.cycle_count = 0
        self.catches = 0
        self.key_presses = 0
        self.cycle_failures = 0
        self.last_failure = ""
        self.paused = False
        self.stopped = False
        self.stop_ok = True
        self.stop_reason = ""
        self.debug = {"ticks": 0}
        self.prepare(REF_W, REF_H)

    # ---- persiapan skala/resolusi --------------------------------------
    def prepare(self, W: int, H: int):
        self.W, self.H = int(W), int(H)
        self.roi = {k: (int(v[0] * W), int(v[1] * H), int(v[2] * W), int(v[3] * H))
                    for k, v in ROIS.items()}
        self.roi_candidates = {
            name: geometry.roi_candidates(name, self.W, self.H)
            for name in ("bar", "prompt", "bait", "use", "title")
        }
        self.scales = geometry.hud_scales(
            self.W, self.H, self.cfg.get("widescreen", "auto")
        )
        # Skala utama HUD mengikuti tinggi layar (seragam), bukan rasio
        # lebar/tinggi frame referensi. Kandidat widescreen tetap disertakan
        # lewat variants_for() di bawah.
        self.sx, self.sy = self.scales[0]
        self.metrics = geometry.client_metrics(
            self.W, self.H, self.cfg.get("widescreen", "auto")
        )
        self.aspect_bucket = self.metrics["bucket"]
        self.profile_key = geometry.profile_key(
            self.W, self.H, self.cfg.get("widescreen", "auto")
        )
        found = find_profile(
            self.cfg.get("calibration_profiles", {}),
            self.W,
            self.H,
            self.cfg.get("widescreen", "auto"),
        )
        self.profile_entry = found[1] if found else None
        # Varian utama memakai skala HUD seragam (tinggi layar) saja. Kandidat
        # stretched widescreen tetap tersedia lewat self.scales untuk kalibrasi,
        # tetapi tidak dipakai untuk pencocokan huruf karena varian stretched
        # bisa terbaca sebagai huruf lain (mis. ALT terbaca N).
        primary_scale = [self.scales[0]]
        self.var = {
            name: variants_for(base, primary_scale)
            for name, base in self.base.items()
        }
        self.var_keys = {
            nm: variants_for(t, primary_scale)
            for nm, t in self.base_keys.items()
        }
        # Template asli (skala referensi) untuk pencocokan pada ROI yang
        # dinormalkan kembali ke 1918x1078. Menjaga ketajaman template saat
        # resolusi game lebih kecil dari referensi.
        self.var_ref = {name: scaled_variants(base, 1.0, 1.0, factors=(1.0,))
                        for name, base in self.base.items()}
        self.var_ref_keys = {nm: scaled_variants(t, 1.0, 1.0, factors=(1.0,))
                             for nm, t in self.base_keys.items()}
        self.key_templates = {
            nm: self.base_keys[nm] for nm in self.key_pool if nm in self.base_keys
        }
        # Prompt HUD nyata di 4:3 direntangkan mengikuti lebar frame
        # (1280/1918 x 1024/1078), sedangkan HUD lain mengikuti tinggi.
        # Coba skala seragam dulu, lalu skala frame penuh dan kandidat
        # widescreen; urutan ini menjaga kompatibilitas semua resolusi.
        prompt_pairs = []
        seen_pairs = set()
        candidates = [
            (self.sy, self.sy),
            (self.W / float(REF_W), self.H / float(REF_H)),
            *self.scales,
        ]
        for px, py in candidates:
            if px <= 0 or py <= 0:
                continue
            pair_key = (round(float(px), 4), round(float(py), 4))
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)
            prompt_pairs.append((float(px), float(py)))
        self.prompt_scales = tuple(prompt_pairs) or ((1.0, 1.0),)
        self._ref_cache = None

    # ---- log ----------------------------------------------------------
    def log(self, msg: str):
        if not self.quiet:
            self._log("[%s] %s" % (time.strftime("%H:%M:%S"), msg))

    def set_phase(self, phase: str, now: float, msg: str | None = None):
        if phase != self.phase:
            self.phase = phase
            self.phase_time = now
            if msg:
                self.log(msg)

    def stop(self, reason: str, ok: bool = True):
        if self.stopped:
            return
        self.stopped = True
        self.stop_ok = ok
        self.stop_reason = reason
        self.log("BERHENTI: " + reason)

    def handle_focus_loss(self, now: float):
        """Catat awal kehilangan fokus tanpa membuat timer fase ikut habis."""
        if self._focus_lost_at is None:
            self._focus_lost_at = now

    def handle_focus_regained(self, now: float):
        if self._focus_lost_at is None:
            return
        paused = max(0.0, now - self._focus_lost_at)
        self._focus_lost_at = None
        for name in (
            "phase_time",
            "stage_time",
            "inv_step_time",
            "inv_title_seen",
            "last_press",
            "last_press_start",
            "last_bar",
            "last_bite",
        ):
            value = getattr(self, name, None)
            if isinstance(value, (int, float)) and value >= 0:
                setattr(self, name, value + paused)
        # 0 pada key_stuck_until berarti tidak ada jeda macet aktif; jangan
        # digeser karena akan terlihat seperti jeda baru setelah fokus pulih.
        if self.key_stuck_until > 0:
            self.key_stuck_until += paused
        # Izinkan retry lagi setelah fokus kembali, tetapi pertahankan cur_key
        # agar tombol yang sama tidak langsung ditekan ulang saat fokus pulih.
        self.key_retry_count = 0
        self.key_retry_exhausted = False

    def save_diagnostics(self) -> str:
        info = {
            "phase": self.phase,
            "cycles": self.cycle_count,
            "catches": self.catches,
            "presses": self.key_presses,
            "failures": self.cycle_failures,
            "last_failure": self.last_failure,
            "ticks": self.debug.get("ticks", 0),
            "profile": self.profile_key,
        }
        return json.dumps(info, ensure_ascii=False, sort_keys=True)

    # ---- pencocokan template ------------------------------------------
    def _roi_rel(self, gray: np.ndarray, roi_key: str, margin: int = 8) -> np.ndarray:
        x0, y0, x1, y1 = self.roi[roi_key]
        hh, ww = gray.shape[:2]
        ex0, ey0 = max(0, x0 - margin), max(0, y0 - margin)
        ex1, ey1 = min(ww, x1 + margin), min(hh, y1 + margin)
        rel = rel_map(gray[ey0:ey1, ex0:ex1])
        return rel[y0 - ey0:y1 - ey0, x0 - ex0:x1 - ex0]

    def _roi_raw(self, gray: np.ndarray, roi_key: str) -> np.ndarray:
        x0, y0, x1, y1 = self.roi[roi_key]
        return np.ascontiguousarray(gray[y0:y1, x0:x1])

    def _ref_crop(self, gray: np.ndarray, roi_key: str, margin: int = 8) -> np.ndarray:
        cache_key = (roi_key, "crop")
        if self._ref_cache is not None and cache_key in self._ref_cache:
            return self._ref_cache[cache_key]
        x0, y0, x1, y1 = self.roi[roi_key]
        hh, ww = gray.shape[:2]
        ex0, ey0 = max(0, x0 - margin), max(0, y0 - margin)
        ex1, ey1 = min(ww, x1 + margin), min(hh, y1 + margin)
        crop = gray[ey0:ey1, ex0:ex1]
        fw = REF_W / float(max(1, self.W))
        fh = REF_H / float(max(1, self.H))
        crop = cv2.resize(
            np.ascontiguousarray(crop),
            (
                max(4, int(round(crop.shape[1] * fw))),
                max(4, int(round(crop.shape[0] * fh))),
            ),
            interpolation=cv2.INTER_CUBIC,
        )
        if self._ref_cache is None:
            self._ref_cache = {}
        self._ref_cache[cache_key] = crop
        return crop

    def _roi_ref(self, gray: np.ndarray, roi_key: str, rel: bool = True,
                 margin: int = 8) -> np.ndarray:
        """ROI yang diskalakan balik ke resolusi referensi 1918x1078.

        Game merender HUD dan panel SA-MP mengikuti lebar dan tinggi layar.
        Pada resolusi kecil, template yang diperkecil kehilangan detail. Dengan
        membesarkan ROI (bukan mengecilkan template), template tetap tajam dan
        skor pencocokan stabil di 4:3 maupun 16:9.
        """
        cache_key = (roi_key, rel)
        if self._ref_cache is not None and cache_key in self._ref_cache:
            return self._ref_cache[cache_key]
        crop = self._ref_crop(gray, roi_key, margin)
        arr = rel_map(crop) if rel else crop
        x0, y0, x1, y1 = self.roi[roi_key]
        fw = REF_W / float(max(1, self.W))
        fh = REF_H / float(max(1, self.H))
        ex0 = max(0, x0 - margin)
        ey0 = max(0, y0 - margin)
        mx = int(round((x0 - ex0) * fw))
        my = int(round((y0 - ey0) * fh))
        mw = max(4, int(round((x1 - x0) * fw)))
        mh = max(4, int(round((y1 - y0) * fh)))
        out = arr[my:my + mh, mx:mx + mw]
        if self._ref_cache is None:
            self._ref_cache = {}
        self._ref_cache[cache_key] = out
        return out

    def _best_match(self, gray: np.ndarray, roi_key: str, variants,
                    ref_variants=None):
        """Cocokkan template di peta kontras dan frame mentah.

        Template lama macro-sanandreas lebih dekat ke frame mentah, sedangkan
        template hasil rekaman baru lebih stabil di peta kontras. Memakai skor
        terbaik dari keduanya membuat kedua sumber template tetap terbaca.
        Bila resolusi berbeda dari referensi, ROI juga dinormalkan dan dicocokkan
        dengan template asli supaya skor tidak turun karena template mengecil.
        """
        x0, y0, _, _ = self.roi[roi_key]
        scaled = abs(self.sx - 1.0) > 0.02 or abs(self.sy - 1.0) > 0.02
        best = None
        early = max(self.thr + 0.12, 0.82)
        if ref_variants is not None and scaled:
            fw = REF_W / float(max(1, self.W))
            fh = REF_H / float(max(1, self.H))
            for rel in (True, False):
                found = match_variants(
                    self._roi_ref(gray, roi_key, rel), ref_variants
                )
                if found is not None and (best is None or found[0] > best[0]):
                    score, lx, ly, f, tw, th = found
                    best = (score, lx / fw, ly / fh, f, tw / fw, th / fh)
                if best is not None and best[0] >= early:
                    break
        if best is None or best[0] < early:
            for roi in (self._roi_rel(gray, roi_key), self._roi_raw(gray, roi_key)):
                found = match_variants(roi, variants)
                if found is not None and (best is None or found[0] > best[0]):
                    best = found
                if best is not None and best[0] >= early:
                    break
        if best is None or best[0] < self.thr:
            return None
        score, lx, ly, f, tw, th = best
        return {"score": score, "x": x0 + lx, "y": y0 + ly, "f": f, "w": tw, "h": th}

    def _match(self, gray: np.ndarray, roi_key: str, variants, ref_variants=None):
        return self._best_match(gray, roi_key, variants, ref_variants)

    def _match_title(self, gray):
        return self._match(gray, "title", self.var["inv_title"],
                           self.var_ref["inv_title"])

    def _match_bar(self, gray):
        """Return 'mem', 'bite', atau None."""
        best = None
        for name, key in (("mem", "bar_memancing"), ("bite", "bar_menggigit")):
            m = self._best_match(gray, "bar", self.var[key], self.var_ref[key])
            if m is not None and (best is None or m["score"] > best[0]):
                best = (m["score"], name)
        return best[1] if best else None

    def _match_key(self, gray):
        """Return (nama_tombol, skor) atau (None, 0).

        Memakai pembaca prompt berlapis (masked rel-map + rel-map + tepi)
        dengan ambang skor, margin, dan kontras. Bila prompt tidak terbaca
        dengan yakin, hasil None dipakai agar bot tidak menebak tombol.
        """
        self._last_prompt_result = None
        templates = getattr(self, "key_templates", None)
        if not self.var_keys or not templates:
            return None, 0.0
        result = read_prompt_key(
            gray,
            templates,
            roi=self.roi.get("key"),
            scale_pairs=getattr(self, "prompt_scales", ((1.0, 1.0),)),
            threshold=self.thr,
        )
        if result is None:
            return None, 0.0
        self._last_prompt_result = result
        return result.key, result.score

    def _chat_box_open(self, gray: np.ndarray) -> bool:
        """Deteksi kotak input chat: pita gelap panjang yang diapit garis terang.

        Posisi vertikal kotak chat bergeser mengikuti resolusi dan HUD SA-MP,
        jadi tidak memakai koordinat fraksi tetap. Cukup cari pita gelap
        horizontal di area kiri-atas layar yang punya garis terang di atas dan
        bawahnya.
        """
        H, W = gray.shape[:2]
        xa, xb = int(0.05 * W), int(0.36 * W)
        if xb - xa < 20:
            return False
        y0, y1 = int(0.14 * H), int(0.38 * H)
        strip = gray[y0:y1, xa:xb]
        if strip.size == 0:
            return False
        dark_rows = (strip < 26).mean(axis=1) >= 0.90
        bright_rows = (strip >= 110).mean(axis=1)
        min_len = max(6, int(0.012 * H))
        max_len = max(min_len + 1, int(0.08 * H))
        start = None
        for i, is_dark in enumerate(dark_rows):
            if is_dark and start is None:
                start = i
            elif not is_dark and start is not None:
                if self._chat_band_bordered(start, i, bright_rows, min_len, max_len):
                    return True
                start = None
        if start is not None:
            return self._chat_band_bordered(
                start, len(dark_rows), bright_rows, min_len, max_len
            )
        return False

    @staticmethod
    def _chat_band_bordered(start, end, bright_rows, min_len, max_len) -> bool:
        length = end - start
        if not min_len <= length <= max_len:
            return False
        top = bright_rows[max(0, start - 5):max(0, start - 1)]
        bot = bright_rows[min(len(bright_rows), end):min(len(bright_rows), end + 5)]
        top_b = float(top.max()) if len(top) else 0.0
        bot_b = float(bot.max()) if len(bot) else 0.0
        return top_b >= 0.50 and bot_b >= 0.50

    # ---- aksi ----------------------------------------------------------
    def _press(self, key: str, now: float):
        self.act.press_key(key, self.key_hold)
        self.last_press_start = now
        self.last_press = now + self.key_hold
        self.key_presses += 1
        self.press_log.append((now, key))

    def _fail_cycle(self, now: float, reason: str):
        self.cycle_failures += 1
        self.last_failure = reason
        self.log("Gagal (%dx): %s" % (self.cycle_failures, reason))
        self.set_phase(self.IDLE, now)
        # tunggu fail_pause sebelum siklus berikutnya
        self.phase_time = now - self.idle_delay + self.fail_pause

    # ---- mini-game -----------------------------------------------------
    def _clear_key_retry(self):
        self.key_retry_count = 0
        self.key_stuck_until = 0.0
        self.key_retry_exhausted = False

    def _reset_key_tracking(self):
        self._clear_key_retry()
        self.key_unchanged_count = 0
        self.key_debug_saved = False

    def _save_key_stuck_crop(self, frame, gray, now) -> str:
        """Simpan crop prompt macet dengan aman; tidak pernah melempar error."""
        if frame is None:
            frame = self._last_frame
        if gray is None:
            gray = self._last_gray
        if frame is None and gray is None:
            self.log("Crop prompt macet gagal: frame tidak tersedia")
            return ""
        try:
            from .paths import debug_dir

            folder = debug_dir()
            folder.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            self.log("Crop prompt macet gagal: folder debug (%r)" % (exc,))
            return ""
        stamp = time.strftime("%Y%m%d_%H%M%S")
        millis = int((max(0.0, float(now)) % 1.0) * 1000)
        name = "key_stuck_%s_%03d" % (stamp, millis)
        roi = self.roi.get("key")
        path = None
        hooks = [
            getattr(self, "prompt_crop_hook", None),
            getattr(self, "save_prompt_crop", None),
            getattr(self.debug_sink, "save_prompt_crop", None),
        ]
        for hook in hooks:
            if not callable(hook):
                continue
            try:
                path = hook(frame, gray, roi, str(folder), name)
            except TypeError:
                try:
                    path = hook(
                        frame=frame, gray=gray, roi=roi, out_dir=str(folder), name=name
                    )
                except Exception:
                    path = None
            except Exception:
                path = None
            if path:
                break
        if not path:
            try:
                from .vision import save_prompt_crop

                path = save_prompt_crop(
                    frame,
                    gray,
                    roi,
                    str(folder),
                    name,
                    result=getattr(self, "_last_prompt_result", None),
                )
            except Exception:
                path = None
        if not path:
            try:
                image = frame if frame is not None else gray
                arr = np.asarray(image)
                if arr.ndim == 2:
                    arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2RGB)
                if roi is not None:
                    x0, y0, x1, y1 = roi
                    arr = arr[y0:y1, x0:x1]
                if arr.size:
                    if arr.ndim == 3 and arr.shape[2] >= 3:
                        out = cv2.cvtColor(
                            np.ascontiguousarray(arr[..., :3]), cv2.COLOR_RGB2BGR
                        )
                    else:
                        out = np.ascontiguousarray(arr)
                    target = folder / (name + ".png")
                    if cv2.imwrite(str(target), out):
                        path = str(target)
            except Exception:
                path = None
        if path:
            self.log("Crop prompt macet disimpan: %s" % path)
            return str(path)
        self.log("Crop prompt macet gagal disimpan")
        return ""

    def _note_key_unchanged(self, key: str, now: float, frame, gray):
        self.key_unchanged_count += 1
        self.log("Tekan ulang [ %s ] (belum berganti)" % key)
        if self.key_unchanged_count >= 3 and not self.key_debug_saved:
            if self._save_key_stuck_crop(frame, gray, now):
                self.key_debug_saved = True

    def _on_key_prompt(self, now: float, key: str, score: float,
                       frame=None, gray=None):
        if self.phase != self.BITE:
            self.set_phase(self.BITE, now, "Ikan menggigit! (tekan tombol sesuai prompt)")
            self.cur_key = None
            self.last_press = -10.0
            self.last_press_start = -10.0
            self._reset_key_tracking()
        self.last_bite = now
        self.last_bar = now
        if key != self.cur_key:
            # Hormati key_gap antar-tekanan; toleransi kecil untuk jitter polling.
            if (
                self.cur_key is not None
                and now - self.last_press_start + 0.02 < self.key_gap
            ):
                return
            self.cur_key = key
            self._reset_key_tracking()
            self._press(key, now)
            self.log("Tekan [ %s ] (mini-game #%d, tekanan ke-%d)" % (
                key, self.catches + 1, self.key_presses))
            return
        if self.key_retry_exhausted:
            return
        if self.key_stuck_until > 0.0:
            if now < self.key_stuck_until:
                return
            # Setelah jeda panjang: reset hitungan dan coba sekali lagi.
            self._clear_key_retry()
            self.log("Reset tombol macet [ %s ] -> coba tekan sekali lagi" % key)
            self.key_retry_exhausted = True
            self._press(key, now)
            self._note_key_unchanged(key, now, frame, gray)
            return
        if self.key_retry_count >= self.retry_max:
            self.key_stuck_until = now + self.key_stuck_reset
            self.log(
                "Batas tekan ulang [ %s ] tercapai (%d/%d) - jeda %.2f dtk"
                % (key, self.key_retry_count, self.retry_max, self.key_stuck_reset)
            )
            return
        interval = min(
            self.retry_same + self.key_retry_count * self.retry_backoff,
            self.retry_max_interval,
        )
        if (
            now - self.last_press >= interval
            and now - self.last_press_start >= max(interval, self.key_gap)
        ):
            # tombol belum berganti -> kemungkinan tekanan sebelumnya tidak masuk
            self._press(key, now)
            self.key_retry_count += 1
            self._note_key_unchanged(key, now, frame, gray)
            if self.key_retry_count >= self.retry_max:
                self.key_stuck_until = now + self.key_stuck_reset
                self.log(
                    "Batas tekan ulang [ %s ] tercapai (%d/%d) - jeda %.2f dtk"
                    % (
                        key,
                        self.key_retry_count,
                        self.retry_max,
                        self.key_stuck_reset,
                    )
                )
            else:
                next_interval = min(
                    self.retry_same + self.key_retry_count * self.retry_backoff,
                    self.retry_max_interval,
                )
                self.log(
                    "Backoff tekan ulang [ %s ]: jeda %.2f dtk (retry %d/%d)"
                    % (key, next_interval, self.key_retry_count, self.retry_max)
                )

    # ---- buka inventaris lewat chat ------------------------------------
    def _begin_cycle(self, now: float):
        self.cycle_count += 1
        self.attempts = 0
        self.set_phase(self.OPENING, now)
        self.open_idx = 0
        self.open_wait = False
        self.stage_time = now
        self.log("Siklus #%d: buka inventaris (\"/%s\") -> pakai umpan" % (
            self.cycle_count, self.cfg.get("inventory_command", "i")))

    def _enter_inventory(self, now: float):
        self.set_phase(self.INVENTORY, now, "Inventaris terbuka -> klik Cacing + Gunakan")
        self.inv_title_seen = now
        self.inv_step = "BAIT"
        self.inv_step_time = now
        self.inv_bait_point = None
        self.inv_select_retries = 0
        self.inv_ready_logged = False
        self.inv_use_clicked = False
        self.inv_use_point = None
        self.inv_use_retries = 0

    def _opening_step(self, now: float, gray: np.ndarray):
        # panel bisa terbuka terlambat (mis. game lambat) -> jangan kirim ulang
        # rangkaian chat ke panel yang sudah terbuka
        if self._match_title(gray) is not None:
            self._enter_inventory(now)
            return
        # fase tunggu panel (setelah Enter)
        if self.open_wait:
            if now - self.stage_time >= self.open_timeout:
                self.attempts += 1
                if self.attempts >= self.open_attempts:
                    self._fail_cycle(now, "inventaris tidak terbuka setelah %d percobaan" % self.attempts)
                    return
                box_open = self._chat_box_open(gray)
                self.log("Inventaris belum terbuka (chat %s) -> ulangi buka chat (%d/%d)" % (
                    "masih terbuka" if box_open else "tertutup", self.attempts + 1, self.open_attempts))
                if box_open:
                    self.act.press_key("ESC", self.key_hold)
                self.open_wait = False
                self.open_idx = -1
                self.stage_time = now
            return

        # jeda setelah ESC sebelum mengetik ulang
        if self.open_idx < 0:
            if now - self.stage_time >= self.reset_delay:
                self.open_idx = 0
                self.stage_time = now
            return

        # kirim tombol berikutnya sesuai jadwal
        if self.open_idx < len(self.open_seq):
            key, delay = self.open_seq[self.open_idx]
            if now - self.stage_time >= delay:
                self.act.press_key(key, self.key_hold)
                self.open_idx += 1
                self.stage_time = now
                if self.open_idx >= len(self.open_seq):
                    self.open_wait = True

    # ---- inventaris ----------------------------------------------------
    def _locate_bait(self, gray: np.ndarray):
        point = point_from_profile(self.profile_entry, "bait", self.W, self.H)
        if point is not None:
            self.last_bait_point = point
            return point[0], point[1], 0.82
        if self.last_layout is not None and len(self.last_layout.cells) > 1:
            x, y, w, h = self.last_layout.cells[1]
            point = (x + w / 2.0, y + h / 2.0)
            self.last_bait_point = point
            return point[0], point[1], 0.82
        m = self._match(gray, "bait", self.var["bait"], self.var_ref["bait"])
        if m is not None:
            base_h, base_w = self.base["bait"].shape[:2]
            fx = m["w"] / float(max(1, base_w)) if m.get("w") else self.sx
            fy = m["h"] / float(max(1, base_h)) if m.get("h") else self.sy
            x = m["x"] + BAIT_DX * fx
            y = m["y"] + BAIT_DY * fy
            self.last_bait_point = (x, y)
            return x, y, m["score"]
        cell = self.cfg.get("bait_cell") or FALLBACK_BAIT
        point = (cell[0] * self.W, cell[1] * self.H)
        self.last_bait_point = point
        self.log("Label %s tidak dikenali (skor rendah) - pakai koordinat cadangan" %
                 self.cfg.get("bait_label", "Cacing"))
        return point[0], point[1], 0.0

    def _locate_use(self, gray: np.ndarray):
        point = point_from_profile(self.profile_entry, "use", self.W, self.H)
        if point is not None:
            self.last_use_point = point
            return point[0], point[1], 0.82
        if self.last_layout is not None and len(self.last_layout.buttons) > 1:
            x, y, w, h = self.last_layout.buttons[1]
            point = (x + w / 2.0, y + h / 2.0)
            self.last_use_point = point
            return point[0], point[1], 0.82
        m = self._match(gray, "use", self.var["use"], self.var_ref["use"])
        if m is not None:
            point = (m["x"] + m["w"] / 2.0, m["y"] + m["h"] / 2.0)
            self.last_use_point = point
            return point[0], point[1], m["score"]
        b = self.cfg.get("use_button") or FALLBACK_USE
        point = (b[0] * self.W, b[1] * self.H)
        self.last_use_point = point
        self.log("Tombol Gunakan tidak dikenali - pakai koordinat cadangan")
        return point[0], point[1], 0.0

    def _bait_selected(self, frame, point) -> bool:
        """True bila sel umpan menampilkan isian cyan tanda terpilih.

        Panel SA-MP ini menggambar sel terpilih dengan latar cyan penuh
        (sekitar RGB 76,155,140). Hover tombol Gunakan juga cyan, jadi yang
        diperiksa hanya area sel umpan di sekitar titik klik.
        """
        if point is None or frame is None:
            return False
        if getattr(frame, "ndim", 0) != 3 or frame.shape[2] < 3:
            return False
        H, W = frame.shape[:2]
        hw = max(4, int(round(0.030 * W)))
        hh = max(4, int(round(0.052 * H)))
        cx, cy = int(round(point[0])), int(round(point[1]))
        x0, x1 = max(0, cx - hw), min(W, cx + hw)
        y0, y1 = max(0, cy - hh), min(H, cy + hh)
        if x1 - x0 < 4 or y1 - y0 < 4:
            return False
        region = frame[y0:y1, x0:x1, :3].astype(np.int16)
        r, g, b = region[..., 0], region[..., 1], region[..., 2]
        mask = (
            (g > 120)
            & (b > 110)
            & (r < 120)
            & ((g - r) > 35)
            & ((b - r) > 25)
        )
        return float(mask.mean()) >= 0.20

    def _inventory_step(self, now: float, gray: np.ndarray, frame=None):
        if self.inv_step == "BAIT":
            x, y, sc = self._locate_bait(gray)
            if sc <= 0.0 and now - self.inv_step_time < self.inv_ready_timeout:
                if not self.inv_ready_logged:
                    self.log("Inventaris terbuka, menunggu label Cacing terbaca...")
                    self.inv_ready_logged = True
                return
            self.act.click(x, y)
            self.inv_bait_point = (x, y)
            self.inv_select_retries = 0
            self.inv_use_clicked = False
            self.inv_use_retries = 0
            if sc:
                self.log("Klik Cacing di (%d, %d) skor %.2f" % (int(x), int(y), sc))
            self.inv_step = "SELECT"
            self.inv_step_time = now
        elif self.inv_step == "SELECT":
            if self._bait_selected(frame, self.inv_bait_point):
                self.inv_step = "USE"
                self.inv_step_time = now
                self.log("Cacing terpilih -> klik Gunakan")
                return
            if now - self.inv_step_time >= self.worm_verify:
                if self.inv_select_retries < self.worm_retries:
                    self.inv_select_retries += 1
                    self.act.click(self.inv_bait_point[0], self.inv_bait_point[1])
                    self.inv_step_time = now
                    self.log(
                        "Cacing belum terlihat terpilih -> klik ulang Cacing (%d)"
                        % self.inv_select_retries
                    )
                else:
                    self._fail_cycle(now, "Cacing tidak terpilih setelah diklik")
        elif self.inv_step == "USE":
            if not self._bait_selected(frame, self.inv_bait_point):
                if self.inv_select_retries < self.worm_retries:
                    self.inv_select_retries += 1
                    self.act.click(self.inv_bait_point[0], self.inv_bait_point[1])
                    self.inv_step = "SELECT"
                    self.inv_step_time = now
                    self.log(
                        "Pilihan Cacing hilang -> klik ulang Cacing (%d)"
                        % self.inv_select_retries
                    )
                else:
                    self._fail_cycle(now, "Cacing tidak terpilih lagi sebelum Gunakan")
                return
            if now - self.inv_step_time >= self.bait_delay:
                x, y, sc = self._locate_use(gray)
                self.act.click(x, y)
                self.inv_use_point = (x, y)
                self.inv_use_clicked = True
                self.inv_step = "WAIT_CLOSE"
                self.inv_step_time = now
                if sc:
                    self.log("Klik Gunakan di (%d, %d) skor %.2f" % (int(x), int(y), sc))
        elif self.inv_step == "WAIT_CLOSE":
            if now - self.inv_step_time >= self.use_retry:
                if not self._bait_selected(frame, self.inv_bait_point):
                    if self.inv_select_retries < self.worm_retries:
                        self.inv_select_retries += 1
                        self.inv_use_clicked = False
                        self.act.click(self.inv_bait_point[0], self.inv_bait_point[1])
                        self.inv_step = "SELECT"
                        self.inv_step_time = now
                        self.log(
                            "Panel belum tertutup dan Cacing tidak terpilih -> klik ulang Cacing (%d)"
                            % self.inv_select_retries
                        )
                    else:
                        self._fail_cycle(now, "panel tidak tertutup dan Cacing tidak terpilih")
                elif self.inv_use_retries < 2:
                    self.inv_use_retries += 1
                    self.act.click(self.inv_use_point[0], self.inv_use_point[1])
                    self.inv_step_time = now
                    self.log("Panel belum tertutup -> klik Gunakan lagi (%d)" % self.inv_use_retries)
                else:
                    self._fail_cycle(now, "panel tidak tertutup setelah klik Gunakan")

    # ---- satu tick -----------------------------------------------------
    async def tick(self, now: float, frame: np.ndarray):
        if self.stopped:
            return
        if self._focus_lost_at is not None:
            return
        probe = getattr(self, "focus_probe", None)
        if callable(probe):
            try:
                if not probe():
                    return
            except Exception:
                return
        self.debug["ticks"] += 1
        self._ref_cache = None
        H, W = frame.shape[:2]
        if (W, H) != (self.W, self.H):
            self.prepare(W, H)
        gray = to_gray(frame)
        self._last_gray = gray
        self._last_frame = frame
        if self.debug_sink is not None:
            try:
                self.debug_sink(
                    frame,
                    gray,
                    {
                        "layout": self.last_layout,
                        "bait": self.last_bait_point,
                        "use": self.last_use_point,
                        "phase": self.phase,
                        "W": self.W,
                        "H": self.H,
                        "rois": self.roi,
                    },
                )
            except Exception as exc:
                self.log("Overlay debug gagal: %r" % exc)
        phase = self.phase

        # 1) prompt tombol (respons tercepat; dicek di semua fase)
        key, score = self._match_key(gray)
        if key:
            self._on_key_prompt(now, key, score, frame, gray)
            return

        if phase == self.OPENING:
            self._opening_step(now, gray)
            return

        # 2) bar MEMANCING / IKAN MENGGIGIT
        if phase == self.PENDING:
            bar = self._match_bar(gray)
            if bar == "mem":
                self.last_bar = now
                self.set_phase(self.CASTING, now, "Menunggu ikan (bar MEMANCING)")
            elif bar == "bite":
                self.last_bar = now
                self.last_bite = now
                self.set_phase(self.BITE, now, "Ikan menggigit! (tekan tombol sesuai prompt)")
            elif now - self.phase_time > self.pending_timeout:
                self._fail_cycle(now, "bar MEMANCING tidak muncul setelah umpan dipakai")
            return

        if phase == self.CASTING:
            bar = self._match_bar(gray)
            if bar == "mem":
                self.last_bar = now
            elif bar == "bite":
                self.last_bar = now
                self.last_bite = now
                self.set_phase(self.BITE, now, "Ikan menggigit! (tekan tombol sesuai prompt)")
            elif now - self.last_bar > self.cast_loss:
                self._fail_cycle(now, "bar MEMANCING hilang tanpa ikan menggigit")
            return

        if phase == self.BITE:
            bar = self._match_bar(gray)
            if bar is not None:
                self.last_bite = now
                return
            if now - self.last_bite >= self.bite_gap:
                self.catches += 1
                self.cycle_failures = 0
                self.cur_key = None
                self.set_phase(self.COOLDOWN, now, "Mini-game selesai (total %d)" % self.catches)
            return

        if phase == self.COOLDOWN:
            if now - self.phase_time >= self.after_catch:
                self.set_phase(self.IDLE, now)
            return

        # 3) fase inventaris
        if phase == self.INVENTORY:
            if self._match_title(gray) is not None:
                self.inv_title_seen = now
                self._inventory_step(now, gray, frame)
                return
            if now - self.inv_title_seen >= 0.15:
                if self.inv_use_clicked:
                    self.set_phase(self.PENDING, now, "Umpan dipakai -> menunggu bar MEMANCING")
                else:
                    self._fail_cycle(now, "inventaris tertutup sebelum umpan dipakai")
            return

        # 4) IDLE -> mulai siklus baru
        if phase == self.IDLE:
            if not self.cfg.get("cast_enabled", True):
                return
            if now - self.phase_time < self.idle_delay:
                return
            if self.cycle_failures >= self.max_fail:
                self.stop("terlalu banyak siklus gagal (%d) - cek posisi/umpan atau fokus jendela" %
                          self.cycle_failures, ok=False)
                return
            self._begin_cycle(now)
