# Deploying Vigilia

This guide describes how to deploy Vigilia to production using `docker-compose.prod.yml`, `Dockerfile`, and `frontend/Dockerfile`.

## Recommended Target: Single Cloud VM with Docker Compose

Run the full stack on a single Ubuntu 24.04 LTS VM (4 vCPU, 8 GB RAM, 80-100 GB SSD) using Docker Compose and Caddy for TLS termination.

### Why a Single VM Instead of Managed Kubernetes

At Vigilia's current scale (one modular-monolith FastAPI service, one React SPA behind nginx, one Postgres 16 database, and one Memgraph instance), managed Kubernetes (EKS, GKE, or AKS) adds cost and operational overhead without solving a bottleneck:

- **Cost**: Managed Kubernetes control planes cost roughly $73/month before worker nodes, load balancers (~$18-25/month), and NAT gateways. A single 4 vCPU / 8 GB VM runs the entire stack for roughly $15-65/month depending on provider.
- **Stateful simplicity**: Memgraph is an in-memory graph database, and Postgres 16 uses `shm_size: 1gb` on a local volume for parallel ledger queries. Neither benefits from stateless horizontal pod autoscaling at this size, and Kubernetes StatefulSets, CSI drivers, ingress controllers, and `cert-manager` add failure modes for one team to operate.
- **Same-origin cookie boundary**: The frontend nginx container proxies `/v1/` and `/health` to `backend:8000` over the internal Docker bridge network, keeping the `vigilia_session` cookie `HttpOnly` and `SameSite=Strict` with zero CORS surface.
- **Clean migration path**: If traffic or compliance later requires multi-node HA, Postgres can move to managed RDS or Cloud SQL and the `backend` and `frontend` container images already run unchanged on ECS, Cloud Run, or Kubernetes.

---

## Architecture in Production

- **Caddy (host)**: Listens on `:80` and `:443`, obtains and renews Let's Encrypt TLS certificates automatically, and reverse-proxies HTTPS traffic to `127.0.0.1:8080`.
- **`frontend` (`nginx:1.27-alpine`, non-root)**: Serves the compiled Vite bundle (`dist/`) on port `8080` (bound only to `127.0.0.1`), handles SPA fallback routing, and proxies `/v1/` and `/health` to `http://backend:8000` with `X-Forwarded-Proto` preserved.
- **`backend` (`python:3.13-slim`, non-root)**: Multi-stage image built with `uv sync --locked --no-dev --no-editable` (no dev dependencies, no `torch`/`wandb` ML training bloat). Runs `uvicorn` with `--proxy-headers` on internal port `8000` (not published to the host).
- **`postgres` (`postgres:16`)**: Internal network only, `shm_size: 1gb`, persisted in named volume `postgres_data`.
- **`memgraph` (`memgraph/memgraph:2.22.0`)**: Internal network only, persisted in named volume `memgraph_data`.

---

## Exact Deployment Steps

### 1. Provision the VM and DNS

1. Provision an Ubuntu 24.04 LTS VM (4 vCPU, 8 GB RAM, 80-100 GB SSD) in your cloud account.
2. Create an `A` (and optional `AAAA`) DNS record pointing your domain (for example `vigilia.example.com`) to the VM's public IP.
3. Configure the cloud security group and UFW firewall to allow only:
   - `22/tcp` (SSH, restricted to your admin IP or bastion if possible)
   - `80/tcp` (ACME HTTP-01 challenge and HTTP-to-HTTPS redirect)
   - `443/tcp` (HTTPS)

### 2. Install Docker, Compose, and Caddy

Run on the VM as a sudo-capable user:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg caddy

curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
newgrp docker

docker --version
docker compose version
```

### 3. Configure the Application Directory and Secrets

Create `/opt/vigilia` and copy `docker-compose.prod.yml` and `.env.example` from this repository:

```bash
sudo mkdir -p /opt/vigilia /opt/vigilia/backups
sudo chown -R "$USER":"$USER" /opt/vigilia
cd /opt/vigilia
```

Copy `.env.example` to `.env` and lock down permissions:

```bash
cp .env.example .env
chmod 600 .env
```

Edit `.env` and replace every placeholder:

- `POSTGRES_USER`: database role name (for example `vigilia`)
- `POSTGRES_PASSWORD`: generate with `openssl rand -base64 32` (avoid `#` or `$` if shell-sourcing unquoted)
- `POSTGRES_DB`: database name (for example `vigilia`)
- `MEMGRAPH_URI`: keep `bolt://memgraph:7687`
- `ANTHROPIC_API_KEY`: Anthropic API key for natural-language-to-Cypher in Graph Explorer (leave empty if Graph Explorer NL translation is not enabled yet)
- `VIGILIA_CYPHER_MODEL`: model ID (default `claude-opus-5-5`)
- `VIGILIA_COOKIE_SECURE`: keep `1` when serving over HTTPS (set `0` only for temporary plain-HTTP testing on a non-localhost IP)
- `FRONTEND_PORT`: keep `8080`
- `VIGILIA_BACKEND_IMAGE`: `ghcr.io/<github-org-or-user>/vigilia-backend:latest`
- `VIGILIA_FRONTEND_IMAGE`: `ghcr.io/<github-org-or-user>/vigilia-frontend:latest`

