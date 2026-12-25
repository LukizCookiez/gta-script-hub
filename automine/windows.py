from __future__ import annotations

import ctypes
import time
from collections.abc import Callable
from ctypes.wintypes import POINT

import cv2
import numpy as np

from .config import Settings
from .engine import Action, Halt
from .vision import Point, scoreboard


class Desktop:
    """One foreground client per run. Never activate or restore a window."""

    def __init__(self, cfg: Settings, *, api=None, capture=None, log=None):
        if api is None:
            from autofish import winput as api

        self.api = api
        self.cfg = cfg
        self.log = log or (lambda _: None)
        api.enable_dpi_awareness()
        self.toggle = api.key_spec(cfg.hotkey_toggle)[0]
        self.quit = api.key_spec(cfg.hotkey_quit)[0]
        self.toggle_down = api.key_down(self.toggle)
        self.last_toggle = -1.0
        self.walking = False
        self.backing = False
        self.strafing_left = False
        self.window = None
        if capture is None:
            import mss

            capture = mss.MSS()
        self.capture = capture

    def hotkeys(self) -> tuple[bool, bool]:
        down = self.api.key_down(self.toggle)
        now = time.monotonic()
        toggle = down and not self.toggle_down and now - self.last_toggle >= 0.15
        if toggle:
            self.last_toggle = now
        self.toggle_down = down
        return toggle, self.api.key_down(self.quit)

    def feedback(self, frequency: int) -> None:
        if self.cfg.dry_run:
            return
        import winsound

        try:
            winsound.Beep(frequency, 55)
        except RuntimeError:
            # The session log also carries the signal on devices without audio.
            pass

    def _check(self) -> tuple[int, int, int, int]:
        hwnd = self.api.user32.GetForegroundWindow()
        rect = self.api.foreground_game_rect([self.cfg.target_process])
        if (
            not rect
            or not hwnd
            or hwnd != self.api.user32.GetForegroundWindow()
            or (self.window and self.window != (hwnd, rect))
        ):
            raise Halt("Fokus atau posisi jendela GTA berubah.")
        if self.api.key_down(0x09) or self.api.key_down(0x12):
            raise Halt("Lepaskan TAB/ALT dan tutup scoreboard sebelum mulai.")
        self.window = (hwnd, rect)
        return rect

    def grab(self) -> np.ndarray:
        x, y, w, h = self._check()
        shot = self.capture.grab({"left": x, "top": y, "width": w, "height": h})
        self._check()
        frame = cv2.cvtColor(np.asarray(shot), cv2.COLOR_BGRA2BGR)
        if scoreboard(frame):
            raise Halt("Scoreboard TAB masih terlihat.")
        return frame

    def _walk(self, hold: bool) -> None:
        if self.walking == hold:
            return
        api = self.api
        vk, scan, _ = api.key_spec("W")
        event = api.INPUT(type=api.INPUT_KEYBOARD)
        event.ki = api.KEYBDINPUT(
            wVk=vk, wScan=scan, dwFlags=0 if hold else api.KEYEVENTF_KEYUP
        )
        if not api._send_input(event):
            raise OSError("Gagal mengirim input W.")
        self.walking = hold

    def _movement_key(self, key: str, hold: bool) -> None:
        attribute = {"S": "backing", "A": "strafing_left"}[key]
        if getattr(self, attribute) == hold:
            return
        api = self.api
        vk, scan, _ = api.key_spec(key)
        event = api.INPUT(type=api.INPUT_KEYBOARD)
        event.ki = api.KEYBDINPUT(
            wVk=vk, wScan=scan, dwFlags=0 if hold else api.KEYEVENTF_KEYUP
        )
        if not api._send_input(event):
            raise OSError(f"Gagal mengirim input {key}.")
        setattr(self, attribute, hold)

    def _mouse(self, flags: int, dx: int = 0, dy: int = 0) -> None:
        event = self.api.INPUT(type=self.api.INPUT_MOUSE)
        event.mi = self.api.MOUSEINPUT(dx=dx, dy=dy, dwFlags=flags)
        if not self.api._send_input(event):
            raise OSError("Gagal mengirim input mouse.")

    def _verify_cursor(self, x: int, y: int) -> None:
        self._check()
        cursor = POINT()
        if (
            not self.api.user32.GetCursorPos(ctypes.byref(cursor))
            or max(abs(cursor.x - x), abs(cursor.y - y)) > 3
        ):
            raise Halt("Posisi kursor tidak sesuai target; klik dibatalkan.")

    def _click(self, point: Point, verify_click: Callable[[np.ndarray], bool]) -> bool:
        api = self.api
        x, y, w, h = self._check()
        if not (0 <= point[0] < w and 0 <= point[1] < h):
            raise Halt("Klik di luar client GTA.")
        x += point[0]
        y += point[1]
        flags = (
            api.MOUSEEVENTF_MOVE
            | api.MOUSEEVENTF_ABSOLUTE
            | api.MOUSEEVENTF_VIRTUALDESK
        )
        self._mouse(flags, *api.normalize_click(x, y, api.virtual_desktop_rect()))
        time.sleep(0.015)
        self._verify_cursor(x, y)
        time.sleep(0.085)
        if not verify_click(self.grab()):
            self.log("[INFO] Klik dilewati setelah pemeriksaan ulang pemindai.")
            return False
        self._verify_cursor(x, y)
        if api.key_down(self.toggle) or api.key_down(self.quit):
            return False
        self._mouse(api.MOUSEEVENTF_LEFTDOWN)
        try:
            time.sleep(0.075)
        finally:
            self._mouse(api.MOUSEEVENTF_LEFTUP)
        time.sleep(0.12)
        return True

    def apply(
        self, action: Action, *, verify_click: Callable[[np.ndarray], bool] | None = None
    ) -> None:
        if self.cfg.dry_run:
            return
        self._check()
        self._movement_key("S", action.back)
        self._movement_key("A", action.left)
        if action.walk_hold_sec is not None:
            self._walk(True)
            time.sleep(max(0.0, float(action.walk_hold_sec)))
            self._walk(False)
        else:
            self._walk(action.walk)
        if action.dx or action.dy:
            self._mouse(self.api.MOUSEEVENTF_MOVE, action.dx, action.dy)
        if action.alt:
            sent = (
                self.api.send_key("ALT", action.alt_hold_sec)
                if action.alt_hold_sec is not None
                else self.api.send_key("ALT")
            )
            if not sent:
                raise OSError("Gagal mengirim ALT.")
        if action.park:
            # Step off the hovered disk so its red state becomes visible again.
            x, y, w, h = self._check()
            safe_x, safe_y = x + round(w * 0.18), y + round(h * 0.48)
            self._mouse(
                self.api.MOUSEEVENTF_MOVE
                | self.api.MOUSEEVENTF_ABSOLUTE
                | self.api.MOUSEEVENTF_VIRTUALDESK,
                *self.api.normalize_click(
                    safe_x, safe_y, self.api.virtual_desktop_rect()
                ),
            )
            time.sleep(0.04)
            self._check()
        if action.click:
            if verify_click is None:
                raise Halt("Klik dibatalkan: panel pemindai tidak terdeteksi aktif.")
            if self._click(action.click, verify_click) and action.park_cursor:
                x, y, w, h = self._check()
                safe_x, safe_y = x + round(w * 0.18), y + round(h * 0.48)
                flags = (
                    self.api.MOUSEEVENTF_MOVE
                    | self.api.MOUSEEVENTF_ABSOLUTE
                    | self.api.MOUSEEVENTF_VIRTUALDESK
                )
                self._mouse(
                    flags,
                    *self.api.normalize_click(
                        safe_x, safe_y, self.api.virtual_desktop_rect()
                    ),
                )
                time.sleep(0.04)
                self._check()
                cursor = POINT()
                if not self.api.user32.GetCursorPos(ctypes.byref(cursor)):
                    raise Halt("Posisi kursor setelah park tidak terbaca.")
                actual = (cursor.x, cursor.y)
                self.log(
                    f"[INFO] cursor park client_rect={(x, y, w, h)} "
                    f"park_target={(safe_x, safe_y)} actual_cursor={actual}"
                )
                if max(abs(cursor.x - safe_x), abs(cursor.y - safe_y)) > 3:
                    raise Halt("Posisi kursor setelah park tidak sesuai target.")

    def release(self) -> None:
        try:
            self._movement_key("S", False)
            self._movement_key("A", False)
        finally:
            self._walk(False)
            self.window = None

    def close(self) -> None:
        try:
            self.release()
        finally:
            self.capture.close()
