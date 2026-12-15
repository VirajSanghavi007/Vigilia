from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def console_python(executable: str) -> str:
    path = Path(executable)
    if path.name.lower() == "pythonw.exe":
        return str(path.with_name("python.exe"))
    return executable


@dataclass(frozen=True)
class LaunchConfig:
    repo_root: Path = REPO_ROOT
    python: str = sys.executable
    compose_project: str = "vigilia"
    api_port: int = 8000
    web_port: int = 5173
    pg_port: int = 5432
    bolt_port: int = 7687
    mg_log_port: int = 7444
    skip_load: bool = False
    skip_detector: bool = False
    stop_containers: bool = False
    check: bool = False
    timeout: float = 300.0

    @property
    def src_dir(self) -> Path:
        return self.repo_root / "src"

    @property
    def frontend_dir(self) -> Path:
        return self.repo_root / "frontend"

    @property
    def logs_dir(self) -> Path:
        return self.repo_root / "data" / "logs"

    @property
    def dataset_dir(self) -> Path:
        return self.repo_root / "data" / "synthetic" / "dev-7"

    @property
    def database_url(self) -> str:
        return f"postgresql://vigilia:vigilia@127.0.0.1:{self.pg_port}/vigilia"

    @property
    def memgraph_uri(self) -> str:
        return f"bolt://127.0.0.1:{self.bolt_port}"

    @property
    def health_url(self) -> str:
        return f"http://127.0.0.1:{self.api_port}/health"

    @property
    def web_url(self) -> str:
        return f"http://localhost:{self.web_port}"

    def child_env(self, base: Mapping[str, str]) -> dict[str, str]:
        env = dict(base)
        env.update(
            PYTHONPATH=str(self.src_dir),
            DATABASE_URL=self.database_url,
            MEMGRAPH_URI=self.memgraph_uri,
            VIGILIA_API_PORT=str(self.api_port),
            VIGILIA_PG_PORT=str(self.pg_port),
            VIGILIA_BOLT_PORT=str(self.bolt_port),
            VIGILIA_MG_LOG_PORT=str(self.mg_log_port),
            PYTHONUNBUFFERED="1",
        )
        return env

    def describe(self) -> str:
        return "\n".join(
            [
                f"repo       {self.repo_root}",
                f"python     {self.python}",
                f"project    {self.compose_project}",
                f"dashboard  {self.web_url}",
                f"api        {self.health_url}",
                f"database   127.0.0.1:{self.pg_port}",
                f"memgraph   {self.memgraph_uri}",
            ]
        )


def parse_args(argv: Sequence[str] | None = None) -> LaunchConfig:
    parser = argparse.ArgumentParser(prog="vigilia-desktop", description="Run Vigilia in its own window.")
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--python", default=console_python(sys.executable))
    parser.add_argument("--project", default="vigilia")
    parser.add_argument("--api-port", type=int, default=8000)
    parser.add_argument("--web-port", type=int, default=5173)
    parser.add_argument("--pg-port", type=int, default=5432)
    parser.add_argument("--bolt-port", type=int, default=7687)
    parser.add_argument("--mg-log-port", type=int, default=7444)
    parser.add_argument("--skip-load", action="store_true")
    parser.add_argument("--skip-detector", action="store_true")
    parser.add_argument("--stop-containers", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--timeout", type=float, default=300.0)
    a = parser.parse_args(argv)
    return LaunchConfig(
        repo_root=a.repo_root.resolve(),
        python=a.python,
        compose_project=a.project,
        api_port=a.api_port,
        web_port=a.web_port,
        pg_port=a.pg_port,
        bolt_port=a.bolt_port,
        mg_log_port=a.mg_log_port,
        skip_load=a.skip_load,
        skip_detector=a.skip_detector,
        stop_containers=a.stop_containers,
        check=a.check,
        timeout=a.timeout,
    )
