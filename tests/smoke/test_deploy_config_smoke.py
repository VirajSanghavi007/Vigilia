from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
ENV_VAR_RE = re.compile(r"(?<!\$)\$\{([A-Za-z_][A-Za-z0-9_]*)(?:[:?+-][^}]*)?\}")


def _parse_env_example(path: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        assert "=" in line, f"Invalid .env.example line: {line!r}"
        key, value = line.split("=", 1)
        key = key.strip()
        assert key, f"Empty env var key in line: {line!r}"
        entries[key] = value.strip()
    return entries


def _referenced_compose_vars(text: str) -> set[str]:
    return set(ENV_VAR_RE.findall(text))


def test_compose_files_parse_as_valid_yaml():
    for name in ("docker-compose.yml", "docker-compose.prod.yml"):
        data = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
        assert isinstance(data, dict), f"{name} did not parse into a mapping"
        services = data.get("services")
        assert isinstance(services, dict) and services, f"{name} has no services"


def test_compose_files_reference_only_env_example_vars():
    env_example = _parse_env_example(ROOT / ".env.example")
    assert env_example["POSTGRES_PASSWORD"] not in {"", "vigilia"}
    assert not env_example["ANTHROPIC_API_KEY"].startswith("sk-ant-")

    referenced: set[str] = set()
    for name in ("docker-compose.yml", "docker-compose.prod.yml"):
        referenced |= _referenced_compose_vars((ROOT / name).read_text(encoding="utf-8"))

    missing = referenced - set(env_example)
    assert not missing, f"Compose files reference vars missing from .env.example: {sorted(missing)}"


def test_prod_compose_services_healthchecks_restart_and_volumes():
    prod = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))
    services = prod["services"]
    assert set(services) == {"postgres", "memgraph", "backend", "frontend"}

    for svc_name, svc in services.items():
        assert svc.get("restart") == "unless-stopped", f"{svc_name} missing restart policy"
        assert "healthcheck" in svc, f"{svc_name} missing healthcheck"

    for internal_svc in ("postgres", "memgraph", "backend"):
        assert "ports" not in services[internal_svc], f"{internal_svc} must not expose host ports"

    assert services["backend"]["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert services["backend"]["depends_on"]["memgraph"]["condition"] == "service_healthy"
    assert services["frontend"]["depends_on"]["backend"]["condition"] == "service_healthy"

    named_volumes = set(prod["volumes"])
    assert {"postgres_data", "memgraph_data"} <= named_volumes
    assert any(v.startswith("postgres_data:") for v in services["postgres"]["volumes"])
    assert any(v.startswith("memgraph_data:") for v in services["memgraph"]["volumes"])


def test_dockerfiles_and_nginx_prod_configuration():
    backend_df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert backend_df.count("FROM ") >= 2
    assert "--no-dev" in backend_df
    assert "--group dev" not in backend_df
    assert "USER vigilia" in backend_df
    assert "HEALTHCHECK" in backend_df
    assert "/health" in backend_df

    frontend_df = (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert frontend_df.count("FROM ") >= 2
    assert "npm run build" in frontend_df
    assert "USER nginx" in frontend_df
    assert "HEALTHCHECK" in frontend_df

    nginx_conf = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "location /v1/" in nginx_conf
    assert "proxy_pass http://backend:8000;" in nginx_conf
    assert "location = /health" in nginx_conf
    assert "try_files $uri $uri/ /index.html;" in nginx_conf


def test_ci_workflow_parses_and_deploy_disabled_by_default():
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci-cd.yml").read_text(encoding="utf-8"))
    deploy = workflow["jobs"]["deploy"]
    assert deploy["environment"]["name"] == "production"
    steps = deploy["steps"]
    real_steps = [s for s in steps if s.get("name") != "Deployment disabled notice"]
    assert real_steps
    for step in real_steps:
        assert step.get("if") == "vars.DEPLOY_ENABLED == 'true'", f"Step {step.get('name')} not gated"
