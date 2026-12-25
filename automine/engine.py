from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from math import atan2, degrees, dist

from .config import Settings
from .vision import Observation, Point, Radar, movement

ZONE_ENTRY_RED = 0.48
ZONE_RESIDUAL_RED = 0.14
SMELT_TARGET = (0.25, -0.18)
SMELT_RADIUS = 0.45
SMELT_MAX_Y = 0.30
SMELT_WINDOW_X = (-0.10, 0.85)
SMELT_STOP_SETTLE_SEC = 0.35
SMELT_TAP_SEC = 0.12
SMELT_TAP_DISTANCE = 1.8


class Halt(RuntimeError):
    """Keadaan tidak cukup pasti untuk melanjutkan input otomatis."""


@dataclass(frozen=True)
class Action:
    walk: bool = False
    back: bool = False
    left: bool = False
    dx: int = 0
    alt: bool = False
    click: Point | None = None
    dy: int = 0
    alt_hold_sec: float | None = None
    # When set with walk=True, tap W for this long and release it before the
    # next vision tick. Used near the smelter so a full tick of walking does
    # not coast past the interaction point.
    walk_hold_sec: float | None = None
    park_cursor: bool = False
    # Move the cursor away without clicking (hover hides the next red target).
    park: bool = False


class Engine:
    def __init__(self, cfg: Settings, log: Callable[[str], None]):
        self.cfg = cfg
        self.log = log
        self.state = "CHECK_INITIAL_ROCK"
        self.now = 0.0
        self.entered: float | None = None
        self.cycles = 0
        self.failures = 0
        self.attempts: Counter[str] = Counter()
        self.probe_dx = 0
        self.carrying = False
        self.hidden_since: float | None = None
        self.last_click: Point | None = None
        self.probe_heading: float | None = None
        self.start_probe = False
        self.empty_confirmed = False
        self.zone_at: float | None = None
        self.last_steer_at = -1.0
        self.last_heading: float | None = None
        self.guided = False
        self.lost_at: float | None = None
        self.past_corner = False
        self.chat_before = 0
        self.density_fill_px: int | None = None
        self.last_click_at = -float("inf")
        self.no_progress_at = 0.0
        self.reclick_count = 0
        self.scan_target: Point | None = None
        self.scanner_reopens = 0
        self.scanner_closed_at: float | None = None
        self.smelt_alt_at = 0.0
        self.smelt_retries = 0
        self.beacon_turn_after = 0.0
        self.nudge_radar: Radar | None = None
        self.nudge_back = False
        self.nudge_settle = False
        self.hover_park_at = -float("inf")
        self.beacon_last: float | None = None
        self.smelt_busy_wait = False
        self.smelt_progress_at = 0.0
        self.smelt_progress_radar: Radar | None = None
        self.smelt_pulse_walk = False
        self.smelt_stop_at: float | None = None
        self.smelt_prompt_wait_at: float | None = None

    def _enter(self, state: str) -> None:
        self.state = state
        self.entered = self.now
        self.log(f"[INFO] t={self.now:.2f} state={state}")
        if state == "WAIT_SMELTING":
            self._reset_smelt_retry("masuk WAIT_SMELTING")
        elif state == "TURN_TO_MINE":
            self.smelt_busy_wait = False

    def _panel_scores(self, obs: Observation) -> str:
        return (
            f"smelter={obs.scores.get('smelter', 0.0):.3f} "
            f"scanner={obs.scores.get('scanner', 0.0):.3f} "
            f"threshold={self.cfg.match_threshold:.2f} "
            f"smelt_busy={obs.scores.get('smelt_busy', 0.0):.3f}"
        )

    def _reset_smelt_retry(self, reason: str) -> None:
        local = self.smelt_retries
        panel = self.attempts.get("Panel peleburan belum muncul", 0)
        self.smelt_retries = 0
        self.attempts.pop("Panel peleburan belum muncul", None)
        if local or panel:
            self.log(
                f"[INFO] Reset retry peleburan ({reason}): lokal={local} "
                f"global_panel={panel}."
            )

    def _smelter_near(self, obs: Observation) -> bool:
        return obs.scores.get("smelter", 0.0) >= max(
            0.0, self.cfg.match_threshold - 0.08
        )

    def _smelt_panel_active(self, obs: Observation) -> bool:
        return obs.smelter or obs.smelt_busy or self._smelter_near(obs)

    @staticmethod
    def _radar_delta(before: Radar | None, after: Radar | None) -> float | None:
        if before is None or after is None:
            return None
        return dist((before.x, before.y), (after.x, after.y))

    def _retry(self, reason: str) -> None:
        self.failures += 1
        self.attempts[reason] += 1
        attempt = self.attempts[reason]
        if attempt > self.cfg.retries:
            raise Halt(f"{self.state}: {reason}; batas retry tercapai.")
        self.log(f"[WARN] {self.state}: {reason}; retry {attempt}/{self.cfg.retries}.")

    def _dx(self, degrees: float) -> int:
        # Without calibration the dry-run reports one virtual unit per degree.
        delta = degrees * (self.cfg.dx_per_degree or 1)
        return round(delta) or (1 if delta > 0 else -1)

    @staticmethod
    def _near_wall(radar: Radar | None) -> bool:
        return bool(radar and -1 <= radar.x <= 1.5 and abs(radar.y) <= 1.5)

    @staticmethod
    def _smelt_at_target(radar: Radar | None) -> bool:
        return bool(
            radar
            and radar.y <= SMELT_MAX_Y
            and dist((radar.x, radar.y), SMELT_TARGET) <= SMELT_RADIUS
        )

    def _near_smelter_zone(self, radar: Radar | None) -> bool:
        return self.past_corner or self._near_wall(radar)

    def _smelt(self, obs: Observation) -> Action:
        if self.guided and self.cfg.stop_on_prompt and not obs.prompt_smelt:
            if not (
                self.cfg.allow_alt_probe
                and self._near_wall(obs.radar)
                and self.state in ("WALK_TO_SMELTER", "NUDGE_SMELT")
            ):
                raise Halt("Prompt ALT peleburan tidak terlihat.")
        self._enter("START_SMELTING")
        return Action(alt=True, alt_hold_sec=self.cfg.alt_hold_sec)

    def _empty(self) -> None:
        if not self.empty_confirmed:
            self.log(
                "[WARN] Anda tidak membawa batu. Hentikan ALT; hasil peleburan belum terkonfirmasi."
            )
        self.empty_confirmed = True
        self.carrying = False

    def _probe(self, obs: Observation) -> Action:
        if obs.no_rock:
            self._empty()
        if not self.empty_confirmed and (
            obs.rock or obs.red_fraction >= ZONE_RESIDUAL_RED
        ):
            if self.state == "WAIT_SMELTING":
                self._retry("Batu masih ada atau gerakan tidak terdeteksi")
            return self._smelt(obs)
        self.start_probe = self.state == "CHECK_INITIAL_ROCK" or self.empty_confirmed
        self.probe_dx = 0
        return self._camera_step(obs, 1)

    def _camera_step(self, obs: Observation, attempt: int) -> Action:
        self._enter("VERIFY_UNSTUCK")
        self.probe_attempt = attempt
        self.scene = obs.scene
        self.probe_heading = obs.radar.heading if obs.radar else None
        dx = self._dx(min(8, self.cfg.turn_step_deg)) * (1 if attempt == 1 else -1)
        self.probe_dx += dx
        self.log(f"[INFO] Uji kamera {attempt}: dx={dx} heading={self.probe_heading}")
        return Action(dx=dx)

    def _verify(self, obs: Observation, elapsed: float) -> Action:
        if obs.no_rock:
            self._empty()
        if elapsed < 0.5:
            return Action()
        diff = movement(self.scene, obs.scene)
        change = None
        if obs.radar and self.probe_heading is not None:
            change = (obs.radar.heading - self.probe_heading + 180) % 360 - 180
        # A passing player can change both scene patches while the camera is frozen.
        if change is not None:
            stuck = abs(change) < min(2, self.cfg.turn_step_deg / 2)
        else:
            stuck = diff < self.cfg.movement_threshold
        still_carrying = (
            not self.empty_confirmed
            and not self.smelt_busy_wait
            and (obs.rock or obs.red_fraction >= ZONE_RESIDUAL_RED)
        )
        if (
            not still_carrying
            and not self.smelt_busy_wait
            and stuck
            and elapsed < self.cfg.probe_wait_sec
        ):
            return Action()
        self.log(
            f"[INFO] t={self.now:.2f} VERIFY_UNSTUCK diff={diff:.2f} batu={obs.rock} "
            f"uji={self.probe_attempt} tunggu={elapsed:.2f}s delta_heading={round(change, 1) if change is not None else None}"
        )
        if (
            stuck
            and not still_carrying
            and (self.start_probe or self.probe_heading is not None)
        ):
            if self.probe_attempt == 1:
                return self._camera_step(obs, 2)
            raise Halt("Putaran kamera tidak terdeteksi. Periksa fokus dan kalibrasi.")
        if still_carrying or stuck:
            self._retry("Batu masih ada atau gerakan tidak terdeteksi")
            return self._smelt(obs)
        completed = self.carrying
        if completed:
            self.cycles += 1
            self.log(f"[OK] Siklus {self.cycles} selesai.")
        self.carrying = False
        self.empty_confirmed = False
        self._reset_smelt_retry("siklus selesai")
        self.attempts.clear()
        self.remaining_dx = self._dx(self.cfg.mine_turn_deg) - self.probe_dx
        self.probe_dx = 0
        self.guided |= self.probe_heading is not None or obs.radar is not None
        self.lost_at = None
        if completed:
            # Step back from the smelter first so a crowd at the wall does not
            # block the turn and the first leg toward the mine.
            self._enter("BACK_UP_SMELTER")
        else:
            self._enter("TURN_TO_MINE")
        return Action()

    def _start_walk(self, obs: Observation, mine: bool) -> Action:
        self._enter("WALK_TO_MINE" if mine else "WALK_TO_SMELTER")
        self.scene = obs.scene
        self.movement_radar = obs.radar
        self.movement_at = self.now
        self.resume_at = self.now
        self.recover_until = self.now
        self.pitch_adjusted = False
        self.zone_at = None
        self.past_corner = False
        self.midpoint_at = None
        self.arrived_at = None
        self.smelt_progress_at = self.now
        self.smelt_progress_radar = obs.radar
        if not mine:
            self.smelt_busy_wait = False
            self.smelt_alt_at = self.now + self.cfg.smelt_alt_spam_start_delay_sec
            self.smelt_pulse_walk = False
            self.smelt_stop_at = None
        self.guided = self.guided or obs.radar is not None
        return Action(walk=True)

    def _steer(
        self, radar: Radar, desired: float, *, max_dx: int | None = 45
    ) -> int:
        error = (desired - radar.heading + 180) % 360 - 180
        if abs(error) <= 2:
            return 0
        if radar.heading == self.last_heading and self.now - self.last_steer_at < 0.22:
            return 0
        self.last_heading = radar.heading
        self.last_steer_at = self.now
        limit = self.cfg.turn_step_deg
        correction = max(-limit, min(limit, error * self.cfg.steering_gain))
        dx = self._dx(correction)
        if max_dx is not None and abs(dx) > max_dx:
            raw = dx
            dx = max_dx if dx > 0 else -max_dx
            self.log(f"[INFO] {self.state} batasi dx={raw}->{dx} (maks {max_dx}).")
        self.log(
            f"[INFO] {self.state} heading={radar.heading:.1f} tujuan={desired:.1f} error={error:.1f} dx={dx}"
        )
        return dx

    def _follow_route(self, radar: Radar, mine: bool, ground_view: bool) -> Action:
        x, y = radar.x, radar.y
        dy = 0
        if mine:
            # Leave the wall before turning north past the white container.
            self.past_corner |= x <= -2 or y < -2
            desired = -80.0
            if self.past_corner:
                if y < -18.5:
                    raise Halt("Melewati gundukan tanpa prompt tambang.")
                desired = degrees(atan2(-8.9 - x, max(1, y + 16.8)))
                if (
                    ground_view
                    and not self.pitch_adjusted
                    and -13 < y < -2
                    and self.cfg.pitch_dy
                ):
                    dy = self.cfg.pitch_dy
                    self.pitch_adjusted = True
                    self.log(f"[INFO] Kamera mengarah ke tanah; koreksi dy={dy}.")
        else:
            # The beacon is behind the wall's corner. Approach its west side first.
            self.past_corner |= y >= -2.7
            if not self.past_corner:
                desired = 180 - degrees(atan2(-2.9 - x, -2.3 - y))
            elif y >= -0.8:
                # The old fixed heading 90 let the character drift sideways
                # (y > 0.3) past the smelter's interaction point. Home on the
                # calibrated spot instead so the prompt appears in range.
                desired = degrees(
                    atan2(SMELT_TARGET[0] - x, y - SMELT_TARGET[1])
                )
            else:
                desired = 90.0 if y > -1 else 122.0
        return Action(walk=True, dx=self._steer(radar, desired), dy=dy)

    def _turn_to_smelter(self, obs: Observation, elapsed: float) -> Action:
        if elapsed >= self.cfg.turn_timeout_sec:
            self._retry("Beacon belum terpusat")
            self._enter("TURN_TO_SMELTER")
        if self.now < self.beacon_turn_after:
            return Action()
        angle = self.cfg.turn_step_deg
        if obs.beacon is not None:
            error = obs.beacon - 0.5
            if abs(error) <= self.cfg.beacon_tolerance:
                return self._start_walk(obs, False)
            angle = max(-angle, min(angle, error * 70))
        else:
            angle = min(angle, self.cfg.beacon_sweep_step_deg)
        dx = self._dx(angle)
        if abs(dx) > 45:
            raw = dx
            dx = 45 if dx > 0 else -45
            self.log(f"[INFO] TURN_TO_SMELTER batasi dx={raw}->{dx} (maks 45).")
        # Repeating a correction on the same rendered frame just overshoots:
        # wait until the beacon reading itself moves.
        if obs.beacon is not None and obs.beacon == self.beacon_last:
            return Action()
        self.beacon_last = obs.beacon
        self.beacon_turn_after = self.now + self.cfg.beacon_render_pause_sec
        self.log(
            f"[INFO] TURN_TO_SMELTER beacon={obs.beacon} beacon_score={obs.beacon_score:.3f} dx={dx}"
        )
        return Action(dx=dx)

    def _interact(self, obs: Observation, mine: bool) -> Action:
        if not mine:
            if obs.no_rock:
                return self._probe(obs)
            return self._smelt(obs)
        self.chat_before = obs.chat_lines
        self._enter("START_MINING")
        return Action(alt=True)

    def _arrival(
        self, obs: Observation, radar: Radar, mine: bool, expired: bool
    ) -> Action | None:
        if mine:
            near = -18 <= radar.y <= -15.7 and abs(radar.x + 8.9) <= 1.3
            arrived = radar.y <= -16.5
        else:
            near = (
                self._near_wall(radar)
                and self.zone_at is not None
                and self.now - self.zone_at <= 3
            )
            arrived = self._smelt_at_target(radar)
        if self.arrived_at is None:
            if not arrived and not (expired and near):
                return None
            self.arrived_at = self.now
        wait = self.now - self.arrived_at
        facing = mine or -35 <= radar.heading <= 45
        if near and facing and self.cfg.allow_alt_probe and (expired or wait >= 0.75):
            reason = (
                "radar dekat gundukan" if mine else "zona merah dan radar dekat tembok"
            )
            self.log(f"[INFO] {self.state} probe ALT: {reason}; {radar}")
            return self._interact(obs, mine)
        if wait >= 1.6 or expired:
            raise Halt(f"{self.state}: tiba tanpa prompt ALT.")
        # At the wall the text can be off-screen to the left. Release W before
        # turning so the character doesn't run past the interaction point.
        if mine:
            return Action()
        # The route leaves the camera near 90 deg, so aiming straight at -10
        # would demand a ~100 deg flip right before ALT. Approach the facing
        # band in bounded steps instead.
        desired = max(-10.0, min(45.0, radar.heading - 45.0))
        return Action(dx=self._steer(radar, desired, max_dx=45))

    def _smelt_endgame(self, obs: Observation, radar: Radar) -> Action | None:
        """Approach the last spot in short W taps, then ALT while stationary."""
        if radar.y < -0.8:
            return None
        distance = dist((radar.x, radar.y), SMELT_TARGET)
        in_window = (
            SMELT_WINDOW_X[0] <= radar.x <= SMELT_WINDOW_X[1]
            and radar.y <= SMELT_MAX_Y
        )
        at_target = self._smelt_at_target(radar)
        if in_window and obs.prompt_smelt:
            self.smelt_prompt_wait_at = None
            if self.smelt_stop_at is None:
                self.smelt_stop_at = self.now
                self.log(
                    f"[INFO] SMELT_ENDGAME berhenti di radar={radar}; "
                    f"tunggu {SMELT_STOP_SETTLE_SEC:.2f}s sebelum ALT."
                )
                return Action()
            if self.now - self.smelt_stop_at >= SMELT_STOP_SETTLE_SEC:
                if at_target:
                    self.smelt_stop_at = None
                    return self._interact(obs, False)
                self.log(
                    f"[INFO] SMELT_ENDGAME sudah diam tapi di luar target radar={radar}; "
                    "lanjut koreksi posisi."
                )
                self.smelt_stop_at = None
            else:
                return Action()
        else:
            self.smelt_stop_at = None
        if at_target and not obs.prompt_smelt:
            if self.smelt_prompt_wait_at is None:
                self.smelt_prompt_wait_at = self.now
                return Action()
            if self.now - self.smelt_prompt_wait_at < 0.8:
                return Action()
            self.smelt_prompt_wait_at = None
            # At the calibrated target with the prompt unreadable, keep the
            # configured probe/abort behavior instead of tapping forever.
            return self._interact(obs, False)
        else:
            self.smelt_prompt_wait_at = None
        desired = degrees(atan2(SMELT_TARGET[0] - radar.x, radar.y - SMELT_TARGET[1]))
        dx = self._steer(radar, desired)
        if distance > SMELT_TAP_DISTANCE:
            return Action(walk=True, dx=dx)
        return Action(dx=dx, walk_hold_sec=SMELT_TAP_SEC)

    def _walk(self, obs: Observation, elapsed: float, mine: bool) -> Action:
        duration = self.cfg.walk_mine_sec if mine else self.cfg.walk_smelter_sec
        prompt = obs.prompt_mine if mine else obs.prompt_smelt
        radar = obs.radar
        if self.cfg.stop_on_prompt and prompt and (
            mine or not self.guided or radar is None
        ):
            return self._interact(obs, mine)
        if not mine and (obs.smelter or obs.smelt_busy):
            if obs.smelt_busy:
                self.smelt_busy_wait = True
                self.log("[INFO] Toast 'Peleburan masih berjalan.' terdeteksi.")
            self.hidden_since = None
            self.log(f"[INFO] WALK_TO_SMELTER panel aktif; {self._panel_scores(obs)}; lepas W dan hentikan ALT.")
            self._enter("WAIT_SMELTING")
            return Action()
        if (
            not mine
            and not self.empty_confirmed
            and obs.red_fraction >= ZONE_ENTRY_RED
        ):
            if self.zone_at is None:
                self.log(
                    f"[INFO] Masuk zona merah={obs.red_fraction:.3f} radar={obs.radar} "
                    f"siklus={self.cycles} carrying={self.carrying}"
                )
            if self.zone_at is None or (self.guided and self.cfg.stop_on_prompt):
                self.zone_at = self.now
        leg = elapsed
        expired = elapsed >= min(duration, self.cfg.max_walk_sec)
        if self.guided and self.cfg.stop_on_prompt and obs.radar:
            radar = obs.radar
            if not mine:
                if (
                    self.smelt_progress_radar is None
                    or dist(
                        (self.smelt_progress_radar.x, self.smelt_progress_radar.y),
                        (radar.x, radar.y),
                    )
                    >= 0.45
                ):
                    self.smelt_progress_radar = radar
                    self.smelt_progress_at = self.now
                endgame = self._smelt_endgame(obs, radar)
                if endgame is not None:
                    return endgame
                arrival = self._arrival(obs, radar, False, False)
                if arrival is not None:
                    return arrival
                stuck_for = self.now - self.smelt_progress_at
                if stuck_for >= self.cfg.max_walk_sec:
                    raise Halt(
                        f"{self.state}: batas jalan aman {self.cfg.max_walk_sec:.2f}s; "
                        f"radar macet {stuck_for:.2f}s di {radar}."
                    )
                return self._smelt_walk_action(obs)
            else:
                progress = -radar.y
                # Allow a short delay near the next waypoint or after clearing the
                # crowded exit, without resetting the route deadline.
                if (
                    self.midpoint_at is None
                    and progress >= 8.5
                    and elapsed < duration + 1.5
                ):
                    self.midpoint_at = self.now
                    self.log(f"[INFO] {self.state} titik tengah setelah {elapsed:.2f}s.")
                if self.midpoint_at is not None:
                    leg = self.now - self.midpoint_at
                    progress -= 8.5
                cleared_exit = (
                    self.midpoint_at is None
                    and self.past_corner
                    and self.recover_until > self.entered
                )
                grace = 1.5 if progress >= 5.5 or cleared_exit else 0
                expired = elapsed >= self.cfg.max_walk_sec or leg >= duration + grace
                arrival = self._arrival(obs, radar, mine, expired)
                if arrival is not None:
                    return arrival
        elif self.zone_at is not None:
            expired |= self.now - self.zone_at >= self.cfg.zone_extra_sec
        if expired:
            if self.cfg.stop_on_prompt and (
                mine
                or self.zone_at is None
                or self.guided
                or not self.cfg.allow_alt_probe
            ):
                raise Halt(
                    f"{self.state}: batas jalan tercapai tanpa prompt ALT. total={elapsed:.2f}s bagian={leg:.2f}s radar={obs.radar}"
                )
            return self._interact(obs, mine)
        if not mine:
            return self._smelt_walk_action(obs)
        return self._continue_walk(obs, mine)

    def _smelt_walk_action(self, obs: Observation) -> Action:
        action = self._continue_walk(obs, False)
        near_smelt = obs.radar is not None and obs.radar.y >= -2.7
        if self.now >= self.smelt_alt_at and not near_smelt:
            self.smelt_alt_at = self.now + self.cfg.smelt_alt_spam_interval_sec
            self.log(
                f"[INFO] WALK_TO_SMELTER tap ALT hold={self.cfg.alt_hold_sec:.2f}s beacon={obs.beacon} merah={obs.red_fraction:.3f}"
            )
            return Action(
                walk=action.walk,
                dx=action.dx,
                dy=action.dy,
                alt=True,
                alt_hold_sec=self.cfg.alt_hold_sec,
            )
        return action

    def _continue_walk(self, obs: Observation, mine: bool) -> Action:
        if mine and self.now < self.resume_at:
            return Action()
        if mine and self.now < self.recover_until:
            return Action(back=True, left=True)
        if self.now < self.resume_at:
            return Action()
        if self.now < self.recover_until:
            return Action(walk=True)
        if self.now - self.movement_at >= self.cfg.stall_sec:
            diff = movement(self.scene, obs.scene)
            prev, radar = self.movement_radar, obs.radar
            travel = (
                dist((prev.x, prev.y), (radar.x, radar.y)) if prev and radar else None
            )
            self.scene = obs.scene
            self.movement_radar = radar
            self.movement_at = self.now
            stalled = (
                travel < 0.45
                if travel is not None
                else diff < self.cfg.movement_threshold
            )
            if stalled:
                if mine:
                    attempts = self.attempts["Jalan tertahan"] + 1
                    self.attempts["Jalan tertahan"] = attempts
                    self.failures += 1
                    limit = self.cfg.mine_stall_max_retries
                    if attempts > limit:
                        raise Halt(
                            f"{self.state}: Jalan tertahan; batas pemulihan macet tercapai."
                        )
                    self.log(
                        f"[WARN] {self.state}: Jalan tertahan; pemulihan macet {attempts}/{limit}."
                    )
                    self.resume_at = self.now + 0.12
                    self.recover_until = (
                        self.resume_at + self.cfg.mine_stall_recovery_sec
                    )
                else:
                    self._retry("Jalan tertahan")
                    self.resume_at = self.now + 0.2
                dx = 0
                self.log(
                    f"[WARN] Lepas W: diff={diff:.2f} jarak_radar={round(travel, 2) if travel is not None else None} dx={dx}"
                )
                return Action(dx=dx)
        if self.guided and obs.radar:
            return self._follow_route(obs.radar, mine, obs.ground_view)
        return Action(walk=True)

    def _retry_smelt(self, obs: Observation) -> Action:
        if obs.smelter:
            self.hidden_since = None
            self._enter("WAIT_SMELTING")
            return Action()
        if obs.no_rock:
            self._empty()
            return self._probe(obs)
        if self.guided and obs.radar is None:
            raise Halt(f"Retry peleburan menunggu radar ({obs.radar_reason}).")
        if not obs.rock and not self.carrying:
            self.log(
                "[INFO] WAIT_SMELTING panel tertutup tanpa bukti batu; uji gerak sebelum retry ALT."
            )
            return self._probe(obs)
        self.smelt_retries += 1
        self.log(
            f"[WARN] START_SMELTING/WAIT_SMELTING retry {self.smelt_retries}/{self.cfg.retries + 1}: "
            f"panel tidak aktif; beacon={obs.beacon} radar={obs.radar} batu={obs.rock} "
            f"{self._panel_scores(obs)} busy={obs.smelt_busy}"
        )
        if (
            self.guided
            and (
                obs.radar is None
                or dist(
                    (obs.radar.x, obs.radar.y),
                    (SMELT_TARGET[0], SMELT_TARGET[1]),
                )
                > 3.5
            )
            and not obs.prompt_smelt
        ):
            self.log(
                "[INFO] Di luar checkpoint; putar mencari beacon lalu ulangi WALK_TO_SMELTER."
            )
            self._enter("TURN_TO_SMELTER")
            return Action(dx=self._dx(self.cfg.turn_step_deg))
        self._retry("Panel peleburan belum muncul")
        if (
            self.guided
            and obs.radar
            and not self._smelt_at_target(obs.radar)
            and not (obs.smelt_x is None and obs.red_fraction > 0.65)
        ):
            self.log(
                f"[INFO] {self.state} di luar titik peleburan radar={obs.radar}; "
                "jalan ulang ke target sebelum ALT."
            )
            self.arrived_at = None
            self.smelt_progress_at = self.now
            self.smelt_progress_radar = obs.radar
            self.smelt_pulse_walk = False
            self.smelt_stop_at = None
            self.smelt_prompt_wait_at = None
            self.hidden_since = None
            self._enter("WALK_TO_SMELTER")
            return Action()
        self._enter("NUDGE_SMELT")
        dx = 0
        if (
            obs.smelt_x is not None
            and abs(obs.smelt_x - 0.5) > self.cfg.beacon_tolerance
        ):
            limit = min(8, self.cfg.turn_step_deg)
            dx = self._dx(max(-limit, min(limit, (obs.smelt_x - 0.5) * 50)))
        self.nudge_radar = obs.radar
        # With the prompt unreadable inside the red zone, pushing W slides past
        # the wall (radar x 0.92 -> 1.51); back off and look for the prompt again.
        self.nudge_back = obs.smelt_x is None and obs.red_fraction > 0.65
        self.nudge_settle = False
        push = not self.nudge_back and not self._near_smelter_zone(obs.radar)
        self.log(
            f"[INFO] NUDGE dorong_W={push} ({self.cfg.smelt_nudge_sec:.2f}s); "
            f"prompt_x={obs.smelt_x} dx={dx} baseline_radar={obs.radar} "
            f"merah={obs.red_fraction:.3f} back={self.nudge_back}"
        )
        if self.nudge_back:
            return Action(back=True)
        return Action(walk=push, dx=dx)

    def _begin_scan(self, obs: Observation) -> Action:
        self._enter("MINIGAME_LOOP")
        self.chat_before = max(self.chat_before, obs.chat_lines)
        self.clicks = 0
        self.last_click = None
        self.no_progress_at = self.now
        self.reclick_count = 0
        self.scan_target = None
        self.last_click_at = -float("inf")
        self.density_fill_px = obs.density_fill_px
        self.scanner_closed_at = None
        self.rock_seen = False
        return self._scan(obs)

    def _scan_progress(self, obs: Observation) -> bool:
        moved = obs.target is not None and (
            self.scan_target is None or dist(self.scan_target, obs.target) > 12
        )
        fill = obs.density_fill_px
        changed = fill is not None and (
            self.density_fill_px is None or abs(fill - self.density_fill_px) > 3
        )
        if moved:
            self.scan_target = obs.target
        if changed:
            self.density_fill_px = fill
        if moved or changed:
            self.no_progress_at = self.now
        return moved or changed

    def verify_click(self, obs: Observation, now: float) -> bool:
        if self.state not in ("MINIGAME_LOOP", "CLOSE_SCANNER") or obs.smelter:
            return False
        self.now = now
        if not obs.scanner:
            self._scan(obs)
            return False
        # A server update can arrive while the cursor is hovering over X.
        if self._scan_progress(obs):
            if self.state == "CLOSE_SCANNER":
                self._enter("MINIGAME_LOOP")
            return False
        if self.state == "CLOSE_SCANNER":
            return True
        # Hover can turn the selected red disk green or obscure its centre.
        return self.last_click is not None and (
            obs.target is None or dist(self.last_click, obs.target) <= 12
        )

    def _close_stuck_scanner(self, obs: Observation, age: float) -> Action:
        if obs.close is None:
            raise Halt("Target timeout; tombol X tidak terverifikasi.")
        self.scanner_closed_at = None
        self.log(
            f"[INFO] MINIGAME_LOOP fallback X green_target={obs.green_target} "
            f"dist_to_last_click={dist(self.last_click, obs.target) if self.last_click and obs.target else None} "
            f"reclick_count={self.reclick_count} no_progress_age={age:.2f}s"
        )
        self._enter("CLOSE_SCANNER")
        return Action(click=obs.close)

    def _scan(self, obs: Observation) -> Action:
        if not obs.scanner:
            self.scanner_closed_at = self.now
            self._enter("CONFIRM_ROCK")
            self.rock_seen = obs.rock or obs.chat_lines > self.chat_before
            return Action()
        self._scan_progress(obs)
        age = self.now - self.no_progress_at
        if age >= max(7.0, self.cfg.target_timeout_sec):
            return self._close_stuck_scanner(obs, age)
        point = obs.target
        if point is None:
            # The cursor left on the last click keeps that disk green, so the
            # red detector sees nothing until the pointer moves off it.
            if (
                obs.green_target is not None
                and not self.cfg.park_cursor
                and self.now - self.hover_park_at >= 0.9
            ):
                self.hover_park_at = self.now
                self.log(
                    f"[INFO] MINIGAME_LOOP lepas hover green_target={obs.green_target} "
                    f"no_progress_age={age:.2f}s"
                )
                return Action(park=True)
            return Action()
        distance = dist(self.last_click, point) if self.last_click else None
        same = distance is not None and distance <= 12
        cooldown = self.cfg.click_cooldown_sec
        if same:
            cooldown = max(1.0, cooldown)
        if self.now - self.last_click_at < cooldown:
            return Action()
        if same:
            self.reclick_count += 1
        else:
            self.reclick_count = 0
            self.clicks += 1
        self.last_click = point
        self.last_click_at = self.now
        self.log(
            f"[ACTION] Target {self.clicks} di {point}; dist_to_last_click={distance} "
            f"reclick_count={self.reclick_count} no_progress_age={age:.2f}s"
        )
        return Action(click=point, park_cursor=self.cfg.park_cursor)

    def _reopen_scanner(self, obs: Observation) -> Action:
        limit = self.cfg.scanner_reopen_max_retries
        if self.scanner_reopens >= limit:
            raise Halt(f"Batas {limit} percobaan buka ulang pemindai tercapai.")
        self.scanner_reopens += 1
        self.chat_before = obs.chat_lines
        self._enter("START_MINING")
        self.log(f"[INFO] Buka ulang pemindai {self.scanner_reopens}/{limit}.")
        return Action(alt=True)

    def _wait_for_close(self, obs: Observation, elapsed: float) -> Action:
        if obs.scanner:
            if (
                self.scanner_closed_at is not None
                or elapsed >= self.cfg.panel_timeout_sec
            ):
                return self._begin_scan(obs)
            return Action()
        if self.scanner_closed_at is None:
            self.scanner_closed_at = self.now
        if self.now - self.scanner_closed_at >= self.cfg.scanner_reopen_delay_sec:
            return self._reopen_scanner(obs)
        return Action()

    def _confirm(self, obs: Observation, elapsed: float) -> Action:
        if obs.scanner:
            return self._begin_scan(obs)
        self.rock_seen |= obs.rock or obs.chat_lines > self.chat_before
        if elapsed >= 0.25 and self.rock_seen:
            self.scanner_reopens = 0
            self.scanner_closed_at = None
            self.carrying = True
            self._enter("TURN_TO_SMELTER")
        elif elapsed >= max(
            self.cfg.panel_timeout_sec, self.cfg.scanner_reopen_delay_sec
        ):
            return self._reopen_scanner(obs)
        return Action()

    def step(self, now: float, obs: Observation) -> Action:
        self.now = now
        if self.entered is None:
            self._enter(self.state)
        elapsed = now - self.entered
        if obs.smelt_busy:
            if self.state in ("WALK_TO_SMELTER", "START_SMELTING", "NUDGE_SMELT"):
                self.log(
                    f"[INFO] Toast 'Peleburan masih berjalan.' terdeteksi di {self.state}; "
                    "lepas input dan masuk WAIT_SMELTING."
                )
                self.hidden_since = None
                self.smelt_busy_wait = True
                self._enter("WAIT_SMELTING")
                return Action()
            if self.state == "WAIT_SMELTING":
                self.smelt_busy_wait = True
        if obs.smelter and self.state != "WAIT_SMELTING":
            if self.state == "VERIFY_UNSTUCK":
                self._retry("Panel peleburan kembali saat uji gerak")
            elif self.state not in (
                "START_SMELTING",
                "NUDGE_SMELT",
                "CHECK_INITIAL_ROCK",
                "WALK_TO_SMELTER",
            ):
                raise Halt("Panel peleburan muncul di luar langkah peleburan.")
            if obs.smelt_busy:
                self.log("[INFO] Toast 'Peleburan masih berjalan.' terdeteksi.")
            self.log(f"[INFO] {self.state}->WAIT_SMELTING {self._panel_scores(obs)}")
            self.hidden_since = None
            self._enter("WAIT_SMELTING")
            return Action()
        if obs.scanner and self.state not in (
            "START_MINING",
            "NUDGE",
            "MINIGAME_LOOP",
            "CONFIRM_ROCK",
            "CLOSE_SCANNER",
        ):
            raise Halt("Pemindai aktif di luar langkah penambangan.")
        if self.state in ("START_SMELTING", "NUDGE_SMELT") and obs.no_rock:
            return self._probe(obs)
        if self.state in (
            "BACK_UP_SMELTER",
            "TURN_TO_MINE",
            "WALK_TO_MINE",
            "WALK_TO_SMELTER",
            "NUDGE_SMELT",
        ):
            if not self.guided and obs.radar:
                self.guided = True
                self.log(f"[INFO] {self.state} radar terkunci: {obs.radar}")
            if self.guided and obs.radar is None:
                if self.lost_at is None:
                    self.lost_at = now
                    self.log(f"[WARN] Lepas W: radar=None ({obs.radar_reason})")
                if now - self.lost_at >= 0.5:
                    raise Halt("Posisi radar tidak terbaca.")
                return Action()
            self.lost_at = None
        match self.state:
            case "CHECK_INITIAL_ROCK":
                if obs.prompt_smelt:
                    self.guided = obs.radar is not None
                    return self._probe(obs)
                if elapsed >= 2:
                    raise Halt("Hadapkan kamera ke prompt ALT peleburan sebelum mulai.")
            case "VERIFY_UNSTUCK":
                return self._verify(obs, elapsed)
            case "BACK_UP_SMELTER":
                if elapsed >= self.cfg.smelt_back_sec:
                    self._enter("TURN_TO_MINE")
                    return Action()
                return Action(back=True)
            case "TURN_TO_MINE":
                if elapsed >= self.cfg.turn_timeout_sec:
                    raise Halt("Putaran menuju tambang melewati batas waktu.")
                if self.guided and obs.radar:
                    if -92 <= obs.radar.heading <= -62:
                        return self._start_walk(obs, True)
                    return Action(dx=self._steer(obs.radar, -80))
                if not self.remaining_dx:
                    return self._start_walk(obs, True)
                limit = abs(self._dx(self.cfg.turn_step_deg))
                dx = max(-limit, min(limit, self.remaining_dx))
                self.remaining_dx -= dx
                return Action(dx=dx)
            case "WALK_TO_MINE" | "WALK_TO_SMELTER":
                return self._walk(obs, elapsed, self.state == "WALK_TO_MINE")
            case "START_MINING" | "NUDGE":
                if obs.scanner:
                    return self._begin_scan(obs)
                # Only a previously observed panel permits in-place ALT without a prompt.
                if self.scanner_closed_at is not None:
                    if elapsed >= self.cfg.scanner_reopen_delay_sec:
                        return self._reopen_scanner(obs)
                    return Action()
                if self.state == "NUDGE":
                    if elapsed < 0.18:
                        return Action(walk=True)
                    self._enter("START_MINING")
                    return Action(alt=True)
                if elapsed >= self.cfg.panel_timeout_sec:
                    if self.guided and self.cfg.stop_on_prompt and not obs.prompt_mine:
                        raise Halt("Prompt tambang hilang sebelum pemindai muncul.")
                    if obs.prompt_mine:
                        return self._reopen_scanner(obs)
                    self._retry("Pemindai belum muncul")
                    self._enter("NUDGE")
                    return Action(walk=True)
            case "MINIGAME_LOOP":
                return self._scan(obs)
            case "CLOSE_SCANNER":
                return self._wait_for_close(obs, elapsed)
            case "CONFIRM_ROCK":
                return self._confirm(obs, elapsed)
            case "TURN_TO_SMELTER":
                return self._turn_to_smelter(obs, elapsed)
            case "START_SMELTING":
                if elapsed >= self.cfg.panel_timeout_sec:
                    return self._retry_smelt(obs)
            case "NUDGE_SMELT":
                if elapsed < self.cfg.smelt_nudge_sec:
                    push = not self.nudge_back and not self._near_smelter_zone(
                        obs.radar
                    )
                    return Action(walk=push, back=self.nudge_back)
                if self.nudge_back and not self.nudge_settle:
                    # Release the key and let the next frame settle before the
                    # radar delta and the ALT decision are trusted.
                    self.nudge_settle = True
                    self.log(
                        "[INFO] NUDGE_SMELT mundur karena prompt tak terbaca di zona merah; "
                        "tunggu frame segar lalu cari prompt lagi."
                    )
                    return Action()
                delta = self._radar_delta(self.nudge_radar, obs.radar)
                self.log(
                    f"[INFO] NUDGE_SMELT delta_posisi="
                    f"{f'{delta:.2f}' if delta is not None else None} "
                    f"{self._panel_scores(obs)} busy={obs.smelt_busy} "
                    f"no_rock={obs.no_rock} prompt={obs.prompt_smelt}"
                )
                if obs.smelt_busy:
                    self.log(
                        f"[INFO] Toast 'Peleburan masih berjalan.' terdeteksi "
                        f"(skor={obs.scores.get('smelt_busy', 0.0):.3f})."
                    )
                if (
                    delta is not None
                    and delta < 0.25
                    and (
                        self._smelter_near(obs)
                        or obs.smelt_busy
                        or obs.no_rock
                    )
                ):
                    self.log(
                        "[INFO] NUDGE_SMELT radar hampir tidak bergerak dan panel aktif; "
                        "masuk WAIT_SMELTING tanpa ALT."
                    )
                    self._enter("WAIT_SMELTING")
                    return Action()
                return self._smelt(obs)
            case "WAIT_SMELTING":
                timeout = self.cfg.smelt_timeout_sec
                if self.smelt_busy_wait:
                    timeout += self.cfg.smelt_timeout_grace_sec
                if elapsed >= timeout:
                    raise Halt("Timeout menunggu peleburan selesai.")
                if self._smelt_panel_active(obs):
                    if obs.smelt_busy:
                        self.smelt_busy_wait = True
                    self.hidden_since = None
                elif self.hidden_since is None:
                    self.hidden_since = now
                elif now - self.hidden_since >= 0.35:
                    if self.smelt_busy_wait:
                        self.log(
                            "[INFO] Selesai menunggu toast peleburan; uji gerak tanpa ALT."
                        )
                        return self._camera_step(obs, 1)
                    return self._probe(obs)
        return Action()