### 4. Configure TLS with Caddy

Replace `/etc/caddy/Caddyfile`:

```caddyfile
vigilia.example.com {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8080
}
```

Reload Caddy:

```bash
sudo systemctl enable --now caddy
sudo systemctl reload caddy
```

Caddy terminates TLS on `:443`, redirects `:80` to `:443`, and sets `X-Forwarded-Proto: https`. The `frontend` nginx container forwards `X-Forwarded-Proto` to `backend`, and `uvicorn --proxy-headers` marks the request scheme as `https` so `SecurityHeadersMiddleware` emits `Strict-Transport-Security` and `vigilia_session` stays `Secure` and `SameSite=Strict`.

### 5. Pull Images, Start Databases, and Run Migrations

If GHCR packages are private, authenticate Docker once on the VM using a read-only GitHub PAT (`read:packages`):

```bash
echo "$GHCR_READ_TOKEN" | docker login ghcr.io -u <github-username> --password-stdin
```

Start the databases and wait until they report `healthy`:

```bash
cd /opt/vigilia
docker compose -f docker-compose.prod.yml pull
docker compose -f docker-compose.prod.yml up -d postgres memgraph
docker compose -f docker-compose.prod.yml ps
```

Run Alembic migrations before starting the API server:

```bash
docker compose -f docker-compose.prod.yml run --rm backend python -m vigilia.infra.db.migrate
```

Start the full stack:

```bash
docker compose -f docker-compose.prod.yml up -d
```

Verify health locally on the VM and externally over HTTPS:

```bash
curl -fsS http://127.0.0.1:8080/health
curl -fsS https://vigilia.example.com/health
```

### 6. Create the First Admin User

Vigilia has no default user and no self-signup route. Create the first operator account with `scripts/create_user.py`:

```bash
docker compose -f docker-compose.prod.yml exec -it backend \
  python scripts/create_user.py alice --display-name "Alice Ng" --role admin --role analyst --role auditor
```

Why all three roles:

- `admin` (migration `0005`): grants `ingest:write` for live graph ingestion.
- `analyst` (migrations `0003`, `0004`, `0005`): grants `ledger:read`, `alerts:read`, `alerts:write`, and `graph:read`.
- `auditor` (migrations `0003`, `0004`, `0005`): grants `audit:read` in addition to ledger, alerts, and graph read permissions.

`scripts/create_user.py` prompts for the password twice via `getpass` so credentials never appear in shell history or `ps` output, hashes with argon2id, and records a `user.created` event in `audit_events`.

---

## Database Migrations on Upgrades

Whenever a release adds an Alembic migration under `src/vigilia/infra/db/migrations/versions/`:

1. Back up Postgres (see below).
2. Pull the new images: `docker compose -f docker-compose.prod.yml pull backend frontend`.
3. Run migrations once via a one-off container before replacing the running backend:
   ```bash
   docker compose -f docker-compose.prod.yml run --rm backend python -m vigilia.infra.db.migrate
   ```
4. Recreate updated containers:
   ```bash
   docker compose -f docker-compose.prod.yml up -d --remove-orphans
   ```

Never run `alembic upgrade` concurrently from multiple containers, and never point a local migration command at the production `DATABASE_URL` by accident.

---

## Database Backups

### Postgres Daily Logical Backup

Create `/opt/vigilia/backup_postgres.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail

cd /opt/vigilia
set -a
source .env
set +a

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="/opt/vigilia/backups/vigilia-${STAMP}.dump"

docker compose -f docker-compose.prod.yml exec -T postgres \
  pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > "$OUT"

find /opt/vigilia/backups -name "vigilia-*.dump" -mtime +14 -delete
```

Schedule daily at 02:15 UTC via `cron`:

