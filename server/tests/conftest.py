import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import numpy as np
import pytest

SERVER = Path(__file__).resolve().parents[1]


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_up(url):
    for _ in range(150):
        try:
            httpx.get(url, trust_env=False)
            return
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError("server did not start")


class World:
    def __init__(self, tmp):
        self.tmp, self.ai_port, self.port = tmp, port(), port()
        self.ai_url, self.url = f"http://127.0.0.1:{self.ai_port}", f"http://127.0.0.1:{self.port}"
        self.env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()} | {
            "DATA_DIR": str(tmp / "data"), "STT_API_KEY": "k", "LLM_API_KEY": "k", "EMBED_MODEL": "fake",
            "STT_BASE_URL": self.ai_url, "LLM_BASE_URL": self.ai_url, "ALLOW_PRIVATE_URLS": "true",
            "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", "")}
        self.ai = subprocess.Popen([sys.executable, "-m", "uvicorn", "fake_ai:app", "--port", str(self.ai_port),
                                    "--log-level", "warning"], cwd=SERVER / "tests", env=self.env)
        wait_up(self.ai_url + "/_state")
        self.app = None

    def start(self, **env):
        self.app = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(self.port),
                                     "--log-level", "warning"], cwd=SERVER, env=self.env | env)
        wait_up(self.url + "/api/health")

    def kill(self):
        if self.app:
            self.app.send_signal(signal.SIGKILL)
            self.app.wait()

    def control(self, **kw):
        httpx.post(self.ai_url + "/_control", json=kw, trust_env=False)

    def state(self):
        return httpx.get(self.ai_url + "/_state", trust_env=False).json()

    def client(self, email=None):
        c = httpx.Client(base_url=self.url, timeout=120, trust_env=False)
        if email:
            r = c.post("/api/signup", json={"email": email, "password": "long enough", "name": "Test"})
            assert r.status_code == 200, r.text
        return c


def wait_for(c, item, states=("ready", "failed", "needs_file"), timeout=240):
    end = time.time() + timeout
    while time.time() < end:
        s = c.get(f"/api/items/{item}/status").json()
        if s["status"] in states:
            return s
        time.sleep(0.2)
    raise AssertionError(f"timed out: {s}")


def tones(path: Path, minutes: float, first=0):
    """One second of tone at each whole minute (offset 5 s), silence between."""
    p = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", "16000", "-ac", "1", "-i", "-",
                          "-b:a", "32k", str(path)], stdin=subprocess.PIPE)
    t = np.arange(16000) / 16000
    for m in range(int(minutes)):
        block = np.zeros(16000 * 60, "int16")
        block[5 * 16000:6 * 16000] = (9000 * np.sin(2 * np.pi * (300 + 10 * (m + first)) * t)).astype("int16")
        p.stdin.write(block.tobytes())
    p.stdin.close()
    assert p.wait() == 0
    return path


@pytest.fixture(scope="session")
def world(tmp_path_factory):
    w = World(tmp_path_factory.mktemp("mv"))
    w.start()
    yield w
    w.kill()
    w.ai.kill()


@pytest.fixture(autouse=True)
def calm(world):
    world.control(fail=[], seen_lines=[], stt=0, chat=0, stt_log=[])
