from __future__ import annotations

import http.client
import json
import os
import secrets
import socket
import subprocess
import sys
import textwrap
import time
import uuid
from pathlib import Path

import pytest

from vigilia.desktop.config import LaunchConfig, console_python
from vigilia.desktop.stack import Stack, StackError

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the desktop launcher is Windows-only")


def free_ports(n: int) -> list[int]:
    socks = [socket.socket() for _ in range(n)]
    try:
        for s in socks:
            s.bind(("127.0.0.1", 0))
        return [s.getsockname()[1] for s in socks]
    finally:
        for s in socks:
            s.close()


@pytest.fixture(scope="module")
def docker_available() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@pytest.fixture
def stack(docker_available):
    if not docker_available:
        pytest.fail("Docker is not reachable. Start Docker Desktop before running the desktop integration test.")
    if not (ROOT / "frontend" / "node_modules").exists():
        pytest.fail("frontend/node_modules is missing. Run `npm --prefix frontend ci` first.")
    api, web, pg, bolt, mglog = free_ports(5)
    cfg = LaunchConfig(
        repo_root=ROOT, python=console_python(sys.executable), compose_project=f"vigilia-desktop-it-{uuid.uuid4().hex[:8]}",
        api_port=api, web_port=web, pg_port=pg, bolt_port=bolt, mg_log_port=mglog, skip_load=True,
        skip_detector=True, timeout=180,
    )
    s = Stack(cfg)
    yield s
    s.stop()
    subprocess.run(
        ["docker", "compose", "-p", cfg.compose_project, "down", "-v"], cwd=ROOT, env=cfg.child_env(os.environ),
        capture_output=True, timeout=180,
    )


def create_user(cfg: LaunchConfig, tmp_path: Path, username: str, password: str) -> None:
    script = tmp_path / "make_user.py"
    script.write_text(textwrap.dedent("""
        import os, sys
        from vigilia.infra.db.users import main
        sys.exit(main(sys.argv[1:], prompt=lambda _: os.environ["IT_PASSWORD"]))
    """))
    env = cfg.child_env(os.environ)
    env["IT_PASSWORD"] = password
    out = subprocess.run(
        [cfg.python, str(script), username, "--display-name", "Desktop IT", "--role", "analyst", "--role", "auditor"],
        env=env, capture_output=True, text=True, timeout=120,
    )
    assert out.returncode == 0, out.stderr


def request(port: int, method: str, path: str, body: dict | None = None, cookie: str | None = None):
    conn = http.client.HTTPConnection("localhost", port, timeout=30)
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers["Cookie"] = cookie
    conn.request(method, path, body=json.dumps(body) if body else None, headers=headers)
    resp = conn.getresponse()
    data = resp.read().decode()
    conn.close()
    return resp, data


def port_closed(port: int, wait: float = 20) -> bool:
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("localhost", port), timeout=0.5):
                pass
        except OSError:
            return True
        time.sleep(0.5)
    return False


def test_launcher_brings_up_a_fresh_stack_signs_in_and_shuts_down(stack, tmp_path):
    cfg = stack.config
    steps: list[str] = []
    with pytest.raises(StackError, match="no dashboard users yet"):
        stack.start(lambda i, n, text: steps.append(text))
    assert "Ledger is empty (loading skipped)" in steps
    assert stack.owned == []

    username, password = f"it-{uuid.uuid4().hex[:6]}", secrets.token_urlsafe(18)
    create_user(cfg, tmp_path, username, password)

    fresh = Stack(cfg)
    try:
        assert fresh.start(lambda *a: None) == cfg.web_url
        assert [o.name for o in fresh.owned] == ["API", "dashboard"]

        page, html = request(cfg.web_port, "GET", "/")
        assert page.status == 200 and "<div id=\"root\">" in html

        bad, _ = request(cfg.web_port, "POST", "/v1/auth/login", {"username": username, "password": "wrong-password"})
        assert bad.status == 401

        login, _ = request(cfg.web_port, "POST", "/v1/auth/login", {"username": username, "password": password})
        assert login.status == 200
        cookie = login.getheader("Set-Cookie").split(";", 1)[0]
        me, body = request(cfg.web_port, "GET", "/v1/me", cookie=cookie)
        assert me.status == 200 and json.loads(body)["username"] == username

        pids = [o.proc.pid for o in fresh.owned]
    finally:
        stopped = fresh.stop()
    assert stopped == ["dashboard", "API"]
    assert port_closed(cfg.api_port) and port_closed(cfg.web_port)
    for pid in pids:
        gone = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        assert str(pid) not in gone