```text
15 2 * * * /opt/vigilia/backup_postgres.sh >> /opt/vigilia/backups/backup.log 2>&1
```

Copy backups off the VM to object storage (for example S3, Cloudflare R2, or Backblaze B2 via `rclone sync /opt/vigilia/backups remote:vigilia-backups`) so a VM disk loss does not destroy backups. Verify backups periodically by restoring into a scratch Postgres container with `pg_restore`.

### Memgraph Backups

Memgraph persists snapshots and WAL logs in the `memgraph_data` Docker volume (`/var/lib/memgraph`). For point-in-time recovery, either enable cloud VM block-volume snapshots or copy `/var/lib/memgraph` snapshots off-host after triggering a snapshot in `mgconsole` (`CREATE SNAPSHOT;`). Remember that the Elliptic benchmark and future Postgres-to-Memgraph sync can also repopulate Memgraph from Postgres and source datasets.

---

## CI/CD Automated Deploy Setup

`.github/workflows/ci-cd.yml` includes a `deploy` job gated on:

1. `github.ref == 'refs/heads/production'` and `docker-build` passing (lint, unit tests, smoke tests, integration tests, security scans, and Trivy scan).
2. Manual reviewer approval on the GitHub `production` environment.
3. Repository or environment variable `DEPLOY_ENABLED` equal to `'true'` (disabled by default so pushes before a cloud account exists do not fail).

When a VM is ready, configure the GitHub `production` environment:

- **Variable**: `DEPLOY_ENABLED` = `true`
- **Secrets**:
  - `DEPLOY_HOST`: VM public IP or hostname
  - `DEPLOY_USER`: SSH username on the VM (in the `docker` group)
  - `DEPLOY_SSH_KEY`: private SSH key dedicated to GitHub Actions deploys
  - `DEPLOY_KNOWN_HOSTS`: output of `ssh-keyscan -H <DEPLOY_HOST>` for host-key verification
  - `DEPLOY_PORT`: optional SSH port (defaults to `22` if unset)
  - `DEPLOY_PATH`: optional directory on the VM containing `docker-compose.prod.yml` and `.env` (defaults to `/opt/vigilia` if unset)

---

## Cost Estimate (Monthly, USD)

### Single Cloud VM (Recommended)

| Item | Low-Cost (Hetzner Cloud) | Hyperscaler (AWS / DigitalOcean) |
| --- | --- | --- |
| Compute (4 vCPU, 8 GB RAM, ~80-160 GB SSD) | $12-16 (CX32 / CCX23) | $48 (DO Droplet) - $61 (AWS `t3.large`) |
| Off-VM backup storage (100 GB object storage + snapshots) | $2-4 | $3-8 |
| Domain registration & DNS | $1 | $1-2 |
| **Infrastructure subtotal** | **$15-21 / month** | **$52-71 / month** |
| Anthropic API (Graph Explorer NL-to-Cypher, pay-as-you-go) | Usage-dependent ($0 if disabled) | Usage-dependent ($0 if disabled) |

### Managed Kubernetes Comparison (Why Not Used Yet)

| Item | Managed Kubernetes Minimum (EKS / GKE / AKS) |
| --- | --- |
| Control plane fee | ~$73 / month |
| Worker nodes (2x 2 vCPU / 4-8 GB for headroom) | ~$60-120 / month |
| Cloud Load Balancer + NAT Gateway | ~$35-55 / month |
| Managed Postgres (optional) | ~$15-60 / month |
| **Total** | **~$183-308+ / month** |

---

## Untested Pending a Cloud Account

No cloud account or external VM exists yet, so the following steps are documented from configuration inspection and have **not** been executed against live cloud infrastructure:

1. Provisioning the cloud VM, DNS A record, and firewall rules.
2. Live Let's Encrypt ACME certificate issuance and renewal via Caddy over ports 80/443.
3. End-to-end GitHub Actions `deploy` job pushing `vigilia-backend` and `vigilia-frontend` images to `ghcr.io` and deploying over SSH.
4. Running `docker compose -f docker-compose.prod.yml up -d` end-to-end with Caddy TLS in front, `pg_dump` cron backup + off-VM sync, and creating the first admin user on the remote VM.
5. Note on backend image dependencies: `Dockerfile` uses `uv sync --locked --no-dev --no-editable` (omitting `--extra ml` so `torch`, `torch_geometric`, and `wandb` are not shipped in the API image, because `vigilia.api.main` does not import `vigilia.ml`). If an ML inference endpoint importing `torch` is added later, add `--extra ml` back to `Dockerfile`.
