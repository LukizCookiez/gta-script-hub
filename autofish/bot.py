"""State machine bot memancing dengan deteksi struktural dan profil kalibrasi.

Alur eksplisit::

    IDLE -> OPEN_INV -> WAIT_INV_READY -> SELECT_WORM -> VERIFY_WORM
         -> CLICK_USE -> VERIFY_USE -> WAIT_BITE -> BITE
         -> POST_FISH_ALT -> POST_FISH_N -> POST_FISH_Y -> VERIFY_RESET
         -> RECAST -> IDLE

Semua koordinat disimpan relatif terhadap client area window game (0..1) dan
diubah ke piksel setiap siklus, sehingga resolusi 1024x768 sampai ultrawide
serta DPI scaling tidak membutuhkan angka piksel hardcoded.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import winput
from .calibration import find_profile, point_from_profile
from .config import DEFAULT_CONFIG as DEFAULT_CONFIG
from .paths import debug_dir
from .geometry import (
    BAIT_FALLBACK,
    REF_H,
    REF_W,
    USE_FALLBACK,
    aspect_bucket,
    client_metrics,
    hud_scales,
    roi_candidates,
)
from .vision import (
    action_panel_visible,
    detect_chat_box,
    detect_highlighted_cell,
    detect_inventory_layout,
    match_in_cells,
    match_variants,
    prompt_ink,
    read_template,
    rel_map,
    to_gray,
    variants_for,
)

# Band chat lama (fraksi) dipertahankan untuk deteksi cepat + kompatibilitas.
CHAT_X = (0.031, 0.407)
CHAT_INTERIOR_Y = (0.219, 0.245)
CHAT_TOP_Y = (0.2075, 0.2165)
CHAT_BOTTOM_Y = (0.2465, 0.2565)

BAIT_DX, BAIT_DY = 50.0, 55.0
FALLBACK_BAIT = BAIT_FALLBACK
FALLBACK_USE = USE_FALLBACK
POST_KEY_SEQUENCE = ("ALT", "N", "Y")
PROMPT_INK_MIN = 0.02
HIGHLIGHT_MARGIN = 4.0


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

    def press_key(self, name, hold=0.055):
        winput.send_key(name, hold)
        self.bot.actions.append((round(self.bot.clock(), 2), "key", name))

    def click(self, x, y, hold=0.045):
        ox, oy = self.bot.client_origin
        winput.send_click(ox + x, oy + y, hold, self.bot.mouse_settle)
        self.bot.actions.append((round(self.bot.clock(), 2), "click", int(x), int(y)))


class Bot:
    IDLE = "IDLE"
    OPEN_INV = "OPEN_INV"
    WAIT_INV_READY = "WAIT_INV_READY"
    SELECT_WORM = "SELECT_WORM"
    VERIFY_WORM = "VERIFY_WORM"
    CLICK_USE = "CLICK_USE"
    VERIFY_USE = "VERIFY_USE"
    WAIT_BITE = "WAIT_BITE"
    BITE = "BITE"
    POST_FISH_ALT = "POST_FISH_ALT"
    POST_FISH_N = "POST_FISH_N"
    POST_FISH_Y = "POST_FISH_Y"
    VERIFY_RESET = "VERIFY_RESET"
    RECAST = "RECAST"

    POST_PHASES = (POST_FISH_ALT, POST_FISH_N, POST_FISH_Y)
    INVENTORY_PHASES = (
        WAIT_INV_READY,
        SELECT_WORM,
        VERIFY_WORM,
        CLICK_USE,
        VERIFY_USE,
    )

    # Alias kompatibilitas untuk kode/pengujian lama.
    OPENING = OPEN_INV
    INVENTORY = SELECT_WORM
    LOCATE_ITEM = SELECT_WORM
    CONFIRM_ACTION = VERIFY_USE
    PENDING = WAIT_BITE
    CASTING = WAIT_BITE
    COOLDOWN = RECAST

    def __init__(self, cfg: dict, actuator=None, clock=None, quiet=False, log=None):
        self.cfg = cfg
        self.W = self.H = 0
        self.sx = self.sy = 1.0
        self.roi = {}
        self.roi_candidates = {}
        self._roi_pref = {}
        self.clock = clock or time.monotonic
        self.act = actuator or LiveActuator(self)
        self.quiet = quiet
        self._log = log or (lambda msg: print(msg, flush=True))
        self.client_origin = (0, 0)
        self.latency_scale = 1.0
        self.debug_sink = None
        self.last_layout = None
        self.last_bait_point = None
        self.last_use_point = None
        self._layout_ready = False
        self.profile_key = None
        self.profile_entry = None
        self.metrics = {}

        self.thr = float(cfg.get("match_threshold", 0.70))
        self.struct_thr = max(0.50, min(0.60, self.thr))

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

        def ms(key, default):
            try:
                return max(0.0, float(c.get(key, default)) / 1000.0)
            except (TypeError, ValueError):
                return default / 1000.0

        self.key_hold = ms("key_hold_ms", 80)
        self.key_gap = ms("key_gap_ms", 120)
        self.mouse_settle = ms("mouse_move_settle_ms", 60)
        self.t_delay = ms("chat_t_delay_ms", 300)
        self.char_delay = ms("chat_char_delay_ms", 130)
        self.enter_delay = ms("chat_enter_delay_ms", 480)
        self.open_seq = [("t", 0.0), ("/", self.t_delay)]
        for ch in str(c.get("inventory_command", "i") or ""):
            self.open_seq.append(("SPACE" if ch == " " else ch, self.char_delay))
        self.open_seq.append(("ENTER", self.enter_delay))
        self.open_attempts = max(1, int(c.get("open_attempts", 3)))
        self.open_timeout = ms("open_timeout_ms", 1800)
        self.reset_delay = ms("reset_delay_ms", 350)
        self.bait_delay = ms("bait_click_delay_ms", 280)
        self.use_retry = ms("use_retry_ms", 900)
        self.use_retries = max(0, int(c.get("worm_select_retries", 2)))
        self.retry_same = ms("retry_same_key_ms", 550)
        self.bite_gap = ms("bite_end_gap_ms", 700)
        self.prompt_uncertain = ms("prompt_uncertain_ms", 900)
        self.fishing_grace = ms("fishing_grace_ms", 2500)
        self.close_settle = ms("close_settle_ms", 150)
        self.close_timeout = ms("close_timeout_ms", 800)
        self.pending_timeout = ms("pending_timeout_ms", 3000)
        self.cast_loss = ms("cast_loss_timeout_ms", 1200)
        self.after_catch = ms("after_catch_delay_ms", 1500)
        self.idle_delay = ms("idle_delay_ms", 300)
        self.fail_pause = ms("fail_retry_delay_ms", 900)
        self.max_fail = int(c.get("max_failed_cycles", 4))

        # Timing adaptif untuk inventory, verifikasi, dan prompt pasca-mancing.
        self.inv_settle = ms("inv_settle_ms", 120)
        self.inv_ready_frames = max(1, int(c.get("inv_ready_frames", 1)))
        self.worm_retries = max(0, int(c.get("worm_select_retries", 2)))
        self.worm_verify = ms("worm_verify_timeout_ms", 700)
        self.select_hold = ms("worm_click_hold_ms", 70)
        self.use_verify = ms("use_verify_timeout_ms", 1200)
        self.stuck_timeout = ms("phase_stuck_timeout_ms", 6000)
        self.window_grace = ms("window_grace_ms", 500)
        self.post_enabled = bool(c.get("post_fish_enabled", False))
        self.post_settle = ms("post_fish_settle_ms", 260)
        self.post_hold = ms("post_fish_hold_ms", 90)
        self.post_gap = ms("post_fish_gap_ms", 260)
        self.post_verify = ms("post_fish_verify_ms", 450)
        self.post_attempts = max(1, int(c.get("post_fish_attempts", 2)))
        self.post_timeout = ms("post_fish_timeout_ms", 2500)
        self.reset_stable = ms("reset_stable_ms", 350)

        self.phase = self.IDLE
        self.phase_time = self.clock()
        self.open_idx = 0
        self.open_wait = False
        self.stage_time = 0.0
        self.attempts = 0
        self.inv_ready_since = None
        self.inv_stable_sig = None
        self.inv_stable_count = 0
        self.select_at = 0.0
        self.select_clicks = 0
        self.use_clicks = 0
        self.use_attempts = 0
        self.use_click_at = 0.0
        self.verify_start = 0.0
        self.bait_target = None
        self.inv_title_seen = -10.0
        self.cur_key = None
        self.last_press = -10.0
        self.last_bar = -10.0
        self.last_bite = -10.0
        self.bar_stage = "pending"
        self.post_start = 0.0
        self.post_ready_at = 0.0
        self.post_attempt = 0
        self.post_sent_at = 0.0
        self.post_sig = None
        self.post_armed = False
        self.post_done = []
        self.reset_since = None
        self.window_lost_at = None
        self.pending_key = None
        self.pending_score = 0.0
        self.close_ready_at = 0.0
        self.close_since = None
        self.close_attempts = 0
        self.fallback_index = 0
        self.last_prompt = -10.0
        self.last_detected_key = None
        self.bite_pressed = False
        self._skip_log_at = -10.0

        self.actions = []
        self.press_log = []
        self.transitions = []
        self.cycle_count = 0
        self.catches = 0
        self.key_presses = 0
        self.cycle_failures = 0
        self.last_failure = ""
        self.paused = False
        self.stopped = False
        self.stop_ok = True
        self.stop_reason = ""
        self.debug = {"ticks": 0, "phase_changes": 0, "post_action_checks": 0}
        self.prepare(REF_W, REF_H)

    # ---- persiapan skala/resolusi --------------------------------------
    def prepare(self, W: int, H: int):
        self.W, self.H = int(W), int(H)
        self.sx = self.W / float(REF_W)
        self.sy = self.H / float(REF_H)
        self.scales = hud_scales(self.W, self.H, self.cfg.get("widescreen", "auto"))
        self.metrics = client_metrics(
            self.W, self.H, self.cfg.get("widescreen", "auto")
        )
        names = ("bar", "key", "title", "bait", "use", "prompt")
        self.roi_candidates = {
            name: roi_candidates(name, self.W, self.H) for name in names
        }
        self.roi = {}
        for name in names:
            boxes = self.roi_candidates.get(name) or ()
            self.roi[name] = boxes[0] if boxes else (0, 0, max(1, self.W), max(1, self.H))
        self._roi_pref = {name: 0 for name in names}
        # Cocokkan pada peta kontras lokal, jadi template juga diproses rel_map.
        # Template mentah tetap disimpan untuk pencocokan sel inventaris.
        self.var = {
            name: variants_for(rel_map(base), self.scales)
            for name, base in self.base.items()
            if name != "bait"
        }
        self.var["bait"] = variants_for(rel_map(self.base["bait"]), self.scales)
        self.var_keys = {
            nm: variants_for(rel_map(t), self.scales)
            for nm, t in self.base_keys.items()
        }
        self._layout_ready = False
        self.last_layout = None
        found = find_profile(
            self.cfg.get("calibration_profiles"),
            self.W,
            self.H,
            self.cfg.get("widescreen", "auto"),
        )
        if found:
            self.profile_key, self.profile_entry = found
        else:
            self.profile_key, self.profile_entry = None, None

    @property
    def aspect_bucket(self) -> str:
        return aspect_bucket(self.W, self.H)

    def _layout(self, gray: np.ndarray):
        if self._layout_ready:
            return self.last_layout
        self._layout_ready = True
        if gray.size == 0 or not bool(gray.any()):
            self.last_layout = None
        else:
            self.last_layout = detect_inventory_layout(gray)
        return self.last_layout

    # ---- log ----------------------------------------------------------
    def log(self, msg: str):
        if not self.quiet:
            self._log("[%s] %s" % (time.strftime("%H:%M:%S"), msg))

    def set_phase(self, phase: str, now: float, msg: str | None = None):
        if phase != self.phase:
            previous = self.phase
            self.phase = phase
            self.phase_time = now
            self.debug["phase_changes"] += 1
            self.transitions.append(
                {
                    "t": round(float(now), 3),
                    "from": previous,
                    "to": phase,
                    "note": msg or "",
                }
            )
            if len(self.transitions) > 600:
                del self.transitions[:-600]
            if msg:
                self.log(msg)

    def stop(self, reason: str, ok: bool = True):
        if self.stopped:
            return
        self.stopped = True
        self.stop_ok = ok
        self.stop_reason = reason
        self.log("BERHENTI: " + reason)

    # ---- fokus jendela -------------------------------------------------
    def handle_focus_loss(self, now: float):
        if self.window_lost_at is None:
            self.window_lost_at = now

    def handle_focus_regained(self, now: float):
        lost_at = self.window_lost_at
        self.window_lost_at = None
        if lost_at is None:
            return
        lost = max(0.0, now - lost_at)
        if lost >= self.window_grace and self.phase not in (self.IDLE, self.RECAST):
            self.log(
                "Fokus jendela hilang %.1f dtk -> reset siklus (aman)" % lost
            )
            self.set_phase(self.IDLE, now)
        elif lost >= self.window_grace:
            self.phase_time = now

    # ---- pencocokan template ------------------------------------------
    def _roi_rel_box(self, gray: np.ndarray, box, margin: int = 8) -> np.ndarray:
        x0, y0, x1, y1 = box
        hh, ww = gray.shape[:2]
        ex0, ey0 = max(0, x0 - margin), max(0, y0 - margin)
        ex1, ey1 = min(ww, x1 + margin), min(hh, y1 + margin)
        rel = rel_map(gray[ey0:ey1, ex0:ex1])
        return rel[y0 - ey0 : y1 - ey0, x0 - ex0 : x1 - ex0]

    def _roi_rel(self, gray: np.ndarray, roi_key: str, margin: int = 8) -> np.ndarray:
        return self._roi_rel_box(gray, self.roi[roi_key], margin)

    def _match_box(self, gray, box, variants):
        x0, y0, _, _ = box
        rel = self._roi_rel_box(gray, box)
        m = match_variants(rel, variants)
        if m is None or m[0] < self.thr:
            return None
        score, lx, ly, f, tw, th = m
        return {"score": score, "x": x0 + lx, "y": y0 + ly, "f": f, "w": tw, "h": th}

    def _match(self, gray: np.ndarray, roi_key: str, variants):
        boxes = self.roi_candidates.get(roi_key) or (self.roi[roi_key],)
        preferred = self._roi_pref.get(roi_key, 0)
        order = [preferred] + [i for i in range(len(boxes)) if i != preferred]
        best = None
        for position, index in enumerate(order):
            if index >= len(boxes):
                continue
            found = self._match_box(gray, boxes[index], variants)
            if found is None:
                continue
            found["roi"] = index
            if best is None or found["score"] > best["score"]:
                best = found
            if position == 0 and found["score"] >= min(0.99, self.thr + 0.06):
                break
        if best is not None:
            self._roi_pref[roi_key] = best.get("roi", 0)
            return best
        return None

    def _match_title(self, gray):
        return self._match(gray, "title", self.var["inv_title"])

    def _match_bar(self, gray):
        """Return 'mem', 'bite', atau None."""
        best = None
        for name, key in (("mem", "bar_memancing"), ("bite", "bar_menggigit")):
            m = self._match(gray, "bar", self.var[key])
            if m is not None and (best is None or m["score"] > best[0]):
                best = (m["score"], name)
        return best[1] if best else None

    def _match_key(self, gray):
        """Return (nama_tombol, skor) atau (None, 0)."""
        if not self.var_keys:
            return None, 0.0
        best = None
        for nm in self.key_pool:
            m = self._match(gray, "key", self.var_keys[nm])
            if m is not None and (best is None or m["score"] > best[0]):
                best = (m["score"], nm)
        if best is None or best[0] < self.thr:
            return None, 0.0
        return best[1], best[0]

    def _chat_box_open(self, gray: np.ndarray) -> bool:
        H, W = gray.shape[:2]
        xa, xb = int(CHAT_X[0] * W), int(CHAT_X[1] * W)
        if xb - xa >= 20:

            def band(fy):
                y0 = int(fy[0] * H)
                y1 = max(int(fy[1] * H), y0 + 1)
                return gray[y0:y1, xa:xb]

            inter = band(CHAT_INTERIOR_Y)
            top = band(CHAT_TOP_Y)
            bot = band(CHAT_BOTTOM_Y)
            dark = float((inter < 20).mean())
            top_b = float((top.max(0) > 110).mean())
            bot_b = float((bot.max(0) > 110).mean())
            if dark >= 0.90 and top_b >= 0.60 and bot_b >= 0.60:
                return True
        try:
            return bool(detect_chat_box(gray))
        except Exception:
            return False

    def _prompt_ink(self, gray: np.ndarray) -> float:
        box = self.roi.get("prompt") or (0, 0, self.W, self.H)
        try:
            return prompt_ink(gray, box)
        except Exception:
            return 0.0

    def _prompt_signature(self, gray: np.ndarray):
        key, _score = self._match_key(gray)
        return (key, round(self._prompt_ink(gray), 3))

    def _prompt_present(self, gray: np.ndarray) -> bool:
        key, _score = self._match_key(gray)
        if key:
            return True
        return self._prompt_ink(gray) >= PROMPT_INK_MIN

    def _prompt_changed(self, gray: np.ndarray) -> bool:
        before = self.post_sig
        if not before:
            return False
        key, ink = self._prompt_signature(gray)
        old_key, old_ink = before
        if key != old_key:
            return True
        if old_ink >= PROMPT_INK_MIN and ink < PROMPT_INK_MIN:
            return True
        return abs(float(ink) - float(old_ink)) >= 0.015

    # ---- aksi ----------------------------------------------------------
    def _press(self, key: str, now: float, hold: float | None = None):
        self.act.press_key(key, self.key_hold if hold is None else hold)
        self.last_press = now + (self.key_hold if hold is None else hold)
        self.key_presses += 1
        self.press_log.append((now, key))

    def _fail_cycle(self, now: float, reason: str):
        self.cycle_failures += 1
        self.last_failure = reason
        self.log("Gagal (%dx): %s" % (self.cycle_failures, reason))
        self.set_phase(self.IDLE, now)
        self.phase_time = now - self.idle_delay + self.fail_pause

    # ---- mini-game -----------------------------------------------------
    def _input_label(self) -> str:
        try:
            return winput.input_mode()
        except Exception:
            return "scan"

    def _on_key_prompt(self, now: float, key: str, score: float, force: bool = False):
        if self.phase != self.BITE:
            self.set_phase(
                self.BITE,
                now,
                "MINIGAME_ACTIVE: prompt [%s] skor %.2f" % (key, score),
            )
            self.cur_key = None
            self.last_press = -10.0
            self.bite_pressed = False
        self.last_bite = now
        self.last_bar = now
        self.last_prompt = now
        self.last_detected_key = key
        if self.pending_key is not None and self.pending_key[0] == key:
            self.pending_key = None
        if key != self.cur_key:
            gap = self.key_gap * self.latency_scale
            if not force and now - self.last_press < gap:
                if now - self._skip_log_at >= 0.5:
                    self.log(
                        "Lewati [%s]: jeda antar tombol %.0f ms belum lewat"
                        % (key, gap * 1000.0)
                    )
                    self._skip_log_at = now
                return
            self.cur_key = key
            self._press(key, now)
            self.bite_pressed = True
            self.log(
                "MINIGAME_ACTIVE: deteksi [%s] skor %.2f -> tekan (%s, hold %.0f ms)"
                % (key, score, self._input_label(), self.key_hold * 1000.0)
            )
        elif now - self.last_press >= self.retry_same * self.latency_scale:
            self._press(key, now)
            self.log(
                "Ulang [%s] karena prompt belum berganti (%s)"
                % (key, self._input_label())
            )

    def _finish_bite(self, now: float, note: str):
        if self.bite_pressed:
            self.catches += 1
        self.cycle_failures = 0
        self.cur_key = None
        self.pending_key = None
        self.last_detected_key = None
        self.close_since = None
        self.bite_pressed = False
        self.log("Mini-game selesai (total %d): %s" % (self.catches, note))
        if self.post_enabled:
            self._start_post_fish(now)
            return
        self.bar_stage = "grace"
        self.last_bar = now
        self.set_phase(
            self.WAIT_BITE,
            now,
            "FISHING_WAIT: kembali menunggu bar MEMANCING",
        )

    def _close_for_minigame(self, now: float, gray, key, score):
        """Tutup chat/inventaris dulu, baru kirim tombol mini-game."""
        self.pending_key = (key, score)
        if self.close_since is None:
            self.close_since = now
            self.close_attempts = 0
        if now < self.close_ready_at:
            return
        chat = self._chat_box_open(gray)
        inventory = self._inventory_anchor(gray)
        if chat:
            self.act.press_key("ESC", self.key_hold)
            self.log("Chat terbuka -> ESC dulu sebelum kirim [%s]" % key)
        elif inventory:
            layout = self._layout(gray)
            if layout is not None and len(layout.buttons) >= 4:
                x, y, w, h = layout.buttons[3]
                self.act.click(x + w / 2.0, y + h / 2.0, self.select_hold)
                self.log("Inventaris terbuka -> klik Tutup dulu sebelum [%s]" % key)
            else:
                self.act.press_key("ESC", self.key_hold)
                self.log("Inventaris terbuka -> ESC dulu sebelum kirim [%s]" % key)
        else:
            self.pending_key = None
            self.close_since = None
            self._on_key_prompt(now, key, score)
            return
        self.close_attempts += 1
        self.close_ready_at = now + self.close_settle * self.latency_scale
        if (
            self.close_attempts >= 3
            or now - self.close_since >= self.close_timeout * self.latency_scale
        ):
            self.log("UI belum terkonfirmasi tertutup -> kirim [%s] setelah jeda" % key)
            self.pending_key = None
            self.close_since = None
            self._on_key_prompt(now, key, score, force=True)

    def _fallback_key(self, now: float) -> str:
        pool = self.key_pool or ["N", "Y", "ALT"]
        key = pool[self.fallback_index % len(pool)]
        self.fallback_index += 1
        return key

    def _minigame_priority(self, now: float, gray, key, score, bar) -> bool:
        """Prioritas mutlak: mini-game > menunggu ikan > buka tas."""
        if key or bar == "bite":
            need_inventory_check = (
                self.phase in self.INVENTORY_PHASES
                or self.phase in (self.OPEN_INV, self.IDLE)
            )
            inventory = self._inventory_anchor(gray) if need_inventory_check else False
            chat = self._chat_box_open(gray)
            if chat or inventory:
                if self.phase in self.INVENTORY_PHASES or self.phase == self.OPEN_INV:
                    self.open_wait = False
                    self.open_idx = len(self.open_seq)
                if key:
                    self._close_for_minigame(now, gray, key, score)
                else:
                    self.pending_key = None
                    if (
                        self.phase in self.INVENTORY_PHASES
                        or self.phase == self.OPEN_INV
                    ) and now >= self.close_ready_at:
                        if self._chat_box_open(gray):
                            self.act.press_key("ESC", self.key_hold)
                            self.log(
                                "IKAN MENGGIGIT tanpa huruf -> ESC tutup chat dulu"
                            )
                        else:
                            layout = self._layout(gray)
                            if layout is not None and len(layout.buttons) >= 4:
                                x, y, w, h = layout.buttons[3]
                                self.act.click(
                                    x + w / 2.0, y + h / 2.0, self.select_hold
                                )
                                self.log(
                                    "IKAN MENGGIGIT tanpa huruf -> klik Tutup dulu"
                                )
                            else:
                                self.act.press_key("ESC", self.key_hold)
                                self.log(
                                    "IKAN MENGGIGIT tanpa huruf -> ESC tutup UI dulu"
                                )
                        self.close_ready_at = (
                            now + self.close_settle * self.latency_scale
                        )
                return True
            if self.close_since is not None:
                self.log("UI bersih -> lanjut kirim tombol mini-game")
                self.close_since = None
            self.close_ready_at = 0.0
            if key:
                self._on_key_prompt(now, key, score)
                return True
            if self.phase != self.BITE:
                self.set_phase(
                    self.BITE, now, "MINIGAME_ACTIVE: IKAN MENGGIGIT (huruf belum jelas)"
                )
                self.cur_key = None
                self.last_press = -10.0
            self.last_bite = now
            self.last_bar = now
            started = max(self.last_prompt, self.phase_time)
            if (
                now - started >= self.prompt_uncertain * self.latency_scale
                and now - self.last_press >= self.retry_same * self.latency_scale
            ):
                guess = self._fallback_key(now)
                self.cur_key = guess
                self._press(guess, now)
                self.bite_pressed = True
                self.log(
                    "Huruf tidak terbaca %.0f ms -> coba [%s] (%s)"
                    % (
                        (now - started) * 1000.0,
                        guess,
                        self._input_label(),
                    )
                )
            return True
        if bar == "mem":
            if self.phase == self.BITE:
                self._finish_bite(now, "bar MEMANCING kembali muncul")
                return True
            if self.phase in self.INVENTORY_PHASES or self.phase == self.OPEN_INV:
                self.log(
                    "MEMANCING terlihat saat buka tas -> batalkan tas (FISHING_WAIT)"
                )
                if self._chat_box_open(gray):
                    self.act.press_key("ESC", self.key_hold)
                self.open_wait = False
                self.open_idx = len(self.open_seq)
                self.pending_key = None
            if self.phase != self.WAIT_BITE:
                self.set_phase(
                    self.WAIT_BITE, now, "FISHING_WAIT: bar MEMANCING terdeteksi"
                )
                self.bar_stage = "casting"
            self.last_bar = now
            return True
        return False

    # ---- buka inventaris lewat chat ------------------------------------
    def _begin_cycle(self, now: float):
        self.cycle_count += 1
        self.attempts = 0
        self.bar_stage = "pending"
        self.set_phase(self.OPEN_INV, now)
        self.open_idx = 0
        self.open_wait = False
        self.stage_time = now
        self.inv_ready_since = None
        self.inv_stable_sig = None
        self.inv_stable_count = 0
        self.select_clicks = 0
        self.use_clicks = 0
        self.use_attempts = 0
        self.bait_target = None
        self.post_armed = False
        self.post_attempt = 0
        self.post_done = []
        self.pending_key = None
        self.close_since = None
        self.close_ready_at = 0.0
        self.log(
            'Siklus #%d: buka inventaris ("/%s") -> pakai umpan'
            % (self.cycle_count, self.cfg.get("inventory_command", "i"))
        )

    def _inventory_anchor(self, gray: np.ndarray) -> bool:
        return self._anchor_signature(gray) is not None

    def _anchor_signature(self, gray: np.ndarray):
        layout = self._layout(gray)
        if layout is not None and layout.is_valid():
            return ("grid", len(layout.cells), tuple(layout.grid), len(layout.buttons))
        if self._match_title(gray) is not None:
            return ("title",)
        return None

    def _opening_step(self, now: float, gray: np.ndarray):
        if self.open_wait:
            if self._inventory_anchor(gray):
                self.inv_ready_since = None
                self.inv_stable_sig = None
                self.inv_stable_count = 0
                self.set_phase(
                    self.WAIT_INV_READY,
                    now,
                    "Inventaris terbuka -> tunggu render stabil",
                )
                return
            if now - self.stage_time >= self.open_timeout * self.latency_scale:
                self.attempts += 1
                if self.attempts >= self.open_attempts:
                    self._fail_cycle(
                        now,
                        "inventaris tidak terbuka setelah %d percobaan" % self.attempts,
                    )
                    return
                box_open = self._chat_box_open(gray)
                self.log(
                    "Inventaris belum terbuka (chat %s) -> ulangi buka chat (%d/%d)"
                    % (
                        "masih terbuka" if box_open else "tertutup",
                        self.attempts + 1,
                        self.open_attempts,
                    )
                )
                if box_open:
                    self.act.press_key("ESC", self.key_hold)
                self.open_wait = False
                self.open_idx = -1
                self.stage_time = now
            return

        if self.open_idx < 0:
            if now - self.stage_time >= self.reset_delay:
                self.open_idx = 0
                self.stage_time = now
            return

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
        layout = self._layout(gray)
        if layout is not None and layout.cells:
            matches = match_in_cells(gray, layout.cells, self.base["bait"])
            if matches:
                ranked = sorted(matches, key=lambda item: item[0], reverse=True)
                best = ranked[0]
                second = ranked[1][0] if len(ranked) > 1 else 0.0
                if best[0] >= self.struct_thr and best[0] - second >= 0.03:
                    x, y, w, h = layout.cells[best[1]]
                    return x + w / 2.0, y + h / 2.0, best[0]
        if self.profile_entry is not None:
            point = point_from_profile(self.profile_entry, "bait", self.W, self.H)
            if point is not None:
                return point[0], point[1], 0.82
        m = self._match(gray, "bait", self.var["bait"])
        if m is not None:
            base_h, base_w = self.base["bait"].shape[:2]
            x = m["x"] + BAIT_DX * m["w"] / float(max(1, base_w))
            y = m["y"] + BAIT_DY * m["h"] / float(max(1, base_h))
            return x, y, m["score"]
        cell = self.cfg.get("bait_cell") or FALLBACK_BAIT
        self.log(
            "Label %s tidak dikenali (skor rendah) - pakai koordinat cadangan"
            % self.cfg.get("bait_label", "Cacing")
        )
        return cell[0] * self.W, cell[1] * self.H, 0.0

    def _locate_use(self, gray: np.ndarray):
        layout = self._layout(gray)
        if layout is not None and len(layout.buttons) >= 2:
            x, y, w, h = layout.buttons[1]
            return x + w / 2.0, y + h / 2.0, 0.82
        if self.profile_entry is not None:
            point = point_from_profile(self.profile_entry, "use", self.W, self.H)
            if point is not None:
                return point[0], point[1], 0.82
        m = self._match(gray, "use", self.var["use"])
        if m is not None:
            return m["x"] + m["w"] / 2.0, m["y"] + m["h"] / 2.0, m["score"]
        b = self.cfg.get("use_button") or FALLBACK_USE
        self.log("Tombol Gunakan tidak dikenali - pakai koordinat cadangan")
        return b[0] * self.W, b[1] * self.H, 0.0

    def _cell_index_at(self, layout, point):
        if layout is None or not layout.cells or point is None:
            return None
        px, py = point
        for index, (x, y, w, h) in enumerate(layout.cells):
            if x <= px <= x + w and y <= py <= y + h:
                return index
        return None

    def _wait_inv_ready(self, now: float, gray: np.ndarray):
        sig = self._anchor_signature(gray)
        if sig is None:
            if now - self.phase_time >= max(0.45, self.open_timeout * 0.5) * self.latency_scale:
                self._fail_cycle(now, "panel inventaris tertutup sebelum siap")
            return
        if self.inv_ready_since is None:
            self.inv_ready_since = now
            self.inv_stable_sig = sig
            self.inv_stable_count = 0
        elif sig == self.inv_stable_sig:
            self.inv_stable_count += 1
        else:
            self.inv_stable_sig = sig
            self.inv_stable_count = 0
            self.inv_ready_since = now
        settle = self.inv_settle * self.latency_scale
        if (
            now - self.inv_ready_since >= settle
            and self.inv_stable_count >= self.inv_ready_frames
        ):
            self.bait_target = self._locate_bait(gray)
            self.select_clicks = 0
            self.select_at = now
            self.set_phase(
                self.SELECT_WORM,
                now,
                "Panel siap (settle %.0f ms) -> pilih %s"
                % (settle * 1000.0, self.cfg.get("bait_label", "Cacing")),
            )

    def _select_worm(self, now: float, gray: np.ndarray):
        if now < self.select_at:
            return
        if not self._inventory_anchor(gray):
            self._fail_cycle(now, "inventaris tertutup sebelum umpan dipilih")
            return
        x, y, score = self._locate_bait(gray)
        self.bait_target = (x, y)
        self.last_bait_point = (x, y)
        self.select_clicks += 1
        self.act.click(x, y, self.select_hold)
        self.debug["post_action_checks"] += 1
        self.verify_start = now
        self.set_phase(self.VERIFY_WORM, now)
        self.log(
            "Klik %s di (%d, %d) skor %.2f (percobaan %d)"
            % (
                self.cfg.get("bait_label", "Cacing"),
                int(x),
                int(y),
                score,
                self.select_clicks,
            )
        )

    def _verify_worm(self, now: float, gray: np.ndarray):
        if not self._inventory_anchor(gray):
            self._fail_cycle(now, "inventaris tertutup sebelum umpan terpakai")
            return
        layout = self._layout(gray)
        index, margin = detect_highlighted_cell(gray, layout) if layout else (None, 0.0)
        panel = action_panel_visible(layout)
        elapsed = now - self.verify_start
        strong = index is not None and margin >= HIGHLIGHT_MARGIN
        weak_ok = index is not None and panel and margin >= HIGHLIGHT_MARGIN * 0.5
        if strong or weak_ok:
            target = self._cell_index_at(layout, self.bait_target)
            if (
                target is not None
                and index != target
                and self.select_clicks <= self.worm_retries
            ):
                self.log(
                    "Highlight di sel %s, target %s -> klik ulang %s"
                    % (index, target, self.cfg.get("bait_label", "Cacing"))
                )
                self.select_at = now
                self.set_phase(self.SELECT_WORM, now)
                return
            self.use_click_at = now + self.bait_delay
            self.set_phase(
                self.CLICK_USE,
                now,
                "Item terpilih (border +%.1f, panel aksi %s) -> klik Gunakan"
                % (margin, "terlihat" if panel else "tidak terlihat"),
            )
            return

        if layout is not None and layout.is_valid():
            if elapsed >= self.worm_verify * self.latency_scale:
                if self.select_clicks <= self.worm_retries:
                    self.log("Border seleksi belum terlihat -> klik ulang item")
                    self.select_at = now
                    self.set_phase(self.SELECT_WORM, now)
                else:
                    self._fail_cycle(
                        now, "item tidak ter-highlight setelah beberapa klik"
                    )
            return

        # Panel hanya terdeteksi lewat judul: verifikasi visual tidak tersedia.
        if elapsed >= self.worm_verify * self.latency_scale:
            self.log("Verifikasi visual tidak tersedia -> lanjut klik Gunakan")
            self.use_click_at = now + self.bait_delay
            self.set_phase(self.CLICK_USE, now)

    def _click_use(self, now: float, gray: np.ndarray):
        if not self._inventory_anchor(gray):
            self._fail_cycle(now, "inventaris tertutup sebelum Gunakan diklik")
            return
        if now < self.use_click_at:
            return
        x, y, score = self._locate_use(gray)
        self.last_use_point = (x, y)
        self.use_clicks += 1
        self.act.click(x, y, self.select_hold)
        self.debug["post_action_checks"] += 1
        self.verify_start = now
        self.set_phase(self.VERIFY_USE, now)
        self.log("Klik Gunakan di (%d, %d) skor %.2f" % (int(x), int(y), score))

    def _verify_use(self, now: float, gray: np.ndarray):
        bar = self._match_bar(gray)
        anchor = self._inventory_anchor(gray)
        if not anchor or bar in ("mem", "bite"):
            self.use_attempts = 0
            self.bar_stage = "pending"
            self.last_bar = now
            self.set_phase(
                self.WAIT_BITE, now, "Umpan aktif -> menunggu bar MEMANCING"
            )
            return
        elapsed = now - self.verify_start
        if elapsed >= self.use_retry * self.latency_scale:
            if self.use_attempts < self.use_retries:
                self.use_attempts += 1
                self.select_clicks = 0
                self.select_at = now
                self.log(
                    "Panel belum tertutup -> pilih ulang umpan + Gunakan (retry %d/%d)"
                    % (self.use_attempts, self.use_retries)
                )
                self.set_phase(self.SELECT_WORM, now)
                return
        if elapsed >= self.use_verify * self.latency_scale:
            self._fail_cycle(
                now, "tombol Gunakan tidak bereaksi (panel tetap terbuka)"
            )

    # ---- pasca-mancing: ALT -> N -> Y ---------------------------------
    def _start_post_fish(self, now: float):
        self.post_start = now
        self.post_ready_at = now
        self.post_attempt = 0
        self.post_armed = False
        self.post_done = []
        self.set_phase(self.POST_FISH_ALT, now)

    def _send_post_key(self, name: str, now: float, gray: np.ndarray):
        self.post_sig = self._prompt_signature(gray)
        self.post_armed = True
        self.post_attempt += 1
        self.post_sent_at = now
        self._press(name, now, self.post_hold)
        self.debug["post_action_checks"] += 1
        self.log(
            "Kirim [%s] pasca-mancing (hold %.0f ms, percobaan %d)"
            % (name, self.post_hold * 1000.0, self.post_attempt)
        )

    def _advance_post(self, now: float, next_phase: str | None):
        if next_phase is None:
            self.post_done.append("Y")
            self.reset_since = None
            self.set_phase(self.VERIFY_RESET, now)
            return
        self.post_done.append(self.phase.replace("POST_FISH_", ""))
        self.post_armed = False
        self.post_attempt = 0
        self.post_start = now
        self.post_ready_at = now + self.post_gap * self.latency_scale
        self.set_phase(next_phase, now)

    def _post_step(self, now: float, gray: np.ndarray, name: str, next_phase):
        if not self.post_armed:
            if now < self.post_ready_at:
                return
            if now - self.post_start >= self.post_timeout * self.latency_scale:
                self.log("Prompt pasca-mancing tidak muncul -> lanjut")
                self.reset_since = None
                self.set_phase(self.VERIFY_RESET, now)
                return
            if now - self.post_start < self.post_settle * self.latency_scale:
                return
            if not self._prompt_present(gray):
                self.log("Tidak ada prompt pasca-mancing -> lanjut")
                self.reset_since = None
                self.set_phase(self.VERIFY_RESET, now)
                return
            self._send_post_key(name, now, gray)
            return

        if self._prompt_changed(gray):
            self._advance_post(now, next_phase)
            return
        if now - self.post_sent_at < self.post_verify * self.latency_scale:
            return
        if self.post_attempt < self.post_attempts:
            self.log("Prompt belum berubah -> ulangi [%s]" % name)
            self._send_post_key(name, now, gray)
            return
        self.log(
            "Prompt tidak berubah setelah %d x [%s] -> lanjut"
            % (self.post_attempt, name)
        )
        self._advance_post(now, next_phase)

    def _verify_reset(self, now: float, gray: np.ndarray):
        bar = self._match_bar(gray)
        key, _score = self._match_key(gray)
        anchor = self._inventory_anchor(gray)
        prompt = self._prompt_present(gray)
        if bar or key or prompt:
            self.reset_since = None
            if now - self.phase_time >= self.post_timeout * self.latency_scale:
                self.log("Prompt masih terbuka -> lanjut recast")
                self.set_phase(self.RECAST, now)
            return
        if anchor:
            self.reset_since = None
            if now - self.phase_time >= self.stuck_timeout * self.latency_scale:
                self._fail_cycle(now, "inventaris masih terbuka setelah umpan dipakai")
            return
        if self.reset_since is None:
            self.reset_since = now
        if now - self.reset_since >= self.reset_stable * self.latency_scale:
            self.set_phase(
                self.RECAST,
                now,
                "Layar bersih (prompt ALT/N/Y selesai) -> recast",
            )

    # ---- satu tick -----------------------------------------------------
    def _process(self, now: float, gray: np.ndarray):
        phase = self.phase
        key, score = self._match_key(gray)
        bar = self._match_bar(gray)
        self._bar_now = bar
        if self._minigame_priority(now, gray, key, score, bar):
            return

        if phase in self.POST_PHASES or phase == self.VERIFY_RESET:
            if phase == self.POST_FISH_ALT:
                self._post_step(now, gray, "ALT", self.POST_FISH_N)
            elif phase == self.POST_FISH_N:
                self._post_step(now, gray, "N", self.POST_FISH_Y)
            elif phase == self.POST_FISH_Y:
                self._post_step(now, gray, "Y", None)
            else:
                self._verify_reset(now, gray)
            return

        if phase == self.OPEN_INV:
            self._opening_step(now, gray)
            return

        if phase == self.WAIT_INV_READY:
            self._wait_inv_ready(now, gray)
            return

        if phase == self.SELECT_WORM:
            self._select_worm(now, gray)
            return

        if phase == self.VERIFY_WORM:
            self._verify_worm(now, gray)
            return

        if phase == self.CLICK_USE:
            self._click_use(now, gray)
            return

        if phase == self.VERIFY_USE:
            self._verify_use(now, gray)
            return

        if phase == self.WAIT_BITE:
            bar = self._bar_now
            if bar == "mem":
                self.last_bar = now
                self.bar_stage = "casting"
                return
            if bar == "bite":
                self.last_bar = now
                self.last_bite = now
                self.bar_stage = "bite"
                self.set_phase(
                    self.BITE, now, "MINIGAME_ACTIVE: IKAN MENGGIGIT terdeteksi"
                )
                return
            if self.bar_stage == "pending":
                if now - self.phase_time > self.pending_timeout * self.latency_scale:
                    self._fail_cycle(
                        now, "bar MEMANCING tidak muncul setelah umpan dipakai"
                    )
                return
            if self.bar_stage == "grace":
                if now - self.last_bar >= self.fishing_grace * self.latency_scale:
                    self.log(
                        "FISHING_WAIT selesai tanpa MEMANCING -> NEED_BAIT"
                    )
                    self.set_phase(self.IDLE, now)
                return
            if now - self.last_bar > self.cast_loss * self.latency_scale:
                self._fail_cycle(now, "bar MEMANCING hilang tanpa ikan menggigit")
            return

        if phase == self.BITE:
            bar = self._bar_now
            if bar == "mem":
                self._finish_bite(now, "bar MEMANCING kembali muncul")
                return
            if bar == "bite":
                self.last_bite = now
                return
            if now - max(self.last_bite, self.last_press) >= self.bite_gap * self.latency_scale:
                self._finish_bite(now, "prompt mini-game selesai")
            return

        if phase == self.RECAST:
            if now - self.phase_time >= self.after_catch * self.latency_scale:
                self.set_phase(self.IDLE, now)
            return

        if phase == self.IDLE:
            if not self.cfg.get("cast_enabled", True):
                return
            if now - self.phase_time < self.idle_delay:
                return
            if self.cycle_failures >= self.max_fail:
                self.stop(
                    "terlalu banyak siklus gagal (%d) - cek posisi/umpan atau fokus jendela"
                    % self.cycle_failures,
                    ok=False,
                )
                return
            self._begin_cycle(now)

    async def tick(self, now: float, frame: np.ndarray):
        if self.stopped:
            return
        self.debug["ticks"] += 1
        H, W = frame.shape[:2]
        if (W, H) != (self.W, self.H):
            self.prepare(W, H)
        gray = to_gray(frame)
        self._layout_ready = False
        self.last_layout = None
        previous_phase = self.phase
        self._process(now, gray)
        if self.debug_sink is not None and (
            self.phase != previous_phase or self._layout_ready
        ):
            info = {
                "phase": self.phase,
                "layout": self.last_layout,
                "bait": self.last_bait_point,
                "use": self.last_use_point,
                "rois": self.roi,
                "W": self.W,
                "H": self.H,
                "metrics": self.metrics,
            }
            try:
                self.debug_sink(frame, gray, info)
            except Exception as exc:
                self.debug_sink = None
                self.log("Overlay debug dinonaktifkan: %s" % exc)

    # ---- diagnosa ------------------------------------------------------
    def save_diagnostics(self, path=None) -> Path:
        """Simpan transisi state + geometri ke JSON (mode debug/overlay)."""
        if path is None:
            folder = debug_dir()
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / ("autofish-transitions-%s.json" % time.strftime("%Y%m%d-%H%M%S"))
        path = Path(path)
        payload = {
            "profile": self.profile_key,
            "metrics": self.metrics,
            "scales": [[round(sx, 4), round(sy, 4)] for sx, sy in self.scales],
            "rois": {k: list(v) for k, v in self.roi.items()},
            "post_sequence": list(POST_KEY_SEQUENCE),
            "post_done": self.post_done,
            "press_log": [[round(float(t), 3), name] for t, name in self.press_log],
            "presses": self.key_presses,
            "catches": self.catches,
            "failures": self.cycle_failures,
            "transitions": self.transitions,
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            self.log("Gagal menulis diagnostik: %s" % exc)
        return path
