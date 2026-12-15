from __future__ import annotations

import http.server
import io
import socket
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

import pytest

from vigilia.desktop import stack as stack_mod
from vigilia.desktop.config import LaunchConfig
from vigilia.desktop.stack import STEPS, Cancelled, Stack, StackError, System


@dataclass
class Result:
    returncode: int = 0
    stdout: str = ""
    stderr: str = ""


class Proc:
    def __init__(self, pid: int, code: int | None = None) -> None:
        self.pid = pid
        self.code = code

    def poll(self) -> int | None:
        return self.code


class Fake:
    def __init__(self, tmp_path: Path) -> None:
        self.calls: list[list[str]] = []
        self.spawned: list[tuple[list[str], Path, dict]] = []
        self.killed: list[int] = []
        self.sleeps = 0
        self.now = 0.0
        self.counts = {"transactions": "100", "alerts": "5", "users": "2"}
        self.health = ["healthy"]
        self.fail: dict[str, Result] = {}
        self.open_ports: set[int] = set()
        self.http: dict[str, tuple[int, str] | None] = {}
        self.ready_after_spawn = True
        self.npm = r"C:\node\npm.cmd"
        self.env_seen: list[dict] = []

    def run(self, cmd, cwd, env):
        cmd = list(cmd)
        self.calls.append(cmd)
        self.env_seen.append(env)
        joined = " ".join(cmd)
        for key, result in self.fail.items():
            if key in joined:
                return result
        if "psql" in cmd:
            table = cmd[-1].split()[-1]
            value = self.counts.get(table)
            if value is None:
                return Result(1, "", f'ERROR:  relation "{table}" does not exist')
            return Result(0, value + "\n")
        if "ps" in cmd and "-q" in cmd:
            return Result(0, "abc123\n")
        if cmd[:2] == ["docker", "inspect"]:
            return Result(0, (self.health.pop(0) if len(self.health) > 1 else self.health[0]) + "\n")
        return Result(0, "")

    def spawn(self, cmd, cwd, env, log):
        self.spawned.append((list(cmd), cwd, env))
        if self.ready_after_spawn:
            port = 8000 if "uvicorn" in " ".join(cmd) else 5173
            self.http.setdefault(f"port{port}", (200, '{"status":"ok"}'))
        return Proc(1000 + len(self.spawned))

    def http_get(self, url):
        if url.endswith("/health"):
            return self.http.get("port8000")
        return self.http.get("port5173")

    def sleep(self, s):
        self.sleeps += 1
        self.now += s

    def system(self) -> System:
        return System(
            run=self.run, spawn=self.spawn, port_open=lambda p: p in self.open_ports, http_get=self.http_get,
            kill_tree=self.killed.append, which=lambda n: self.npm if n == "npm.cmd" else None,
            sleep=self.sleep, clock=lambda: self.now, environ={"BASE": "1"}, open_log=lambda p: io.BytesIO(),
        )


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "frontend" / "node_modules").mkdir(parents=True)
    (tmp_path / "data" / "synthetic" / "dev-7").mkdir(parents=True)
    return tmp_path


@pytest.fixture
def fake(repo):
    return Fake(repo)


def make(fake, repo, **kw):
    cfg = LaunchConfig(repo_root=repo, python="py.exe", compose_project="proj", timeout=5, **kw)
    return Stack(cfg, fake.system())


