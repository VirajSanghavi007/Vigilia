# Vigilia Demo Script (10 Minutes)

This is a 10-minute presenter script for walking through Vigilia end to end. It covers the live Postgres ledger, rule-based AML detection and case escalation, the SHA-256 hash-chained audit log, and natural-language-to-Cypher exploration over Memgraph, while being transparent about what is real today and what is still in progress.

## Before You Start

### Desktop app (one double-click)

Install the shortcut once, from the checkout you demo from:

```powershell
scripts/install_desktop_shortcut.ps1
```

It puts a **Vigilia** shortcut on the Desktop and in the Start Menu (remove them with `-Remove`). It needs the `desktop` extra (`pywebview`) in the Python you pass with `-Python` (default: the global venv).

Then start Docker Desktop and double-click **Vigilia**. A window opens with a progress page and walks the same steps as `demo_up.ps1`: Postgres and Memgraph in Docker, migrations, the dataset if the ledger is empty, the detector if there are no alerts yet, the API on `:8000` and the dashboard on `:5173`. When both answer, the window switches to the dashboard's sign-in page. Closing the window stops the API and the dashboard it started; Postgres and Memgraph keep running so the next launch is fast (stop them with `docker compose stop`, or start the app with `--stop-containers`).

- The first launch on a checkout can take a few minutes (Vite builds its dependency cache; the app waits up to 300 s, `--timeout` changes that). Open it once before the interview so later launches are quick.
- If the API or dashboard is already running (for example from `demo_up.ps1`), the app reuses it and leaves it running when closed.
- If a step fails, the window shows the reason and where the logs are: `data/logs/desktop.log` (steps), `desktop-api.log`, `desktop-web.log`.
- With no users in the database it stops and shows the `create_user.py` command to run first; it never creates accounts itself.
- Other ports or a separate throwaway stack: `python scripts/vigilia_desktop.pyw --project <name> --api-port <n> --web-port <n> --pg-port <n> --bolt-port <n> --mg-log-port <n>` (`--check` prints the settings and exits).

### Scripts

Or run the startup script from the repository root:

```powershell
scripts/demo_up.ps1
```

This starts Docker Postgres and Memgraph, runs Alembic migrations, loads the dev dataset if empty, runs the rule-based detector, starts the backend on `:8000`, and starts the dashboard on `http://localhost:5173`. Open `http://localhost:5173` and sign in with your own user. When finished, stop the stack with `scripts/demo_down.ps1`.

To share the demo with someone remote, run `scripts/demo_tunnel.ps1` after `demo_up.ps1`. It opens a Cloudflare quick tunnel (no account needed) and prints a public `https://<random>.trycloudflare.com` link to the dashboard on this laptop. The link works only while the laptop and tunnel are running, changes every time, and shows the sign-in page to anyone who has it, so share it only with the audience. `scripts/demo_down.ps1` stops the tunnel together with the backend and dashboard.

---

## Presenter Stops

### 1. Sign in

- **Click:** Open `http://localhost:5173`, enter your username and password on the sign-in screen, and submit.
- **Say:** Vigilia uses local authentication backed by argon2id password hashing and server-side sessions stored in HttpOnly, SameSite=Strict cookies with 15-minute idle and 12-hour absolute timeouts. Login lockout protects against repeated failures, role-based permissions separate `analyst` and `auditor` access, and every `403` denial is written to the audit log.

### 2. Overview

- **Click:** Review the landing `Overview` page after sign-in.
- **Say:** The Overview page summarizes activity from the Postgres ledger and current alerts in one place. Behind the dashboard is a modular monolith running on FastAPI and Postgres 16, populated here with our synthetic banking dev dataset of about 8.7 million transactions.

### 3. Transactions

- **Click:** Click `Transactions` in the navigation and browse or filter the transaction list.
- **Say:** These records come directly from the Postgres ledger via `/v1/transactions` using rollup tables and a resumable loader. The synthetic generator models channels including ACH, wires, cash, card, and P2P along with corridors and injected laundering typologies alongside licit look-alike behaviour.

### 4. Customers

- **Click:** Click `Customers` in the navigation and open a customer summary.
- **Say:** The `Customers` view is served by `/v1/customers` and surfaces KYC attributes, accounts, counterparties, and rollup metrics from the ledger. Keeping customer and transaction reads in Postgres gives analysts fast, deterministic lookups before they ever open a graph query.

### 5. Alert queue

- **Click:** Click `Alert queue` in the navigation to view the generated alerts.
- **Say:** Every alert here was produced by our rule-based detector running `structuring_cash`, `rapid_pass_through`, `fan_in`, `fan_out`, `cycle`, and `large_cash` over the Postgres ledger and stored back in Postgres. The queue reads live data from `/v1/alerts`.

### 6. Alert detail

- **Click:** Click an alert in the queue to open its detail view and inspect the triggered rule and supporting context.
- **Say:** The detail view gives an investigator the rule that fired and the underlying ledger context needed to triage the alert. Every alert state transition from here on is tracked for compliance review.

### 7. Escalate to a case

