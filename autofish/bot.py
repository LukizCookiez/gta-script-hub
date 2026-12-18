"""State machine bot memancing (template matching, tanpa OCR)."""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from . import winput
from .config import DEFAULT_CONFIG as DEFAULT_CONFIG
from .vision import match_variants, read_template, rel_map, scaled_variants, to_gray

# Semua koordinat template/ROI diukur pada frame referensi 1918x1078.
REF_W, REF_H = 1918, 1078

ROIS = {
    "bar": (0.300, 0.790, 0.520, 0.875),  # judul bar MEMANCING / IKAN MENGGIGIT!
    "key": (0.360, 0.900, 0.490, 0.960),  # blok "[ KEY ]" di baris prompt
    "title": (0.100, 0.200, 0.450, 0.350),  # judul panel "Robertson Wilson"
    "bait": (0.180, 0.290, 0.510, 0.790),  # label umpan di dalam grid
    "use": (0.450, 0.380, 0.700, 0.660),  # tombol menu merah "Gunakan"
}

# Kotak chat input (untuk tahu apakah chat masih terbuka saat mengulang).
CHAT_X = (0.031, 0.407)
CHAT_INTERIOR_Y = (0.219, 0.245)
CHAT_TOP_Y = (0.2075, 0.2165)
CHAT_BOTTOM_Y = (0.2465, 0.2565)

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
        winput.send_click(ox + x, oy + y, hold)
        self.bot.actions.append((round(self.bot.clock(), 2), "click", int(x), int(y)))