def test_start_runs_every_step_in_order_and_returns_the_dashboard(fake, repo):
    s = make(fake, repo)
    seen = []
    url = s.start(lambda i, n, text: seen.append((i, n, text)))
    assert url == "http://localhost:5173"
    labels = [t for (_, _, t) in seen if t in STEPS]
    assert labels == list(STEPS)
    assert all(n == len(STEPS) for (_, n, _) in seen)
    assert [i for (i, _, t) in seen if t in STEPS] == list(range(1, len(STEPS) + 1))
    assert "100 transactions in the ledger" in [t for (_, _, t) in seen]
    assert [o.name for o in s.owned] == ["API", "dashboard"]
    api_cmd, api_cwd, api_env = fake.spawned[0]
    assert api_cmd[:4] == ["py.exe", "-m", "uvicorn", "vigilia.api.main:app"]
    assert api_cmd[api_cmd.index("--app-dir") + 1] == str(repo / "src")
    assert api_cmd[-4:] == ["--host", "127.0.0.1", "--port", "8000"]
    assert api_cwd == repo
    assert api_env["DATABASE_URL"].endswith(":5432/vigilia") and api_env["BASE"] == "1"
    web_cmd, web_cwd, _ = fake.spawned[1]
    assert web_cmd == [fake.npm, "run", "dev", "--", "--port", "5173", "--strictPort"]
    assert web_cwd == repo / "frontend"
    assert ["docker", "compose", "-p", "proj", "up", "-d", "postgres", "memgraph"] in fake.calls
    assert ["py.exe", "-m", "vigilia.infra.db.migrate"] in fake.calls
    assert not any("loader" in " ".join(c) or "run_detector" in " ".join(c) for c in fake.calls)
    assert all(e["DATABASE_URL"].endswith(":5432/vigilia") for e in fake.env_seen)


def test_docker_not_running_says_so(fake, repo):
    fake.fail["docker info"] = Result(1)
    with pytest.raises(StackError, match="Docker Desktop is not running"):
        make(fake, repo).start(lambda *a: None)
    assert fake.calls == [["docker", "info"]]


def test_failed_command_reports_exit_code_and_tail(fake, repo):
    fake.fail[" up -d"] = Result(3, "", "\n".join(f"line{i}" for i in range(10)))
    with pytest.raises(StackError) as err:
        make(fake, repo).compose_up()
    msg = str(err.value)
    assert "Could not start Postgres and Memgraph (exit code 3)" in msg
    assert "line9" in msg and "line5" in msg and "line4" not in msg


def test_failed_command_falls_back_to_stdout(fake, repo):
    fake.fail["migrate"] = Result(1, "out-detail", "")
    with pytest.raises(StackError, match="out-detail"):
        make(fake, repo).migrate()


def test_wait_postgres_polls_until_healthy(fake, repo):
    fake.health = ["starting", "starting", "healthy"]
    make(fake, repo).wait_postgres()
    assert fake.sleeps == 2
    assert ["docker", "inspect", "--format", "{{.State.Health.Status}}", "abc123"] in fake.calls


def test_wait_postgres_unhealthy(fake, repo):
    fake.health = ["unhealthy"]
    with pytest.raises(StackError, match="unhealthy"):
        make(fake, repo).wait_postgres()


def test_wait_postgres_times_out(fake, repo):
    fake.health = ["starting"]
    with pytest.raises(StackError, match="not healthy after 5 s"):
        make(fake, repo).wait_postgres()
    assert fake.sleeps == 5


def test_wait_postgres_without_container(fake, repo):
    fake.fail["ps -q"] = Result(0, "")
    with pytest.raises(StackError, match="container is not running"):
        make(fake, repo).wait_postgres()


def test_count_rows(fake, repo):
    s = make(fake, repo)
    assert s.count_rows("users") == 2
    fake.counts.pop("alerts", None)
    assert s.count_rows("alerts") is None
    with pytest.raises(KeyError):
        s.count_rows("users; drop table users")
    fake.fail["psql"] = Result(2, "", "connection refused")
    with pytest.raises(StackError, match="Could not count rows in 'users': connection refused"):
        s.count_rows("users")
    fake.fail["psql"] = Result(0, "nonsense")
    with pytest.raises(StackError, match="Unexpected output"):
        s.count_rows("users")
    fake.fail["psql"] = Result(0, "")
    with pytest.raises(StackError, match="Unexpected output"):
        s.count_rows("users")


def test_psql_command_targets_the_project(fake, repo):
    make(fake, repo).count_rows("users")
    assert fake.calls[-1] == [
        "docker", "compose", "-p", "proj", "exec", "-T", "postgres", "psql", "-U", "vigilia", "-d", "vigilia",
        "-tAc", "select count(*) from users",
    ]


@pytest.mark.parametrize("count", ["0", None])
def test_empty_ledger_is_loaded(fake, repo, count):
    fake.counts["transactions"] = count
    assert make(fake, repo).ensure_ledger() == "Dataset loaded"
    assert fake.calls[-1] == [
        "py.exe", "-m", "vigilia.infra.db.loader", "--data", str(repo / "data" / "synthetic" / "dev-7"),
        "--workers", "8",
    ]


