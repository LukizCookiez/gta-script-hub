from collections import namedtuple


def test_cpu_sampling_survives_different_bridge_threads(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import app

    Times = namedtuple("Times", "user system idle")
    samples = iter([Times(10, 20, 70), Times(20, 40, 140), Times(40, 60, 200)])
    monkeypatch.setattr(app.psutil, "cpu_times", lambda: next(samples))
    monkeypatch.setattr(app.psutil, "cpu_percent", lambda: 0.0)
    controller = app.AppController(tmp_path)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            first = executor.submit(controller._read_metrics).result()
        assert first["cpu"] == 30.0
        controller._metrics_at = 0
        with ThreadPoolExecutor(max_workers=1) as executor:
            second = executor.submit(controller._read_metrics).result()
        assert second["cpu"] == 40.0
    finally:
        controller.manager.shutdown()
        for handler in controller.logger.handlers[:]:
            handler.close()
            controller.logger.removeHandler(handler)
