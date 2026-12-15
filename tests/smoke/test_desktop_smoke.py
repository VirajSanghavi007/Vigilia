from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def child_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    return env


def test_launcher_script_check_mode():
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "vigilia_desktop.pyw"), "--check", "--web-port", "15999"],
        capture_output=True, text=True, timeout=60, env=child_env(),
    )
    assert out.returncode == 0, out.stderr
    assert "dashboard  http://localhost:15999" in out.stdout
    assert f"repo       {ROOT}" in out.stdout


def test_module_entry_point_check_mode():
    out = subprocess.run(
        [sys.executable, "-m", "vigilia.desktop", "--check"], capture_output=True, text=True, timeout=60,
        env=child_env(), cwd=ROOT,
    )
    assert out.returncode == 0, out.stderr
    assert "api        http://127.0.0.1:8000/health" in out.stdout


def test_icon_is_a_windows_icon():
    data = (ROOT / "src" / "vigilia" / "desktop" / "vigilia.ico").read_bytes()
    assert data[:4] == b"\x00\x00\x01\x00"
    assert int.from_bytes(data[4:6], "little") >= 4


@pytest.mark.skipif(sys.platform != "win32", reason="the desktop window is Windows-only")
def test_real_window_opens_shows_the_loading_page_and_closes(tmp_path):
    pytest.importorskip("webview")
    script = tmp_path / "open_window.py"
    script.write_text(textwrap.dedent("""
        import webview
        from vigilia.desktop.window import loading_html, progress_js

        def drive(window):
            window.events.loaded.wait(30)
            window.evaluate_js(progress_js(1, 2, "smoke step"))
            print("STATUS", window.evaluate_js("document.getElementById('status').textContent"), flush=True)
            window.destroy()

        w = webview.create_window("Vigilia smoke", html=loading_html(), width=400, height=300, hidden=False)
        webview.start(drive, (w,))
        print("CLOSED", flush=True)
    """))
    out = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=120, env=child_env())
    assert out.returncode == 0, out.stderr
    assert "STATUS smoke step" in out.stdout
    assert "CLOSED" in out.stdout