- **Click:** Change the alert's status to escalate it to a case, then click `Cases` in the navigation to confirm it appears there.
- **Say:** Updating an alert's status persists the change in Postgres and emits an audit event at the same time. The `Cases` page reads those escalated items directly from the same `/v1/alerts` data model rather than a separate mock store.

### 8. Audit log (hash chain + Verify)

- **Click:** Click `Audit log` in the navigation, inspect recent events (including the status change you just made), and click `Verify` to trigger `/v1/audit/verify`.
- **Say:** All security and workflow events, including alert status updates and `403` denials, are recorded in an append-only `audit_events` table where each row is SHA-256 hash-chained to the previous row and protected by a database trigger that rejects `UPDATE`, `DELETE`, and `TRUNCATE`. Clicking Verify runs `/v1/audit/verify` across the entire chain to prove no event has been altered or deleted.

### 9. Graph explorer (natural language to Cypher)

- **Click:** Click `Graph explorer` in the navigation, ask a plain-English question such as "show illicit transactions and their neighbours", submit it, and inspect the generated Cypher query and graph result.
- **Say:** The Graph explorer translates natural language into a read-only Cypher query executed against Memgraph. Today Memgraph holds the Elliptic Bitcoin transaction graph, our research benchmark for the GNN; the bank ledger moves into the graph once the Postgres-to-Memgraph sync is built.

---

## What is real vs in progress

**Real and working today:**
- Synthetic bank data generator (`src/vigilia/ml/synthetic`, version `1.1.0`) with about 8.7 million dev transactions, multiple channels and corridors, KYC data, and injected typologies (`structuring`, `rapid pass-through`, `layering/cycles`, `fan-in/fan-out`).
- Postgres 16 ledger with Alembic migrations, resumable loader, rollup tables, and `/v1/transactions` and `/v1/customers` endpoints.
- Local auth (`argon2id`, server-side HttpOnly `SameSite=Strict` sessions, 15 min idle / 12 h absolute timeouts, `analyst` and `auditor` roles, login lockout, `403` auditing) plus security headers (`CSP`, `nosniff`, `frame-ancestors none`) and auth on graph and ingest endpoints.
- Append-only SHA-256 hash-chained `audit_events` table with `UPDATE`/`DELETE`/`TRUNCATE` database trigger and `/v1/audit/verify`.
- Rule-based detector (`structuring_cash`, `rapid_pass_through`, `fan_in`, `fan_out`, `cycle`, `large_cash`) writing alerts to Postgres and feeding `/v1/alerts`, Alert queue, Alert detail, and Cases.
- Memgraph natural-language-to-Cypher Graph explorer with authenticated schema and query endpoints.
- Elliptic Bitcoin dataset retained as the GNN research benchmark.

**In progress / not done:**
- Rebuilding the GNN model deliberately
- Self-supervised learning on unlabelled data
- Postgres to Memgraph sync
- Hot/cold graph tiering
- SSO/SAML and MFA
- Cloud deployment
- Passing the leakage gate on the synthetic dataset
- Reports (SAR/CTR) and notifications pages (currently on demo data)

---

## Likely questions

**1. Why use synthetic data instead of real bank data?**
Real AML transaction data contains sensitive customer PII and is tightly restricted, and labelled laundering ground truth in production is sparse and biased toward whatever past rules caught. A controlled synthetic generator lets us test known typologies (`structuring`, `rapid pass-through`, `layering/cycles`, `fan-in/fan-out`) alongside licit look-alike behaviour at millions-of-transactions scale without exposing real customer data.

**2. Why graph ML if you already have rules like structuring and fan-in/fan-out?**
Rule-based detectors are transparent and give us an operational baseline today, which is why we ship rules such as `structuring_cash`, `rapid_pass_through`, `fan_in`, `fan_out`, `cycle`, and `large_cash`. However, laundering networks deliberately split amounts across accounts, channels, and hops to stay under per-entity thresholds, so we want graph models (and self-supervised learning on unlabelled flows) that evaluate multi-hop topology rather than isolated accounts.

**3. How does the audit log tamper evidence work?**
Every audited action writes a row to `audit_events` containing a SHA-256 hash computed over the event and the previous row's hash, forming a hash chain. At the database layer, a Postgres trigger rejects `UPDATE`, `DELETE`, and `TRUNCATE` on `audit_events`, and `/v1/audit/verify` recomputes and validates the entire chain from start to finish.

**4. What is the leakage gate, and why is it failing right now?**
Our synthetic data generator enforces two quality gates: a fidelity gate (whether distributions look realistic) and a leakage gate (making sure a non-graph tabular baseline cannot trivially solve the task). Right now, the fidelity gate passes, but a tabular model without graph features still reaches AUC `0.920` against our `0.85` limit, which means tabular cues give away too much of the label; we are fixing the generator so that graph structure is genuinely needed before trusting synthetic GNN benchmarks.

**5. What comes next on the roadmap?**
First is finishing the synthetic leakage gate and deliberately rebuilding the GNN model alongside the Elliptic Bitcoin research benchmark and self-supervised learning on unlabelled data. On the platform side, the next milestones are automated Postgres-to-Memgraph sync, hot/cold graph tiering, replacing demo data on the Reports (SAR/CTR) and notifications pages, and production hardening with SSO/SAML, MFA, and cloud deployment.
