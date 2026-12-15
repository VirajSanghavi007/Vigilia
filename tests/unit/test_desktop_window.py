from __future__ import annotations

import sys

import pytest

from vigilia.desktop import window as win
from vigilia.desktop.config import LaunchConfig
from vigilia.desktop.stack import Cancelled, StackError


class Event:
    def __init__(self) -> None:
        self.handlers = []
        self.waited = None

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def wait(self, timeout):
        self.waited = timeout
        return True


class Events:
    def __init__(self) -> None:
        self.loaded = Event()
        self.closing = Event()


class Window:
    def __init__(self, fail_js=False) -> None:
        self.events = Events()
        self.js = []
        self.url = None
        self.html = None
        self.fail_js = fail_js

    def evaluate_js(self, code):
        if self.fail_js:
            raise RuntimeError("window gone")
        self.js.append(code)

    def load_url(self, url):
        self.url = url

    def load_html(self, html):
        self.html = html


class FakeStack:
    def __init__(self, config, outcome=None) -> None:
        self.config = config
        self.outcome = outcome
        self.stops = 0

    def start(self, progress):
        progress(1, 2, "Checking Docker")
        progress(2, 2, 'quote " test')
        if self.outcome:
            raise self.outcome
        return "http://localhost:5173"

    def stop(self):
        self.stops += 1
        return ["API"] if self.stops == 1 else []


@pytest.fixture
def cfg(tmp_path):
    return LaunchConfig(repo_root=tmp_path)


def test_loading_page_has_the_progress_hook():
    page = win.loading_html()
    assert page.startswith("<!DOCTYPE html>")
    assert "function setProgress(i, n, text)" in page
    assert "id='status'" in page and "id='steps'" in page and "<h1>Vigilia</h1>" in page


def test_error_page_escapes_the_message():
    page = win.error_html("<b>bad</b> & worse", r"C:\logs")
    assert "&lt;b&gt;bad&lt;/b&gt; &amp; worse" in page
    assert "<b>bad</b>" not in page
    assert r"C:\logs" in page and "could not start" in page


def test_progress_js_quotes_text():
    code = win.progress_js(3, 10, 'say "hi"\n')
    assert code == 'setProgress(3, 10, "say \\"hi\\"\\n")'


def test_boot_success_loads_the_dashboard(cfg):
    w = Window()
    win.boot(w, FakeStack(cfg))
    assert w.events.loaded.waited == 15
    assert w.js == [win.progress_js(1, 2, "Checking Docker"), win.progress_js(2, 2, 'quote " test')]
    assert w.url == "http://localhost:5173" and w.html is None


def test_boot_shows_stack_errors(cfg):
    w = Window()
    win.boot(w, FakeStack(cfg, StackError("Docker Desktop is not running")))
    assert w.url is None
    assert "Docker Desktop is not running" in w.html and str(cfg.logs_dir) in w.html


def test_boot_shows_unexpected_errors(cfg):
    w = Window()
    win.boot(w, FakeStack(cfg, ValueError("boom")))
    assert "Unexpected error: boom" in w.html and w.url is None


def test_boot_after_close_does_nothing(cfg):
    w = Window()
    win.boot(w, FakeStack(cfg, Cancelled("closed")))
    assert w.url is None and w.html is None


def test_boot_survives_a_closed_window(cfg):
    w = Window(fail_js=True)
    win.boot(w, FakeStack(cfg))
    assert w.url == "http://localhost:5173"


def test_run_wires_close_to_stop(cfg, monkeypatch, caplog):
    caplog.set_level("INFO", logger="vigilia.desktop")
    stacks = []

    def make_stack(config):
        stacks.append(FakeStack(config))
        return stacks[-1]

    monkeypatch.setattr(win, "Stack", make_stack)
    created = {}

    class Webview:
        @staticmethod
        def create_window(title, **kw):
            created.update(kw, title=title)
            created["window"] = Window()
            return created["window"]

        @staticmethod
        def start(func, args):
            created["func"] = func
            created["args"] = args
            assert created["window"].events.closing.handlers[0]() is None

    assert win.run(cfg, Webview) == 0
    stack = stacks[0]
    assert stack.config is cfg
    assert created["title"] == "Vigilia"
    assert created["html"] == win.loading_html()
    assert (created["width"], created["height"]) == (1440, 900)
    assert created["func"] is win.boot
    assert created["args"] == (created["window"], stack)
    assert stack.stops == 2
    assert "window closing; stopped API" in caplog.text
    assert "window closed" in caplog.text


def test_run_stops_even_if_the_gui_crashes(cfg, monkeypatch):
    stacks = []
    monkeypatch.setattr(win, "Stack", lambda c: stacks.append(FakeStack(c)) or stacks[-1])

    class Webview:
        @staticmethod
        def create_window(title, **kw):
            return Window()

        @staticmethod
        def start(func, args):
            raise RuntimeError("no webview2")

    with pytest.raises(RuntimeError):
        win.run(cfg, Webview)
    assert stacks[0].stops == 1


def test_main_check_prints_and_skips_the_gui(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "webview", None)
    assert win.main(["--check", "--web-port", "15173"]) == 0
    assert "dashboard  http://localhost:15173" in capsys.readouterr().out


def test_main_logs_and_runs(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(win, "run", lambda config, webview: seen.update(config=config, webview=webview) or 0)
    monkeypatch.setattr(win, "configure_logging", lambda config: seen.update(logged=config))
    fake_webview = object()
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    assert win.main(["--repo-root", str(tmp_path)]) == 0
    assert seen["webview"] is fake_webview
    assert seen["logged"] is seen["config"] and seen["config"].repo_root == tmp_path.resolve()


def test_configure_logging_writes_to_the_logs_dir(cfg, monkeypatch):
    calls = {}
    monkeypatch.setattr(win.logging, "basicConfig", lambda **kw: calls.update(kw))
    win.configure_logging(cfg)
    assert cfg.logs_dir.is_dir()
    assert calls["filename"] == cfg.logs_dir / "desktop.log"
    assert calls["level"] == win.logging.INFO