class Bot:
    IDLE, OPENING, INVENTORY, PENDING, CASTING, BITE, COOLDOWN = (
        "IDLE",
        "OPENING",
        "INVENTORY",
        "PENDING",
        "CASTING",
        "BITE",
        "COOLDOWN",
    )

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
        self.use_retry = c.get("use_retry_ms", 900) / 1000.0
        self.retry_same = c.get("retry_same_key_ms", 550) / 1000.0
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
        self.inv_use_point = None
        self.inv_use_retries = 0
        self.inv_use_clicked = False
        self.cur_key = None
        self.last_press = -10.0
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
        self.sx = self.W / float(REF_W)
        self.sy = self.H / float(REF_H)
        self.roi = {
            k: (int(v[0] * W), int(v[1] * H), int(v[2] * W), int(v[3] * H))
            for k, v in ROIS.items()
        }
        self.var = {
            "bar_memancing": scaled_variants(
                self.base["bar_memancing"], self.sx, self.sy
            ),
            "bar_menggigit": scaled_variants(
                self.base["bar_menggigit"], self.sx, self.sy
            ),
            "inv_title": scaled_variants(self.base["inv_title"], self.sx, self.sy),
            "bait": scaled_variants(self.base["bait"], self.sx, self.sy),
            "use": scaled_variants(self.base["use"], self.sx, self.sy),
        }
        self.var_keys = {
            nm: scaled_variants(t, self.sx, self.sy) for nm, t in self.base_keys.items()
        }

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

    # ---- pencocokan template ------------------------------------------
    def _roi_rel(self, gray: np.ndarray, roi_key: str, margin: int = 8) -> np.ndarray:
        x0, y0, x1, y1 = self.roi[roi_key]
        hh, ww = gray.shape[:2]
        ex0, ey0 = max(0, x0 - margin), max(0, y0 - margin)
        ex1, ey1 = min(ww, x1 + margin), min(hh, y1 + margin)
        rel = rel_map(gray[ey0:ey1, ex0:ex1])
        return rel[y0 - ey0 : y1 - ey0, x0 - ex0 : x1 - ex0]

    def _match(self, gray: np.ndarray, roi_key: str, variants):
        x0, y0, _, _ = self.roi[roi_key]
        rel = self._roi_rel(gray, roi_key)
        m = match_variants(rel, variants)
        if m is None or m[0] < self.thr:
            return None
        score, lx, ly, f, tw, th = m
        return {"score": score, "x": x0 + lx, "y": y0 + ly, "f": f, "w": tw, "h": th}

    def _match_title(self, gray):
        return self._match(gray, "title", self.var["inv_title"])

    def _match_bar(self, gray):
        """Return 'mem', 'bite', atau None."""
        rel = self._roi_rel(gray, "bar")
        best = None
        for name, key in (("mem", "bar_memancing"), ("bite", "bar_menggigit")):
            m = match_variants(rel, self.var[key])
            if m is not None and m[0] >= self.thr and (best is None or m[0] > best[0]):
                best = (m[0], name)
        return best[1] if best else None

    def _match_key(self, gray):
        """Return (nama_tombol, skor) atau (None, 0)."""
        if not self.var_keys:
            return None, 0.0
        rel = self._roi_rel(gray, "key")
        best = None
        for nm in self.key_pool:
            m = match_variants(rel, self.var_keys[nm])
            if m is not None and (best is None or m[0] > best[0]):
                best = (m[0], nm)
        if best is None or best[0] < self.thr:
            return None, 0.0
        return best[1], best[0]

    def _chat_box_open(self, gray: np.ndarray) -> bool:
        H, W = gray.shape[:2]
        xa, xb = int(CHAT_X[0] * W), int(CHAT_X[1] * W)
        if xb - xa < 20:
            return False

        def band(fy):
            y0, y1 = int(fy[0] * H), max(int(fy[1] * H), int(fy[0] * H) + 1)
            return gray[y0:y1, xa:xb]

        inter = band(CHAT_INTERIOR_Y)
        top = band(CHAT_TOP_Y)
        bot = band(CHAT_BOTTOM_Y)
        dark = float((inter < 20).mean())
        top_b = float((top.max(0) > 110).mean())
        bot_b = float((bot.max(0) > 110).mean())
        return dark >= 0.90 and top_b >= 0.60 and bot_b >= 0.60

    # ---- aksi ----------------------------------------------------------
    def _press(self, key: str, now: float):
        self.act.press_key(key, self.key_hold)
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
    def _on_key_prompt(self, now: float, key: str, score: float):
        if self.phase != self.BITE:
            self.set_phase(self.BITE, now, "Ikan menggigit! (tekan tombol acak)")
            self.cur_key = None
            self.last_press = -10.0
        self.last_bite = now
        self.last_bar = now
        if key != self.cur_key:
            self.cur_key = key
            self._press(key, now)
            self.log(
                "Tekan [ %s ] (mini-game #%d, tekanan ke-%d)"
                % (key, self.catches + 1, self.key_presses)
            )
        elif now - self.last_press >= self.retry_same:
            # tombol belum berganti -> kemungkinan tekanan sebelumnya tidak masuk
            self._press(key, now)
            self.log("Tekan ulang [ %s ] (belum berganti)" % key)

    # ---- buka inventaris lewat chat ------------------------------------
    def _begin_cycle(self, now: float):
        self.cycle_count += 1
        self.attempts = 0
        self.set_phase(self.OPENING, now)
        self.open_idx = 0
        self.open_wait = False
        self.stage_time = now
        self.log(
            'Siklus #%d: buka inventaris ("/%s") -> pakai umpan'
            % (self.cycle_count, self.cfg.get("inventory_command", "i"))
        )

    def _opening_step(self, now: float, gray: np.ndarray):
        # fase tunggu panel (setelah Enter)
        if self.open_wait:
            if self._match_title(gray) is not None:
                self.set_phase(
                    self.INVENTORY, now, "Inventaris terbuka -> klik Cacing + Gunakan"
                )
                self.inv_title_seen = now
                self.inv_step = "BAIT"
                self.inv_step_time = now
                self.inv_use_clicked = False
                self.inv_use_point = None
                self.inv_use_retries = 0
                return
            if now - self.stage_time >= self.open_timeout:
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
        m = self._match(gray, "bait", self.var["bait"])
        if m is not None:
            x = m["x"] + BAIT_DX * self.sx * m["f"]
            y = m["y"] + BAIT_DY * self.sy * m["f"]
            return x, y, m["score"]
        cell = self.cfg.get("bait_cell") or FALLBACK_BAIT
        self.log(
            "Label %s tidak dikenali (skor rendah) - pakai koordinat cadangan"
            % self.cfg.get("bait_label", "Cacing")
        )
        return cell[0] * self.W, cell[1] * self.H, 0.0

    def _locate_use(self, gray: np.ndarray):
        m = self._match(gray, "use", self.var["use"])
        if m is not None:
            return m["x"] + m["w"] / 2.0, m["y"] + m["h"] / 2.0, m["score"]
        b = self.cfg.get("use_button") or FALLBACK_USE
        self.log("Tombol Gunakan tidak dikenali - pakai koordinat cadangan")
        return b[0] * self.W, b[1] * self.H, 0.0

    def _inventory_step(self, now: float, gray: np.ndarray):
        if self.inv_step == "BAIT":
            x, y, sc = self._locate_bait(gray)
            self.act.click(x, y)
            if sc:
                self.log("Klik Cacing di (%d, %d) skor %.2f" % (int(x), int(y), sc))
            self.inv_step = "USE"
            self.inv_step_time = now
        elif self.inv_step == "USE":
            if now - self.inv_step_time >= self.bait_delay:
                x, y, sc = self._locate_use(gray)
                self.act.click(x, y)
                self.inv_use_point = (x, y)
                self.inv_use_clicked = True
                self.inv_step = "WAIT_CLOSE"
                self.inv_step_time = now
                if sc:
                    self.log(
                        "Klik Gunakan di (%d, %d) skor %.2f" % (int(x), int(y), sc)
                    )
        elif self.inv_step == "WAIT_CLOSE":
            if now - self.inv_step_time >= self.use_retry:
                if self.inv_use_retries < 2:
                    self.inv_use_retries += 1
                    self.act.click(self.inv_use_point[0], self.inv_use_point[1])
                    self.inv_step_time = now
                    self.log(
                        "Panel belum tertutup -> klik Gunakan lagi (%d)"
                        % self.inv_use_retries
                    )
                else:
                    self._fail_cycle(
                        now, "tombol Gunakan tidak bereaksi (panel tetap terbuka)"
                    )

    # ---- satu tick -----------------------------------------------------
    async def tick(self, now: float, frame: np.ndarray):
        if self.stopped:
            return
        self.debug["ticks"] += 1
        H, W = frame.shape[:2]
        if (W, H) != (self.W, self.H):
            self.prepare(W, H)
        gray = to_gray(frame)
        phase = self.phase

        # 1) prompt tombol (respons tercepat; dicek di semua fase)
        key, score = self._match_key(gray)
        if key:
            self._on_key_prompt(now, key, score)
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
                self.set_phase(self.BITE, now, "Ikan menggigit! (tekan tombol acak)")
            elif now - self.phase_time > self.pending_timeout:
                self._fail_cycle(
                    now, "bar MEMANCING tidak muncul setelah umpan dipakai"
                )
            return

        if phase == self.CASTING:
            bar = self._match_bar(gray)
            if bar == "mem":
                self.last_bar = now
            elif bar == "bite":
                self.last_bar = now
                self.last_bite = now
                self.set_phase(self.BITE, now, "Ikan menggigit! (tekan tombol acak)")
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
                self.set_phase(
                    self.COOLDOWN, now, "Mini-game selesai (total %d)" % self.catches
                )
            return

        if phase == self.COOLDOWN:
            if now - self.phase_time >= self.after_catch:
                self.set_phase(self.IDLE, now)
            return

        # 3) fase inventaris
        if phase == self.INVENTORY:
            if self._match_title(gray) is not None:
                self.inv_title_seen = now
                self._inventory_step(now, gray)
                return
            if now - self.inv_title_seen >= 0.15:
                if self.inv_use_clicked:
                    self.set_phase(
                        self.PENDING, now, "Umpan dipakai -> menunggu bar MEMANCING"
                    )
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
                self.stop(
                    "terlalu banyak siklus gagal (%d) - cek posisi/umpan atau fokus jendela"
                    % self.cycle_failures,
                    ok=False,
                )
                return
            self._begin_cycle(now)
