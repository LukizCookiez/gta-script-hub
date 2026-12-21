"""Entry point bot yang bisa dipanggil dari CLI, GUI (thread), atau tes.

run_fishing(cfg=None, ...)    siklus lengkap: buka tas, pakai umpan, mini-game
run_inventory(cfg=None, ...)  hanya buka tas + pakai umpan lalu selesai
run_minigame(cfg=None, ...)   hanya mini-game (casting manual)
run_calibration(...)          kalibrasi frame -> profil + overlay debug
run_replay(folder, cfg, ...)  uji offline dari folder frame
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import time

from . import winput
from .bot import Bot, NullActuator, RunResult
from .config import load_config
from .pacing import AdaptivePacer
from .vision import ReplaySource, ScreenSource


def _game_targets(cfg) -> list[str]:
    """Target proses game yang dinormalkan, tanpa proses hub sendiri."""
    own = set(winput.OWN_PROCESS_NAMES) if hasattr(winput, "OWN_PROCESS_NAMES") else {
        "gta-script-hub.exe",
        "gta-script-hub",
    }
    try:
        exe = os.path.basename(sys.executable or "").lower()
        if exe:
            own.add(exe)
    except Exception:
        pass
    raw = cfg.get("target_processes", ["gta_sa.exe"]) or []
    targets: list[str] = []
    for entry in raw:
        name = os.path.basename(str(entry).strip().lower())
        if not name or name in own:
            continue
        if name not in targets:
            targets.append(name)
    return targets or ["gta_sa.exe"]


def _stamp(msg: str) -> str:
    return "[%s] %s" % (time.strftime("%H:%M:%S"), msg)


def _try_activate_game(targets, log=None, state=None) -> bool:
    """Fokuskan jendela game lewat allowlist proses; aman bila gagal.

    ``state`` menyimpan hasil percobaan terakhir agar log tidak berulang tiap
    0.5 dtk; reset ke None setiap fokus game kembali normal.
    """
    activate = getattr(winput, "activate_game_window", None)
    ok = False
    if activate is not None:
        try:
            ok = bool(activate(targets))
        except Exception:
            ok = False
    if state is not None:
        previous = state.get("ok")
        if previous is None or previous != ok:
            state["ok"] = ok
            if log is not None:
                if ok:
                    log(
                        _stamp(
                            "Jendela game difokuskan otomatis"
                            " (hub diminimalkan bila perlu)"
                        )
                    )
                else:
                    log(
                        _stamp(
                            "Fokus otomatis gagal; pastikan jendela game"
                            " tidak tertutup aplikasi lain"
                        )
                    )
    return ok


def _logger(log):
    return log or (lambda msg: print(msg, flush=True))


def _overlay_enabled(cfg) -> bool:
    return bool(cfg.get("debug_overlay", False)) or os.environ.get(
        "GTA_HUB_DEBUG_OVERLAY"
    ) == "1"


def _make_debug_sink(cfg, log):
    if not _overlay_enabled(cfg):
        return None
    from .calibration import save_debug_overlay

    last = [0.0]

    def sink(frame, gray, info):
        now = time.monotonic()
        if last[0] and now - last[0] < 1.0:
            return
        last[0] = now
        try:
            path = save_debug_overlay(
                frame,
                layout=info.get("layout"),
                bait_px=info.get("bait"),
                use_px=info.get("use"),
                lines=[
                    "fase=%s %sx%s"
                    % (info.get("phase"), info.get("W"), info.get("H"))
                ],
                rois=info.get("rois"),
            )
            log(_stamp("Overlay debug: %s" % path))
        except Exception as exc:
            log(_stamp("Overlay debug gagal: %r" % exc))

    return sink


def _pacer_for(cfg):
    if not cfg.get("adaptive_pacing", True):
        return None
    return AdaptivePacer(cfg, clock=time.monotonic)


class StatusPump:
    """Kirim ringkasan status ke GUI, dibatasi agar tidak membanjiri antrean."""

    def __init__(self, on_event):
        self._on_event = on_event
        self._key = None
        self._t = 0.0

    def __call__(self, bot: Bot, focused, paused: bool, force: bool = False):
        if not self._on_event:
            return
        key = (
            bot.phase,
            bot.cycle_count,
            bot.catches,
            bot.key_presses,
            bot.cycle_failures,
            focused,
            paused,
        )
        now = time.monotonic()
        if not force and key == self._key and now - self._t < 0.5:
            return
        self._key, self._t = key, now
        try:
            self._on_event(
                {
                    "type": "status",
                    "phase": bot.phase,
                    "cycles": bot.cycle_count,
                    "catches": bot.catches,
                    "presses": bot.key_presses,
                    "failures": bot.cycle_failures,
                    "focused": focused,
                    "paused": bool(paused),
                }
            )
        except Exception:
            pass


async def _run_live_async(
    mode, cfg, log, stop_event, pause_event, on_event
) -> RunResult:
    winput.enable_dpi_awareness()
    src = ScreenSource()
    try:
        return await _run_live_loop(
            mode, cfg, log, stop_event, pause_event, on_event, src
        )
    finally:
        src.close()


async def _run_live_loop(
    mode, cfg, log, stop_event, pause_event, on_event, src
) -> RunResult:
    bot = Bot(cfg, log=log)
    sink = _make_debug_sink(cfg, log)
    if sink is not None:
        bot.debug_sink = sink
    pacer = _pacer_for(cfg)
    input_mode = winput.set_input_mode(cfg.get("input_mode", "vk"))
    toggle_name = cfg.get("hotkey_toggle", "F8")
    quit_name = cfg.get("hotkey_quit", "F10")
    try:
        toggle_vk = winput.key_spec(toggle_name)[0]
    except ValueError:
        log(_stamp("Hotkey %s tidak dikenal - pakai F8" % toggle_name))
        toggle_vk, toggle_name = winput.key_spec("F8")[0], "F8"
    try:
        quit_vk = winput.key_spec(quit_name)[0]
    except ValueError:
        log(_stamp("Hotkey %s tidak dikenal - pakai F10" % quit_name))
        quit_vk, quit_name = winput.key_spec("F10")[0], "F10"
    targets = _game_targets(cfg)
    bot.focus_probe = lambda: winput.foreground_game_rect(targets) is not None
    no_cast = not cfg.get("cast_enabled", True)

    log("=" * 64)
    log(
        " Auto Fishing (%s)"
        % ("mini-game saja" if mode == "minigame" else "memancing lengkap")
    )
    log(" Target: %s | pool tombol: %s" % (", ".join(targets), ", ".join(bot.key_pool)))
    log(" Input: %s (hold %.0f ms, jeda %.0f ms)" % (
        input_mode, bot.key_hold * 1000.0, bot.key_gap * 1000.0
    ))
    log(" %s = mulai/jeda | %s = keluar | Ctrl+C = keluar" % (toggle_name, quit_name))
    if no_cast:
        log(" Mode tanpa buka tas: hanya mini-game (casting manual)")
    log("=" * 64)

    pump = StatusPump(on_event)
    prev_toggle = prev_quit = False
    focus_warned = False
    focus_try_at = -1e9
    focus_state = {"ok": None}
    cancelled = False
    paused = False
    tick_errors = 0
    last_size = None

    while not bot.stopped:
        if stop_event.is_set():
            bot.stop("dihentikan dari aplikasi")
            cancelled = True
            break
        tg = winput.key_down(toggle_vk)
        if tg and not prev_toggle:
            if pause_event is not None:
                if pause_event.is_set():
                    pause_event.clear()
                else:
                    pause_event.set()
            else:
                bot.paused = not bot.paused
            log(
                _stamp(
                    "DIJEDA"
                    if (
                        bot.paused or (pause_event is not None and pause_event.is_set())
                    )
                    else "MULAI"
                )
            )
            winput.beep(
                660
                if (bot.paused or (pause_event is not None and pause_event.is_set()))
                else 990,
                120,
            )
        prev_toggle = tg
        qt = winput.key_down(quit_vk)
        if qt and not prev_quit:
            bot.stop("keluar lewat %s" % quit_name)
            cancelled = True
            break
        prev_quit = qt

        paused = bool(bot.paused or (pause_event is not None and pause_event.is_set()))
        work = 0.0
        if not paused:
            rect = winput.foreground_game_rect(targets)
            if rect is None:
                now_focus = time.monotonic()
                if now_focus - focus_try_at >= 0.5:
                    focus_try_at = now_focus
                    if _try_activate_game(targets, log, focus_state):
                        rect = winput.foreground_game_rect(targets)
            if rect is None:
                bot.handle_focus_loss(time.monotonic())
                if not focus_warned:
                    log(
                        _stamp(
                            "Menunggu jendela game aktif (sekarang: %s)"
                            % winput.foreground_process_name()
                        )
                    )
                    focus_warned = True
                pump(bot, False, False)
                await asyncio.sleep(0.1)
                continue
            focus_warned = False
            focus_state["ok"] = None
            bot.handle_focus_regained(time.monotonic())
            try:
                work_started = time.monotonic()
                frame = src.grab_frame(rect)
                bot.client_origin = (rect[0], rect[1])
                await bot.tick(time.monotonic(), frame)
                if last_size != (rect[2], rect[3]):
                    last_size = (rect[2], rect[3])
                    log(
                        _stamp(
                            "Client %dx%d (%s, ws=%s, skala %.3f/%.3f)"
                            % (
                                rect[2],
                                rect[3],
                                bot.metrics.get("bucket", bot.aspect_bucket),
                                bot.metrics.get("widescreen", "-"),
                                bot.sx,
                                bot.sy,
                            )
                        )
                    )
                work = max(0.0, time.monotonic() - work_started)
                if pacer is not None:
                    pacer.observe(work)
                    bot.latency_scale = pacer.timeout_scale
                tick_errors = 0
            except Exception as exc:
                log(_stamp("error tick: %r" % exc))
                tick_errors += 1
                if tick_errors >= 4:
                    raise RuntimeError(
                        "capture/tick gagal 4 kali berturut-turut"
                    ) from exc
                await asyncio.sleep(0.2)
            pump(bot, True, False)
        else:
            pump(bot, None, True)
        await asyncio.sleep(pacer.delay(work) if pacer is not None else 0.004)

    pump(bot, None, paused, force=True)
    if _overlay_enabled(cfg):
        try:
            log(_stamp("Transisi state: %s" % bot.save_diagnostics()))
        except Exception as exc:
            log(_stamp("Gagal simpan transisi: %r" % exc))
    if cfg.get("beep_on_stop", True):
        winput.beep(440, 350)
    log(
        _stamp(
            "Riwayat: siklus=%d, mini-game=%d, tombol ditekan=%d"
            % (bot.cycle_count, bot.catches, bot.key_presses)
        )
    )
    log(_stamp("Alasan berhenti: %s" % (bot.stop_reason or "-")))
    return RunResult(
        mode=mode,
        ok=bot.stop_ok,
        reason=bot.stop_reason or "-",
        cycles=bot.cycle_count,
        catches=bot.catches,
        presses=bot.key_presses,
        failures=bot.cycle_failures,
        cancelled=cancelled,
        profile_key=bot.profile_key or "",
    )


async def _run_inventory_async(cfg, log, stop_event, on_event) -> RunResult:
    winput.enable_dpi_awareness()
    src = ScreenSource()
    try:
        return await _run_inventory_loop(cfg, log, stop_event, on_event, src)
    finally:
        src.close()


async def _run_inventory_loop(cfg, log, stop_event, on_event, src) -> RunResult:
    cfg = dict(cfg)
    cfg["cast_enabled"] = False
    bot = Bot(cfg, log=log)
    sink = _make_debug_sink(cfg, log)
    if sink is not None:
        bot.debug_sink = sink
    winput.set_input_mode(cfg.get("input_mode", "vk"))
    pacer = _pacer_for(cfg)
    targets = _game_targets(cfg)
    bot.focus_probe = lambda: winput.foreground_game_rect(targets) is not None
    timeout = cfg.get("inventory_timeout_ms", 20000) / 1000.0
    quit_name = cfg.get("hotkey_quit", "F10")
    try:
        quit_vk = winput.key_spec(quit_name)[0]
    except ValueError:
        quit_name = "F10"
        quit_vk = winput.key_spec(quit_name)[0]
    cmd = cfg.get("inventory_command", "i")

    log("=" * 64)
    log(
        ' Tes Umpan - buka inventaris ("/%s") lalu klik %s + Gunakan'
        % (cmd, cfg.get("bait_label", "Cacing"))
    )
    log(" Target: %s | %s = keluar" % (", ".join(targets), quit_name))
    log("=" * 64)

    pump = StatusPump(on_event)
    t0 = time.monotonic()
    bot._begin_cycle(time.monotonic())
    focus_warned = False
    focus_try_at = -1e9
    focus_state = {"ok": None}
    cancelled = False
    ok = False
    reason = ""
    tick_errors = 0

    while True:
        if stop_event.is_set():
            reason, cancelled = "dihentikan dari aplikasi", True
            break
        if winput.key_down(quit_vk):
            reason, cancelled = "keluar lewat %s" % quit_name, True
            break
        if time.monotonic() - t0 > timeout:
            reason = "tes umpan melebihi %.0f dtk" % timeout
            break
        rect = winput.foreground_game_rect(targets)
        if rect is None:
            now_focus = time.monotonic()
            if now_focus - focus_try_at >= 0.5:
                focus_try_at = now_focus
                if _try_activate_game(targets, log, focus_state):
                    rect = winput.foreground_game_rect(targets)
        if rect is None:
            bot.handle_focus_loss(time.monotonic())
            if not focus_warned:
                log(
                    _stamp(
                        "Menunggu jendela game aktif (sekarang: %s)"
                        % winput.foreground_process_name()
                    )
                )
                focus_warned = True
            pump(bot, False, False)
            await asyncio.sleep(0.1)
            continue
        focus_warned = False
        focus_state["ok"] = None
        bot.handle_focus_regained(time.monotonic())
        work = 0.0
        try:
            work_started = time.monotonic()
            frame = src.grab_frame(rect)
            bot.client_origin = (rect[0], rect[1])
            await bot.tick(time.monotonic(), frame)
            work = max(0.0, time.monotonic() - work_started)
            if pacer is not None:
                pacer.observe(work)
                bot.latency_scale = pacer.timeout_scale
            tick_errors = 0
        except Exception as exc:
            log(_stamp("error tick: %r" % exc))
            tick_errors += 1
            if tick_errors >= 4:
                raise RuntimeError("capture/tick gagal 4 kali berturut-turut") from exc
            await asyncio.sleep(0.2)
            continue
        pump(bot, True, False)
        if bot.phase == bot.PENDING:
            ok, reason = True, "umpan berhasil dipakai"
            break
        if bot.phase == bot.IDLE and bot.cycle_failures > 0:
            reason = bot.last_failure or "gagal membuka inventaris / memakai umpan"
            break
        await asyncio.sleep(pacer.delay(work) if pacer is not None else 0.004)

    if _overlay_enabled(cfg):
        try:
            log(_stamp("Transisi state: %s" % bot.save_diagnostics()))
        except Exception as exc:
            log(_stamp("Gagal simpan transisi: %r" % exc))
    if ok:
        log(_stamp("Selesai: " + reason))
    else:
        log(_stamp(("Dihentikan: " if cancelled else "Gagal: ") + reason))
    return RunResult(
        mode="inventory",
        ok=ok,
        reason=reason,
        cycles=bot.cycle_count,
        failures=bot.cycle_failures,
        cancelled=cancelled,
    )


def _run_mode(
    mode,
    cfg=None,
    config_file=None,
    log=None,
    stop_event=None,
    pause_event=None,
    on_event=None,
) -> RunResult:
    log = _logger(log)
    cfg = dict(cfg) if cfg is not None else load_config(config_file, log=log)
    if mode == "minigame":
        cfg["cast_enabled"] = False
    return asyncio.run(
        _run_live_async(
            mode, cfg, log, stop_event or threading.Event(), pause_event, on_event
        )
    )


def run_fishing(
    cfg=None,
    *,
    config_file=None,
    log=None,
    stop_event=None,
    pause_event=None,
    on_event=None,
) -> RunResult:
    """Bot lengkap: buka tas -> pakai umpan -> mini-game, mengulang sampai dihentikan."""
    return _run_mode(
        "fishing", cfg, config_file, log, stop_event, pause_event, on_event
    )


def run_minigame(
    cfg=None,
    *,
    config_file=None,
    log=None,
    stop_event=None,
    pause_event=None,
    on_event=None,
) -> RunResult:
    """Hanya mini-game; casting/buka tas dilakukan manual."""
    return _run_mode(
        "minigame", cfg, config_file, log, stop_event, pause_event, on_event
    )


def run_inventory(
    cfg=None, *, config_file=None, log=None, stop_event=None, on_event=None
) -> RunResult:
    """Tes cepat: buka inventaris, klik Cacing + Gunakan, lalu selesai."""
    log = _logger(log)
    cfg = dict(cfg) if cfg is not None else load_config(config_file, log=log)
    return asyncio.run(
        _run_inventory_async(cfg, log, stop_event or threading.Event(), on_event)
    )


def run_calibration(
    cfg=None,
    *,
    config_file=None,
    log=None,
    stop_event=None,
    frame=None,
    out_dir=None,
    widescreen=None,
) -> RunResult:
    """Ambil frame (atau pakai frame langsung), simpan profil + overlay PNG."""
    log = _logger(log)
    cfg = dict(cfg) if cfg is not None else load_config(config_file, log=log)
    stop_event = stop_event or threading.Event()
    from .calibrator import calibrate_frame

    captured = frame
    if captured is None:
        winput.enable_dpi_awareness()
        targets = _game_targets(cfg)
        src = ScreenSource()
        try:
            warned = False
            try_at = -1e9
            focus_state = {"ok": None}
            while not stop_event.is_set():
                rect = winput.foreground_game_rect(targets)
                if rect is None:
                    now_focus = time.monotonic()
                    if now_focus - try_at >= 0.5:
                        try_at = now_focus
                        if _try_activate_game(targets, log, focus_state):
                            rect = winput.foreground_game_rect(targets)
                if rect is None:
                    if not warned:
                        log(
                            _stamp(
                                "Menunggu jendela game aktif (sekarang: %s)"
                                % winput.foreground_process_name()
                            )
                        )
                        warned = True
                    time.sleep(0.1)
                    continue
                captured = src.grab_frame(rect)
                break
        finally:
            src.close()
    if captured is None:
        reason = "kalibrasi dibatalkan"
        log(_stamp("Gagal: " + reason))
        return RunResult(mode="calibrate", ok=False, reason=reason, cancelled=True)
    try:
        result = calibrate_frame(
            cfg,
            captured,
            widescreen=widescreen,
            config_path=config_file,
            out_dir=out_dir,
            log=log,
        )
    except Exception as exc:
        log(_stamp("Kalibrasi gagal: %s" % exc))
        return RunResult(mode="calibrate", ok=False, reason=str(exc))
    bait, use = result["bait"], result["use"]
    reason = "profil %s %s" % (
        result["key"],
        "disimpan" if result["config_path"] else "siap",
    )
    log(_stamp("Kalibrasi selesai: " + reason))
    log(
        _stamp(
            "Titik: umpan=(%.0f, %.0f) gunakan=(%.0f, %.0f) sel=%d"
            % (bait[0], bait[1], use[0], use[1], len(result["layout"].cells))
        )
    )
    if result["overlay_path"]:
        log(_stamp("Overlay debug: %s" % result["overlay_path"]))
    return RunResult(
        mode="calibrate",
        ok=True,
        reason=reason,
        profile_key=result["key"],
        overlay_path=result["overlay_path"] or "",
    )


async def run_replay(
    folder: str,
    cfg: dict,
    dt: float = 0.1,
    verbose: bool = True,
    *,
    overlay=None,
    overlay_dir=None,
):
    """Uji offline dari folder frame; mengembalikan Bot (untuk diperiksa tes)."""
    from .calibration import save_debug_overlay

    src = ReplaySource(folder)
    bot = Bot(cfg, quiet=True)
    bot.act = NullActuator(bot)
    t0 = 0.0
    bot.clock = lambda: t0
    bot.phase_time = 0.0
    overlay_on = _overlay_enabled(cfg) if overlay is None else bool(overlay)
    print("Replay %d frame %dx%d, dt=%.2fs" % (len(src.files), src.W, src.H, dt))

    prev_phase = None
    for i, _f in enumerate(src.files):
        src.index = i
        now = i * dt
        t0 = now
        frame = src.grab_frame()
        await bot.tick(now, frame)
        if bot.phase != prev_phase:
            if verbose:
                print("  t=%.2f -> %s" % (now, bot.phase))
            if overlay_on:
                path = save_debug_overlay(
                    frame,
                    layout=bot.last_layout,
                    bait_px=bot.last_bait_point,
                    use_px=bot.last_use_point,
                    lines=[
                        "replay t=%.2f fase=%s %dx%d"
                        % (now, bot.phase, src.W, src.H)
                    ],
                    rois=bot.roi,
                    out_dir=overlay_dir,
                    name="replay_%04d_%s" % (i, bot.phase.lower()),
                )
                if verbose:
                    print("  overlay: %s" % path)
            prev_phase = bot.phase
        if bot.stopped:
            break

    print(
        "Siklus: %d | mini-game selesai: %d | tombol ditekan: %d | kegagalan: %d"
        % (bot.cycle_count, bot.catches, bot.key_presses, bot.cycle_failures)
    )
    print(
        "Aksi tercatat: %d (key=%d, click=%d)"
        % (
            len(bot.actions),
            sum(1 for a in bot.actions if a[1] == "key"),
            sum(1 for a in bot.actions if a[1] == "click"),
        )
    )
    if verbose:
        for a in bot.actions[:25]:
            print("  ", a)
    return bot
