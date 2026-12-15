# Vigilia

Graph-based anti-money-laundering (AML) detection. Transactions are stored as a graph (accounts and money flows), so laundering patterns like fan-out, fan-in and cycles can be found by looking at how money moves, not just at single rows.

Vigilia started as **Argus**, a graph neural network (GNN) with an analyst dashboard built for the **iDEA 2.0 hackathon** (Top 40+ finalist, judged by Union Bank of India). It is now being rebuilt as a platform that can take a live transaction stream at bank scale, with every design choice backed by a measured benchmark.

## Highlights

- **Found and fixed a 137x ingestion bottleneck at 1M nodes.** Live ingestion fell to **25 rows/s** on a 1,000,000-node graph. After four hypotheses were ruled out one by one (snapshots, WAL rotation, garbage collection, constraints), `PROFILE` showed every `MERGE` doing a full label scan: in Memgraph a unique constraint is not a queryable index. After the fix, the real API endpoint sustains **3,429 rows/s** on the same graph with zero errors. ([write-up](docs/BENCHMARK.md#root-cause-found-a-unique-constraint-is-not-a-queryable-index))
- **Bulk load at 1.17M rows/s.** Loaded the Elliptic Bitcoin dataset (203,769 transactions, 234,355 edges) in 1.64s with sharded `LOAD CSV`, about 4,500x faster than driver-side batching and in line with Memgraph's published number.
- **Shard count tested, not assumed.** At 15M nodes, 16 shards beat 24, even on a 24-core machine.
- **Hot/cold storage**: Memgraph in memory for recent activity, archived to Neo4j for history.

All numbers, methods and dead ends are in [docs/BENCHMARK.md](docs/BENCHMARK.md).

## Architecture

Vigilia is structured as a modular monolith under `src/vigilia/`:

```text
src/vigilia/
  api/      FastAPI routers only
  domain/   Framework-free business logic (alerts, auth rules, audit, ledger Protocols)
  ml/       Synthetic data generator, graph construction, models, model registry
  infra/    Postgres, Memgraph, passwords (implements domain Protocols)
  shared/   Logging
```

Dependency rule:
- `api/` depends on `domain/`, `ml/`, and `infra/`.
- `infra/` implements the interfaces (Protocols) defined in `domain/`.
- `domain/` remains framework-free.

## Tech Stack

- **Backend:** Python 3.13, FastAPI, `uv` for Python dependencies
- **Databases:** Postgres 16 (with Alembic migrations), Memgraph (graph database queried with Cypher)
- **Frontend:** React 18, Vite, TypeScript, Recharts in `frontend/`
- **CI (GitHub Actions):** `ruff`, `pytest` (unit, smoke, integration), `bandit`, `pip-audit`, CodeQL, Trivy
- **Graph storage benchmarks:** Memgraph (hot) with a Neo4j archive (cold); see [docs/BENCHMARK.md](docs/BENCHMARK.md)

## Quick Start

Start the full local stack with PowerShell:

```powershell
scripts/demo_up.ps1
```

This script starts Docker Postgres and Memgraph, applies migrations, loads data if the database is empty, runs the rule-based detector, starts the backend on `:8000`, and starts the dashboard on `http://localhost:5173`. Sign in with your user account on the dashboard.

To stop the services:

```powershell
scripts/demo_down.ps1
```

For a guided walkthrough of the running application, see [docs/DEMO.md](docs/DEMO.md).

## Running Tests

```bash
python -m pytest tests/unit
python -m pytest tests/smoke
python -m pytest tests/integration
npm --prefix frontend test
```

## Project Status

### Real and working today

- **Synthetic bank data generator (`src/vigilia/ml/synthetic`, version `1.1.0`):** Generates customers, accounts, counterparties, amounts, channels (ACH, wires, cash, card, P2P), corridors, and KYC attributes, with injected labelled laundering typologies (`structuring`, `rapid pass-through`, `layering/cycles`, `fan-in/fan-out`) alongside licit look-alike behaviour. The dev dataset has about 8.7 million transactions. The fidelity gate passes; the leakage gate does not pass yet (a tabular model without graph features reaches AUC `0.920`, above the `0.85` limit), which is an active work in progress so that graph structure is required to detect laundering.
- **Postgres ledger and read APIs:** Resumable loader and rollup tables backing `/v1/transactions`, `/v1/customers`, and summary endpoints.
- **Local authentication and authorization:** `argon2id` password hashing, server-side sessions in `HttpOnly` `SameSite=Strict` cookies, 15-minute idle and 12-hour absolute timeouts, role-based permissions (`analyst`, `auditor`), login lockout after repeated failures, and auditing of every `403` response.
- **Security hardening:** Authentication enforced on graph and ingest endpoints, plus security headers (`CSP`, `nosniff`, `frame-ancestors none`).
- **Tamper-evident audit trail:** Append-only, SHA-256 hash-chained `audit_events` table with a database trigger that rejects `UPDATE`, `DELETE`, and `TRUNCATE`; `/v1/audit/verify` verifies the full chain, and the Audit log page displays it.
- **Rule-based detector:** Rules (`structuring_cash`, `rapid_pass_through`, `fan_in`, `fan_out`, `cycle`, `large_cash`) generate alerts stored in Postgres and served via `/v1/alerts`. The Alert queue, Alert detail, and Cases views read these alerts, and status changes are audited.
- **Graph explorer:** Natural-language-to-Cypher querying over Memgraph using LLM-generated queries, backed by schema and query endpoints.
- **Research benchmark:** The Elliptic Bitcoin dataset is retained as the research benchmark for the GNN.
- **Dashboard:** Implemented in `frontend/` with pages for Overview, Alert queue, Cases, Transactions, Customers, Graph explorer, Investigators, Reports, Rules & models, Audit log, Typologies, Risk map, Risk trend, Settings, and Profile.

### In progress / not done

- GNN model (being rebuilt deliberately)
- Self-supervised learning on unlabelled data
- Postgres to Memgraph sync
- Hot/cold graph tiering
- SSO/SAML and MFA
- Cloud deployment
- Leakage gate on the synthetic data generator
- Reports (SAR/CTR) and notifications pages (still using demo data)

## v1: Argus (hackathon version)

The original app is preserved at commit [`90c3000`](https://github.com/VirajSanghavi007/Vigilia/tree/90c3000): a PyTorch Geometric GNN (PNAConv) scoring transactions on the IBM AML dataset, alert clustering by topology (fan-out, fan-in, cycle), a FastAPI + Postgres backend with authentication and an audit trail, and a dashboard with Cytoscape.js network graphs and Chart.js charts. Built as a team project for the hackathon.
