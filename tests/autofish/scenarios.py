"""Uji state machine Bot dengan game tiruan (waktu maya, tanpa layar).

Menjalankan beberapa skenario: siklus normal, tombol '/' hilang (chat kosong),
huruf perintah 'i' hilang, Enter tidak masuk (chat tetap terbuka), dan tekanan
tombol mini-game hilang.

Pemakaian:  python tests/mock_test.py
"""

import asyncio
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import autofish.bot as af  # noqa: E402

FRAME = np.zeros((1078, 1918, 3), dtype=np.uint8)


class FakeGame:
    def __init__(self, glitches=()):
        self.t = 0.0
        self.cmd = str(af.DEFAULT_CONFIG.get("inventory_command", "i") or "")
        self.glitches = set(glitches)
        self.chat = None  # None atau dict(open_t, text)
        self.inv = False
        self.selected = None
        self.bar = None  # 'mem' | 'bite' | None
        self.bar_t0 = 0.0
        self.key = None
        self.key_t0 = 0.0
        self.seq = []
        self.steps_total = 0
        self.steps_done = 0
        self.events = []
        self.pressed_right = 0
        self.pressed_wrong = 0
        self.keys_seen = []
        self.drops = {k: v for k, v in []}

    # ---- aksi pemain ---------------------------------------------------
    def on_key(self, name, hold):
        t = self.t
        if name.lower() == "t":
            if self.chat is None:
                self.chat = {"open_t": t, "text": ""}
                self.events.append((t, "chat_open"))
            else:
                self.chat["text"] += "t"
        elif name == "/":
            if self.chat is not None:
                age = t - self.chat["open_t"]
                drop = "slash_lost" in self.glitches and not getattr(
                    self, "_slash_dropped", False
                )
                if age >= 0.20 and not drop:
                    self.chat["text"] += "/"
                elif drop:
                    self._slash_dropped = True
                    self.events.append((t, "slash_lost"))
        elif name == "ENTER":
            if self.chat is not None:
                drop = "enter_lost" in self.glitches and not getattr(
                    self, "_enter_dropped", False
                )
                if drop:
                    self._enter_dropped = True
                    self.events.append((t, "enter_lost"))
                else:
                    txt = self.chat["text"]
                    self.chat = None
                    self.events.append((t, "enter:%r" % txt))
                    if txt == "/" + self.cmd:
                        self._pending = getattr(self, "_pending", []) + [
                            (t + 0.15, "inv_open")
                        ]
        elif name == "ESC":
            if self.chat is not None:
                self.chat = None
                self.events.append((t, "chat_esc"))
        elif self.chat is not None and len(name) == 1 and name.isalnum():
            drop = "cmd_lost" in self.glitches and not getattr(
                self, "_cmd_dropped", False
            )
            if drop:
                self._cmd_dropped = True
                self.events.append((t, "cmd_lost:%s" % name))
            else:
                self.chat["text"] += name.lower()
        elif self.bar == "bite" and self.key is not None:
            if name == self.key:
                drop = "key_lost" in self.glitches and not getattr(
                    self, "_key_dropped", False
                )
                if drop:
                    self._key_dropped = True
                    self.events.append((t, "key_lost:%s" % name))
                    return
                self.pressed_right += 1
                self._pending = getattr(self, "_pending", []) + [(t + 0.25, "next_key")]
            else:
                self.pressed_wrong += 1
                self.events.append((t, "wrong:%s(shown %s)" % (name, self.key)))
                self._pending = getattr(self, "_pending", []) + [(t + 0.25, "next_key")]

    def on_click(self, x, y, hold):
        t = self.t
        if not self.inv:
            self.events.append((t, "click_outside:%d,%d" % (x, y)))
            return
        if abs(x - 547) <= 30 and abs(y - 392) <= 30:
            self.selected = "cacing"
            self.events.append((t, "select_cacing"))
        elif 1002 <= x <= 1253 and 512 <= y <= 560:
            if self.selected == "cacing":
                self.inv = False
                self.bar = "mem"
                self.bar_t0 = t + 0.25
                self._pending = getattr(self, "_pending", []) + [(t + 0.25, "bar_mem")]
                self.events.append((t, "use_ok"))
            else:
                self.events.append((t, "use_without_bait"))
        else:
            self.events.append((t, "click_other:%d,%d" % (x, y)))

    # ---- waktu ---------------------------------------------------------
    def advance(self, t):
        self.t = t
        pend = getattr(self, "_pending", [])
        keep = []
        for tt, ev in sorted(pend, key=lambda e: e[0]):
            if tt <= t:
                self._fire(ev)
            else:
                keep.append((tt, ev))
        self._pending = keep
        if self.bar == "mem" and t - self.bar_t0 >= 5.0:
            self.bar = "bite"
            self.bar_t0 = t
            self.steps_done = 0
            self.steps_total = 4
            self._next_key(t, first=True)
        if self.bar == "bite" and t - self.bar_t0 >= 9.0:
            self.end_bite()

    def _fire(self, ev):
        if ev == "inv_open":
            self.inv = True
            self.selected = None
            self.events.append((self.t, "inv_open"))
        elif ev == "bar_mem":
            pass
        elif ev == "next_key":
            self.steps_done += 1
            if self.steps_done >= self.steps_total:
                self.end_bite()
            else:
                self._next_key(self.t)

    def _next_key(self, t, first=False):
        pool = ["Y", "ALT", "N"]
        name = pool[self.steps_done % 3]
        if self.key == name:
            name = pool[(self.steps_done + 1) % 3]
        self.key = name
        self.key_t0 = t
        self.keys_seen.append((t, name))

    def end_bite(self):
        self.bar = None
        self.key = None
        self._pending = [
            (tt, e) for (tt, e) in getattr(self, "_pending", []) if e != "next_key"
        ]

    # ---- antarmuka untuk Bot (method di-override) ------------------------
    def match_key(self):
        if self.bar == "bite" and self.key:
            return self.key, 0.99
        return None, 0.0

    def match_bar(self):
        return self.bar

    def match_title(self):
        if self.inv:
            return {"score": 1.0, "x": 377, "y": 292, "f": 1.0, "w": 190, "h": 26}
        return None

    def chat_box_open(self):
        return self.chat is not None


