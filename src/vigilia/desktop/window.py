from __future__ import annotations

import html
import json
import logging
import sys
from collections.abc import Sequence
from typing import Any

from .config import LaunchConfig, parse_args
from .stack import Cancelled, Stack, StackError

log = logging.getLogger("vigilia.desktop")

PAGE_STYLE = """
body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
background:#0f172a;color:#e2e8f0;font:15px/1.5 "Segoe UI",system-ui,sans-serif}
main{width:min(560px,90vw)}
h1{font-size:34px;font-weight:600;margin:0 0 4px;letter-spacing:.5px}
p.sub{margin:0 0 28px;color:#94a3b8}
.bar{height:6px;background:#1e293b;border-radius:3px;overflow:hidden}
.bar>div{height:100%;width:0;background:#38bdf8;transition:width .3s}
#status{margin:14px 0 8px;font-weight:500}
ol{margin:0;padding-left:20px;color:#94a3b8;font-size:13px;max-height:220px;overflow:auto}
pre{white-space:pre-wrap;background:#1e293b;padding:14px;border-radius:6px;font-size:13px}
.err h1{color:#f87171}
"""

LOADING_SCRIPT = """
function setProgress(i, n, text) {
  document.querySelector('.bar>div').style.width = Math.round(100 * i / n) + '%';
  document.getElementById('status').textContent = text;
  const li = document.createElement('li');
  li.textContent = text;
  document.getElementById('steps').appendChild(li);
}
"""


def loading_html() -> str:
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Vigilia</title>"
        f"<style>{PAGE_STYLE}</style><script>{LOADING_SCRIPT}</script></head><body><main>"
        "<h1>Vigilia</h1><p class='sub'>AML graph monitoring</p>"
        "<div class='bar'><div></div></div><div id='status'>Starting</div><ol id='steps'></ol>"
        "</main></body></html>"
    )


def error_html(message: str, logs_dir: str) -> str:
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Vigilia</title>"
        f"<style>{PAGE_STYLE}</style></head><body><main class='err'>"
        "<h1>Vigilia could not start</h1>"
        f"<pre>{html.escape(message)}</pre>"
        f"<p class='sub'>Logs: {html.escape(logs_dir)}</p>"
        "<p class='sub'>Close this window, fix the problem and open Vigilia again.</p>"
        "</main></body></html>"
    )


def progress_js(index: int, total: int, text: str) -> str:
    return f"setProgress({index}, {total}, {json.dumps(text)})"


def boot(window: Any, stack: Stack) -> None:
    window.events.loaded.wait(15)

    def progress(index: int, total: int, text: str) -> None:
        log.info("%d/%d %s", index, total, text)
        try:
            window.evaluate_js(progress_js(index, total, text))
        except Exception:
            log.debug("progress update dropped", exc_info=True)

    try:
        url = stack.start(progress)
    except Cancelled:
        return
    except StackError as exc:
        log.error("start failed: %s", exc)
        window.load_html(error_html(str(exc), str(stack.config.logs_dir)))
        return
    except Exception as exc:
        log.exception("start crashed")
        window.load_html(error_html(f"Unexpected error: {exc}", str(stack.config.logs_dir)))
        return
    log.info("dashboard ready at %s", url)
    window.load_url(url)


def configure_logging(config: LaunchConfig) -> None:
    config.logs_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=config.logs_dir / "desktop.log", level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )


def run(config: LaunchConfig, webview: Any) -> int:
    stack = Stack(config)
    window = webview.create_window(
        "Vigilia", html=loading_html(), width=1440, height=900, min_size=(1024, 700), background_color="#0f172a"
    )

    def on_closing() -> None:
        stopped = stack.stop()
        log.info("window closing; stopped %s", ", ".join(stopped) or "nothing")

    window.events.closing += on_closing
    try:
        webview.start(boot, (window, stack))
    finally:
        stack.stop()
        log.info("window closed")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    config = parse_args(argv)
    if config.check:
        print(config.describe())
        return 0
    configure_logging(config)
    import webview

    return run(config, webview)


if __name__ == "__main__":
    sys.exit(main())