def test_empty_ledger_with_skip_load(fake, repo):
    fake.counts["transactions"] = "0"
    assert make(fake, repo, skip_load=True).ensure_ledger() == "Ledger is empty (loading skipped)"
    assert not any("loader" in " ".join(c) for c in fake.calls)


def test_empty_ledger_without_dataset(fake, repo):
    fake.counts["transactions"] = "0"
    (repo / "data" / "synthetic" / "dev-7").rmdir()
    with pytest.raises(StackError, match="no dataset was found"):
        make(fake, repo).ensure_ledger()


def test_full_ledger_is_left_alone(fake, repo):
    fake.counts["transactions"] = "8690000"
    assert make(fake, repo).ensure_ledger() == "8,690,000 transactions in the ledger"


def test_alerts(fake, repo):
    assert make(fake, repo, skip_detector=True).ensure_alerts() == "Detector skipped"
    assert fake.calls == []
    fake.counts["alerts"] = "1234"
    assert make(fake, repo).ensure_alerts() == "1,234 alerts already present"
    fake.counts["alerts"] = "0"
    assert make(fake, repo).ensure_alerts() == "Detector finished"
    assert fake.calls[-1] == ["py.exe", str(repo / "scripts" / "run_detector.py")]


@pytest.mark.parametrize("count", ["0", None])
def test_no_users_explains_how_to_create_one(fake, repo, count):
    fake.counts["users"] = count
    with pytest.raises(StackError) as err:
        make(fake, repo, pg_port=6543).ensure_users()
    assert "create_user.py" in str(err.value)
    assert "127.0.0.1:6543" in str(err.value)


def test_users_present(fake, repo):
    assert make(fake, repo).ensure_users() == "2 user(s)"


def test_running_api_and_dashboard_are_reused_not_owned(fake, repo):
    fake.open_ports = {8000, 5173}
    fake.http = {"port8000": (200, '{"status":"ok"}'), "port5173": (404, "")}
    s = make(fake, repo)
    assert s.start_api() == "Reusing the API already on port 8000"
    assert s.start_web() == "Reusing the dashboard already on port 5173"
    assert fake.spawned == [] and s.owned == []
    assert s.stop() == []


@pytest.mark.parametrize("reply", [None, (500, '{"status":"ok"}'), (200, '{"status":"down"}')])
def test_port_held_by_something_else_is_an_error(fake, repo, reply):
    fake.open_ports = {8000}
    fake.http = {"port8000": reply}
    with pytest.raises(StackError, match="Port 8000 is taken"):
        make(fake, repo).start_api()


@pytest.mark.parametrize("status,ok", [(200, True), (499, True), (500, False), (199, False)])
def test_dashboard_response_codes(fake, repo, status, ok):
    fake.http = {"port5173": (status, "")}
    assert make(fake, repo)._responds("dashboard", "http://localhost:5173") is ok


def test_missing_npm(fake, repo):
    fake.npm = None
    with pytest.raises(StackError, match="npm was not found"):
        make(fake, repo).start_web()


def test_npm_falls_back_to_plain_npm(fake, repo):
    s = make(fake, repo)
    s.sys.which = lambda n: "/usr/bin/npm" if n == "npm" else None
    s.start_web()
    assert fake.spawned[0][0][0] == "/usr/bin/npm"


def test_missing_node_modules_runs_npm_ci(fake, repo):
    (repo / "frontend" / "node_modules").rmdir()
    make(fake, repo, web_port=15173).start_web()
    assert fake.calls[-1] == [fake.npm, "--prefix", str(repo / "frontend"), "ci"]
    assert fake.spawned[0][0][-2:] == ["15173", "--strictPort"]


def test_started_process_logs_go_to_the_logs_dir(fake, repo):
    s = make(fake, repo)
    s.start_api()
    assert s.owned[0].log == repo / "data" / "logs" / "desktop-api.log"
    assert (repo / "data" / "logs").is_dir()


@pytest.mark.parametrize("code", [3, 0])
def test_wait_ready_detects_a_crashed_process(fake, repo, code):
    s = make(fake, repo)
    s.start_api()
    s.owned[0].proc.code = code
    with pytest.raises(StackError, match=f"The API stopped with exit code {code}"):
        s.wait_ready()


