from __future__ import annotations

import http.client
import os
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any
from urllib.parse import urlsplit

from .config import LaunchConfig

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200

Progress = Callable[[int, int, str], None]

STEPS = (
    "Checking Docker",
    "Starting Postgres and Memgraph",
    "Waiting for Postgres",
    "Applying database migrations",
    "Checking the ledger",
    "Checking alerts",
    "Checking users",
    "Starting the API",
    "Starting the dashboard",
    "Waiting for the dashboard",
)


COUNT_QUERIES = {
    "transactions": "select count(*) from transactions",
    "alerts": "select count(*) from alerts",
    "users": "select count(*) from users",
}


class StackError(RuntimeError):
    pass


class Cancelled(StackError):
    pass


def _run(cmd: Sequence[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(cmd), cwd=cwd, env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW, check=False,
    )


def _spawn(cmd: Sequence[str], cwd: Path, env: dict[str, str], log: IO[Any]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        list(cmd), cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
    )


def _port_open(port: int) -> bool:
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            continue
    return False


def _http_get(url: str) -> tuple[int, str] | None:
    parts = urlsplit(url)
    conn = http.client.HTTPConnection(parts.hostname or "localhost", parts.port or 80, timeout=3)
    try:
        conn.request("GET", parts.path or "/")
        resp = conn.getresponse()
        return resp.status, resp.read(2048).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        return None
    finally:
        conn.close()


def _kill_tree(pid: int) -> None:
    _run(["taskkill", "/T", "/F", "/PID", str(pid)], Path.cwd(), dict(os.environ))


def _which(name: str) -> str | None:
    return shutil.which(name)


@dataclass
class System:
    run: Callable[[Sequence[str], Path, dict[str, str]], Any] = _run
    spawn: Callable[[Sequence[str], Path, dict[str, str], IO[Any]], Any] = _spawn
    port_open: Callable[[int], bool] = _port_open
    http_get: Callable[[str], tuple[int, str] | None] = _http_get
    kill_tree: Callable[[int], None] = _kill_tree
    which: Callable[[str], str | None] = _which
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    environ: dict[str, str] = field(default_factory=lambda: dict(os.environ))
    open_log: Callable[[Path], IO[Any]] = lambda p: open(p, "ab")


@dataclass
class Owned:
    name: str
    proc: Any
    log: Path


class Stack:
    def __init__(self, config: LaunchConfig, system: System | None = None) -> None:
        self.config = config
        self.sys = system or System()
        self.env = config.child_env(self.sys.environ)
        self.owned: list[Owned] = []
        self._lock = threading.Lock()
        self._closing = False
        self._stopped = False

    def _compose(self, *args: str) -> list[str]:
        return ["docker", "compose", "-p", self.config.compose_project, *args]

    def _call(self, cmd: Sequence[str], failure: str) -> str:
        self._check_cancel()
        result = self.sys.run(cmd, self.config.repo_root, self.env)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip().splitlines()[-5:]
            raise StackError(f"{failure} (exit code {result.returncode}).\n" + "\n".join(detail))
        return (result.stdout or "").strip()

    def _check_cancel(self) -> None:
        if self._closing:
            raise Cancelled("Vigilia was closed while starting.")

    def _psql(self, sql: str) -> subprocess.CompletedProcess[str]:
        cmd = self._compose("exec", "-T", "postgres", "psql", "-U", "vigilia", "-d", "vigilia", "-tAc", sql)
        return self.sys.run(cmd, self.config.repo_root, self.env)

    def count_rows(self, table: str) -> int | None:
        result = self._psql(COUNT_QUERIES[table])
        out = ((result.stdout or "") + (result.stderr or "")).strip()
        if result.returncode != 0:
            if "does not exist" in out:
                return None
            raise StackError(f"Could not count rows in '{table}': {out}")
        try:
            return int(out.splitlines()[0])
        except (ValueError, IndexError) as exc:
            raise StackError(f"Unexpected output counting '{table}': {out!r}") from exc

    def check_docker(self) -> None:
        self._check_cancel()
        result = self.sys.run(["docker", "info"], self.config.repo_root, self.env)
        if result.returncode != 0:
            raise StackError("Docker Desktop is not running. Start it, wait for the engine, then open Vigilia again.")

    def compose_up(self) -> None:
        self._call(self._compose("up", "-d", "postgres", "memgraph"), "Could not start Postgres and Memgraph")

    def wait_postgres(self) -> None:
        cid = self._call(self._compose("ps", "-q", "postgres"), "Could not find the postgres container")
        cid = cid.splitlines()[0].strip() if cid else ""
        if not cid:
            raise StackError("The postgres container is not running. Check 'docker compose ps'.")
        deadline = self.sys.clock() + self.config.timeout
        while self.sys.clock() < deadline:
            status = self._call(
                ["docker", "inspect", "--format", "{{.State.Health.Status}}", cid], "Could not inspect postgres"
            )
            if status == "healthy":
                return
            if status == "unhealthy":
                raise StackError("Postgres reported unhealthy. Check 'docker compose logs postgres'.")
            self.sys.sleep(1)
        raise StackError(f"Postgres was not healthy after {self.config.timeout:.0f} s.")

    def migrate(self) -> None:
        self._call([self.config.python, "-m", "vigilia.infra.db.migrate"], "Database migration failed")

    def ensure_ledger(self) -> str:
        count = self.count_rows("transactions")
        if count:
            return f"{count:,} transactions in the ledger"
        if self.config.skip_load:
            return "Ledger is empty (loading skipped)"
        if not self.config.dataset_dir.exists():
            raise StackError(f"The ledger is empty and no dataset was found at {self.config.dataset_dir}.")
        cmd = [self.config.python, "-m", "vigilia.infra.db.loader", "--data", str(self.config.dataset_dir)]
        self._call([*cmd, "--workers", "8"], "Loading the dataset failed")
        return "Dataset loaded"

    def ensure_alerts(self) -> str:
        if self.config.skip_detector:
            return "Detector skipped"
        count = self.count_rows("alerts")
        if count:
            return f"{count:,} alerts already present"
        script = self.config.repo_root / "scripts" / "run_detector.py"
        self._call([self.config.python, str(script)], "The detector failed")
        return "Detector finished"

    def ensure_users(self) -> str:
        count = self.count_rows("users")
        if not count:
            raise StackError(
                "There are no dashboard users yet. Create one in a terminal from the repository root:\n"
                f"$env:DATABASE_URL='{self.config.database_url}'; $env:PYTHONPATH='src'\n"
                "python scripts/create_user.py <name> --display-name <name> --role analyst --role auditor\n"
                "then open Vigilia again."
            )
        return f"{count} user(s)"

    def _reuse_or_start(self, name: str, port: int, probe: str, start: Callable[[], None]) -> str:
        self._check_cancel()
        if self.sys.port_open(port):
            if self._responds(name, probe):
                return f"Reusing the {name} already on port {port}"
            raise StackError(f"Port {port} is taken by another program, so the {name} cannot start.")
        start()
        return f"Started the {name} on port {port}"

    def _responds(self, name: str, url: str) -> bool:
        got = self.sys.http_get(url)
        if got is None:
            return False
        status, body = got
        if name == "API":
            return status == 200 and '"ok"' in body
        return 200 <= status < 500

    def _start(self, name: str, cmd: Sequence[str], log_name: str, cwd: Path) -> None:
        self.config.logs_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.config.logs_dir / log_name
        log = self.sys.open_log(log_path)
        try:
            with self._lock:
                self._check_cancel()
                proc = self.sys.spawn(cmd, cwd, self.env, log)
                self.owned.append(Owned(name, proc, log_path))
        finally:
            log.close()

    def start_api(self) -> str:
        cmd = [self.config.python, "-m", "uvicorn", "vigilia.api.main:app",
               "--app-dir", str(self.config.src_dir), "--host", "127.0.0.1", "--port", str(self.config.api_port)]
        return self._reuse_or_start(
            "API", self.config.api_port, self.config.health_url,
            lambda: self._start("API", cmd, "desktop-api.log", self.config.repo_root),
        )

    def _npm(self) -> str:
        npm = self.sys.which("npm.cmd") or self.sys.which("npm")
        if not npm:
            raise StackError("npm was not found. Install Node.js so the dashboard can run.")
        return npm

    def start_web(self) -> str:
        def start() -> None:
            npm = self._npm()
            if not (self.config.frontend_dir / "node_modules").exists():
                self._call([npm, "--prefix", str(self.config.frontend_dir), "ci"], "npm ci failed")
            cmd = [npm, "run", "dev", "--", "--port", str(self.config.web_port), "--strictPort"]
            self._start("dashboard", cmd, "desktop-web.log", self.config.frontend_dir)

        return self._reuse_or_start("dashboard", self.config.web_port, self.config.web_url, start)

    def wait_ready(self) -> None:
        deadline = self.sys.clock() + self.config.timeout
        targets = [("API", self.config.health_url), ("dashboard", self.config.web_url)]
        while self.sys.clock() < deadline:
            self._check_cancel()
            for owned in self.owned:
                code = owned.proc.poll()
                if code is not None:
                    raise StackError(f"The {owned.name} stopped with exit code {code}. See {owned.log}.")
            if all(self._responds(name, url) for name, url in targets):
                return
            self.sys.sleep(1)
        raise StackError(f"Vigilia did not answer within {self.config.timeout:.0f} s. Logs: {self.config.logs_dir}")

    def start(self, progress: Progress) -> str:
        actions: list[Callable[[], str | None]] = [
            self.check_docker, self.compose_up, self.wait_postgres, self.migrate, self.ensure_ledger,
            self.ensure_alerts, self.ensure_users, self.start_api, self.start_web, self.wait_ready,
        ]
        total = len(actions)
        for index, (label, action) in enumerate(zip(STEPS, actions, strict=True), start=1):
            self._check_cancel()
            progress(index, total, label)
            detail = action()
            if detail:
                progress(index, total, detail)
        return self.config.web_url

    def stop(self) -> list[str]:
        with self._lock:
            self._closing = True
            if self._stopped:
                return []
            self._stopped = True
            owned = list(reversed(self.owned))
        stopped = []
        for item in owned:
            if item.proc.poll() is None:
                self.sys.kill_tree(item.proc.pid)
                stopped.append(item.name)
        if self.config.stop_containers:
            self.sys.run(self._compose("stop"), self.config.repo_root, self.env)
            stopped.append("containers")
        return stopped
