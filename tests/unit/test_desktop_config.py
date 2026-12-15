from pathlib import Path

from vigilia.desktop.config import REPO_ROOT, LaunchConfig, console_python, parse_args


def test_console_python_swaps_pythonw_for_python():
    assert console_python(r"C:\venv\Scripts\pythonw.exe") == str(Path(r"C:\venv\Scripts\python.exe"))
    assert console_python(r"C:\venv\Scripts\PythonW.EXE").endswith("python.exe")
    assert console_python(r"C:\venv\Scripts\python.exe") == r"C:\venv\Scripts\python.exe"


def test_repo_root_is_the_checkout():
    assert (REPO_ROOT / "docker-compose.yml").exists()
    assert (REPO_ROOT / "src" / "vigilia" / "desktop").is_dir()


def test_defaults_match_the_demo_stack():
    c = parse_args([])
    assert (c.api_port, c.web_port, c.pg_port, c.bolt_port, c.mg_log_port) == (8000, 5173, 5432, 7687, 7444)
    assert c.compose_project == "vigilia"
    assert not (c.skip_load or c.skip_detector or c.stop_containers or c.check)
    assert c.timeout == 300.0
    assert c.repo_root == REPO_ROOT
    assert not c.python.lower().endswith("pythonw.exe")


def test_overrides_are_parsed(tmp_path):
    c = parse_args([
        "--repo-root", str(tmp_path), "--python", "py.exe", "--project", "p", "--api-port", "1",
        "--web-port", "2", "--pg-port", "3", "--bolt-port", "4", "--mg-log-port", "5", "--skip-load",
        "--skip-detector", "--stop-containers", "--check", "--timeout", "7",
    ])
    assert c == LaunchConfig(
        repo_root=tmp_path.resolve(), python="py.exe", compose_project="p", api_port=1, web_port=2, pg_port=3,
        bolt_port=4, mg_log_port=5, skip_load=True, skip_detector=True, stop_containers=True, check=True,
        timeout=7.0,
    )


def test_derived_urls_and_paths(tmp_path):
    c = LaunchConfig(repo_root=tmp_path, api_port=18000, web_port=15173, pg_port=15432, bolt_port=17687)
    assert c.database_url == "postgresql://vigilia:vigilia@127.0.0.1:15432/vigilia"
    assert c.memgraph_uri == "bolt://127.0.0.1:17687"
    assert c.health_url == "http://127.0.0.1:18000/health"
    assert c.web_url == "http://localhost:15173"
    assert c.src_dir == tmp_path / "src"
    assert c.frontend_dir == tmp_path / "frontend"
    assert c.logs_dir == tmp_path / "data" / "logs"
    assert c.dataset_dir == tmp_path / "data" / "synthetic" / "dev-7"


def test_child_env_points_children_at_this_stack(tmp_path):
    c = LaunchConfig(repo_root=tmp_path, api_port=1, pg_port=2, bolt_port=3, mg_log_port=4)
    env = c.child_env({"KEEP": "x", "DATABASE_URL": "postgresql://elsewhere"})
    assert env["KEEP"] == "x"
    assert env["DATABASE_URL"] == c.database_url
    assert env["MEMGRAPH_URI"] == c.memgraph_uri
    assert env["PYTHONPATH"] == str(tmp_path / "src")
    assert (env["VIGILIA_API_PORT"], env["VIGILIA_PG_PORT"]) == ("1", "2")
    assert (env["VIGILIA_BOLT_PORT"], env["VIGILIA_MG_LOG_PORT"]) == ("3", "4")
    assert env["PYTHONUNBUFFERED"] == "1"


def test_describe_lists_every_endpoint(tmp_path):
    c = LaunchConfig(repo_root=tmp_path, python="py.exe", compose_project="proj", pg_port=9)
    text = c.describe()
    for needle in (str(tmp_path), "py.exe", "proj", c.web_url, c.health_url, "127.0.0.1:9", c.memgraph_uri):
        assert needle in text


def test_each_skip_flag_is_independent():
    assert parse_args(["--skip-detector"]).skip_detector and not parse_args(["--skip-detector"]).skip_load
    assert parse_args(["--skip-load"]).skip_load and not parse_args(["--skip-load"]).skip_detector