def test_wait_ready_needs_both_services(fake, repo):
    fake.ready_after_spawn = False
    fake.http = {"port8000": (200, '{"status":"ok"}')}
    with pytest.raises(StackError, match="did not answer within 5 s"):
        make(fake, repo).wait_ready()
    assert fake.sleeps == 5


def test_wait_ready_returns_when_both_answer(fake, repo):
    fake.http = {"port8000": (200, '{"status":"ok"}'), "port5173": (200, "")}
    make(fake, repo).wait_ready()
    assert fake.sleeps == 0


def test_stop_kills_only_running_owned_processes_once(fake, repo):
    s = make(fake, repo)
    s.start_api()
    s.start_web()
    s.owned[0].proc.code = 0
    assert s.stop() == ["dashboard"]
    assert fake.killed == [s.owned[1].proc.pid]
    assert s.stop() == []
    assert fake.killed == [s.owned[1].proc.pid]
    assert not any(c[-1] == "stop" for c in fake.calls)


def test_stop_containers_when_asked(fake, repo):
    s = make(fake, repo, stop_containers=True)
    assert s.stop() == ["containers"]
    assert fake.calls[-1] == ["docker", "compose", "-p", "proj", "stop"]


def test_closing_during_start_cancels(fake, repo):
    s = make(fake, repo)
    s.stop()
    reported = []
    with pytest.raises(Cancelled):
        s.start(lambda *a: reported.append(a))
    assert reported == []
    with pytest.raises(Cancelled):
        s._start("API", ["x"], "x.log", repo)
    assert fake.calls == [] and fake.spawned == []


def test_close_between_steps_stops_the_rest(fake, repo):
    s = make(fake, repo)

    def progress(i, n, text):
        if text == "Starting the API":
            s.stop()

    with pytest.raises(Cancelled):
        s.start(progress)
    assert fake.spawned == []


def test_real_port_probe():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    port = srv.getsockname()[1]
    try:
        assert stack_mod._port_open(port) is True
    finally:
        srv.close()
    assert stack_mod._port_open(port) is False


def test_real_http_get():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"status":"ok"}' if self.path == "/health" else b"nope"
            self.send_response(200 if self.path == "/health" else 404)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        assert stack_mod._http_get(f"http://127.0.0.1:{port}/health") == (200, '{"status":"ok"}')
        assert stack_mod._http_get(f"http://127.0.0.1:{port}") == (404, "nope")
    finally:
        server.shutdown()
        server.server_close()
    assert stack_mod._http_get(f"http://127.0.0.1:{port}/health") is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process flags")
def test_real_run_and_spawn(tmp_path):
    result = stack_mod._run([sys.executable, "-c", "print('hi')"], tmp_path, {"SYSTEMROOT": "C:\\Windows"})
    assert (result.returncode, result.stdout.strip()) == (0, "hi")
    log = open(tmp_path / "out.log", "ab")
    try:
        proc = stack_mod._spawn([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, None, log)
    finally:
        log.close()
    assert proc.poll() is None
    stack_mod._kill_tree(proc.pid)
    assert proc.wait(timeout=60) != 0


def test_default_system_uses_the_real_helpers():
    s = System()
    assert s.run is stack_mod._run and s.spawn is stack_mod._spawn and s.kill_tree is stack_mod._kill_tree
    assert s.port_open is stack_mod._port_open and s.http_get is stack_mod._http_get
    assert s.which("definitely-not-a-real-binary-xyz") is None
    assert "PATH" in s.environ or "Path" in s.environ


def test_stop_kills_the_dashboard_before_the_api(fake, repo):
    s = make(fake, repo)
    s.start_api()
    s.start_web()
    assert s.stop() == ["dashboard", "API"]
    assert fake.killed == [s.owned[1].proc.pid, s.owned[0].proc.pid]


def test_kill_tree_kills_the_whole_tree(monkeypatch):
    seen = []
    monkeypatch.setattr(stack_mod, "_run", lambda cmd, cwd, env: seen.append(list(cmd)))
    stack_mod._kill_tree(4321)
    assert seen == [["taskkill", "/T", "/F", "/PID", "4321"]]
