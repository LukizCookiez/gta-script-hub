import pytest


def test_persistent_capture_failure_escapes_to_worker(monkeypatch):
    from autofish import engine
    from autofish.config import DEFAULT_CONFIG

    class Capture:
        def grab_frame(self, rect):
            raise RuntimeError("capture is broken")

        def close(self):
            pass

    monkeypatch.setattr(engine, "ScreenSource", Capture)
    monkeypatch.setattr(engine.winput, "key_down", lambda key: False)
    monkeypatch.setattr(
        engine.winput, "foreground_game_rect", lambda targets: (0, 0, 1918, 1078)
    )

    async def no_wait(seconds):
        pass

    monkeypatch.setattr(engine.asyncio, "sleep", no_wait)
    # Fail fast in the unadapted engine as well, rather than hang on its infinite retry.
    calls = []

    def log(message):
        if "error tick" in message:
            calls.append(message)
            if len(calls) > 5:
                raise AssertionError("Persistent errors are swallowed indefinitely")

    with pytest.raises(RuntimeError, match="capture"):
        engine.run_fishing(DEFAULT_CONFIG, log=log)
    assert len(calls) == 4


def test_editable_assets_are_seeded_without_overwrite(tmp_path):
    from autofish.resources import prepare_assets

    target = prepare_assets(tmp_path)
    assert len(list(target.glob("*.png"))) == 8
    changed = target / "key_n.png"
    changed.write_bytes(b"user calibration")
    prepare_assets(tmp_path)
    assert changed.read_bytes() == b"user calibration"