class VirtualActuator:
    def __init__(self, bot, game):
        self.bot = bot
        self.game = game

    def press_key(self, name, hold=0.055):
        self.bot.actions.append((round(self.bot.clock(), 2), "key", name))
        self.game.on_key(name, hold)

    def click(self, x, y, hold=0.045):
        self.bot.actions.append((round(self.bot.clock(), 2), "click", int(x), int(y)))
        self.game.on_click(x, y, hold)


def make_bot(game, clock_box):
    cfg = dict(af.DEFAULT_CONFIG)
    bot = af.Bot(cfg, actuator=None, clock=lambda: clock_box[0], quiet=True)
    bot.act = VirtualActuator(bot, game)
    bot._match_key = lambda gray: game.match_key()
    bot._match_bar = lambda gray: game.match_bar()
    bot._match_title = lambda gray: game.match_title()
    bot._locate_bait = lambda gray: (547.0, 392.0, 0.99)
    bot._locate_use = lambda gray: (1120.0, 534.0, 0.99)
    bot._bait_selected = lambda frame, point: game.selected == "cacing"
    bot._chat_box_open = lambda gray: game.chat_box_open()
    return bot


async def run_scenario(name, glitches=(), duration=40.0, stop_after_catches=None):
    game = FakeGame(glitches)
    clock = [0.0]
    bot = make_bot(game, clock)
    af.to_gray_orig = af.to_gray
    af.to_gray = lambda rgb: np.zeros(
        rgb.shape[:2], dtype=np.uint8
    )  # abaikan isi frame
    try:
        t = 0.0
        while t < duration and not bot.stopped:
            game.advance(t)
            if stop_after_catches is not None and bot.catches >= stop_after_catches:
                break
            clock[0] = t
            await bot.tick(t, FRAME)
            t = round(t + 0.01, 3)
    finally:
        af.to_gray = af.to_gray_orig
    return game, bot


