from __future__ import annotations

import json
import re
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from app import preview_server


def test_preview_requires_host_origin_and_token(controller):
    server = preview_server(controller, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base) as response:
            html = response.read().decode()
        token = re.search(r'name="hub-token" content="([^"]+)"', html)[1]
        body = json.dumps({"operation": "bootstrap"}).encode()
        for headers in (
            {},
            {"Origin": "https://evil.invalid", "X-Hub-Token": token},
            {"Origin": base, "X-Hub-Token": "wrong"},
            {"Origin": base, "X-Hub-Token": token, "Host": "evil.invalid"},
        ):
            with pytest.raises(HTTPError) as error:
                urlopen(Request(base + "/api", body, headers=headers))
            assert error.value.code == 403
        with urlopen(
            Request(base + "/api", body, headers={"Origin": base, "X-Hub-Token": token})
        ) as response:
            assert json.load(response)["ok"]
        for path in ("/app.py", "/../data/profiles.json", "/scripts/auto_fish.py"):
            with pytest.raises(HTTPError) as error:
                urlopen(base + path)
            assert error.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