async def main():
    ok = True

    # 1) dua siklus penuh tanpa gangguan
    game, bot = await run_scenario("normal", stop_after_catches=2, duration=60.0)
    print(
        "[normal] catches=%d cycles=%d presses=%d wrong=%d pressed_right=%d"
        % (
            bot.catches,
            bot.cycle_count,
            bot.key_presses,
            game.pressed_wrong,
            game.pressed_right,
        )
    )
    print("   aksi awal:", bot.actions[:8])
    exp = [a[2] for a in bot.actions if a[1] == "key"][:4]
    good = (
        bot.catches == 2
        and game.pressed_wrong == 0
        and exp == ["t", "/", "i", "ENTER"]
        and bot.cycle_count == 2
        and bot.key_presses == 8
    )
    print("   ->", "OK" if good else "GAGAL", "| 4 aksi pertama:", exp)
    ok &= good

    # 2) '/' hilang (terlalu cepat / tidak masuk) -> chat kosong, harus ulangi otomatis
    game, bot = await run_scenario(
        "slash_lost", glitches=("slash_lost",), stop_after_catches=1, duration=20.0
    )
    print(
        "[slash_lost] catches=%d cycles=%d presses=%d wrong=%d events=%s"
        % (
            bot.catches,
            bot.cycle_count,
            bot.key_presses,
            game.pressed_wrong,
            [
                e
                for e in game.events
                if e[1]
                in ("slash_lost", "enter:''", "inv_open", "select_cacing", "use_ok")
            ],
        )
    )
    good = bot.catches == 1 and game.pressed_wrong == 0 and bot.cycle_count == 1
    print("   ->", "OK" if good else "GAGAL")
    ok &= good

    # 3) ENTER tidak masuk -> chat tetap terbuka berisi '/', bot harus ESC lalu ulangi
    game, bot = await run_scenario(
        "enter_lost", glitches=("enter_lost",), stop_after_catches=1, duration=20.0
    )
    print(
        "[enter_lost] catches=%d cycles=%d presses=%d wrong=%d events=%s"
        % (
            bot.catches,
            bot.cycle_count,
            bot.key_presses,
            game.pressed_wrong,
            [
                e
                for e in game.events
                if e[1]
                in ("enter_lost", "chat_esc", "inv_open", "select_cacing", "use_ok")
            ],
        )
    )
    good = bot.catches == 1 and game.pressed_wrong == 0 and bot.cycle_count == 1
    print("   ->", "OK" if good else "GAGAL")
    ok &= good

    # 4) tekanan tombol mini-game pertama hilang -> bot harus tekan ulang tombol yang sama
    game, bot = await run_scenario(
        "key_lost", glitches=("key_lost",), stop_after_catches=1, duration=25.0
    )
    print(
        "[key_lost] catches=%d presses=%d wrong=%d pressed_right=%d events=%s"
        % (
            bot.catches,
            bot.key_presses,
            game.pressed_wrong,
            game.pressed_right,
            [e for e in game.events if "lost" in e[1] or "wrong" in e[1]],
        )
    )
    good = bot.catches == 1 and game.pressed_wrong == 0 and game.pressed_right == 4
    print("   ->", "OK" if good else "GAGAL")
    ok &= good

    # 5) huruf perintah ('i') tidak masuk -> chat berisi '/' saja, harus ulangi otomatis
    game, bot = await run_scenario(
        "cmd_lost", glitches=("cmd_lost",), stop_after_catches=1, duration=20.0
    )
    print(
        "[cmd_lost] catches=%d cycles=%d presses=%d wrong=%d events=%s"
        % (
            bot.catches,
            bot.cycle_count,
            bot.key_presses,
            game.pressed_wrong,
            [
                e
                for e in game.events
                if e[1]
                in ("cmd_lost:i", "enter:'/'", "inv_open", "select_cacing", "use_ok")
            ],
        )
    )
    good = bot.catches == 1 and game.pressed_wrong == 0 and bot.cycle_count == 1
    print("   ->", "OK" if good else "GAGAL")
    ok &= good

    print("\nSEMUA OK" if ok else "\nADA YANG GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
