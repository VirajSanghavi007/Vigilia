# Vigilia handoff (2026-12-04)

Viraj's request is to finish Vigilia in five parts, each in its own session:

1. Synthetic dataset (this session, about 70% done, leakage gate fails)
2. Frontend and backend integration (partly done, its session stopped)
3. Database and backend integration (not started)
4. Authentication and XSS protection (not started; local auth, RBAC and the audit trail already exist, see CLAUDE.md)
5. Cloudflare deployment (not started; the Cloudflare MCP needs authorizing via `/mcp` first)

Nothing below is committed. Ask Viraj before committing, and before merging any branch.

---

## Part 1: synthetic dataset

### Where it stands

- The generator lives in `src/vigilia/ml/synthetic/`. GENERATOR_VERSION is "1.1.0". It was never committed, so all new work is labelled "generator 1.1".
- **Uncommitted changes:**
  - `behaviour.py`, `typologies.py`, `world.py`, `generate.py`, `timeline.py`, `validate.py`
  - `docs/SYNTHETIC_DATA.md` (sections 3.1 and 3.2)
  - `.claude/launch.json`
  - New test files:
    - `tests/unit/test_synthetic_parts.py`
    - `tests/smoke/test_synthetic_generator_smoke.py`
    - `tests/integration/test_synthetic_generator_integration.py`
- **Tests:** 46 unit and smoke tests pass, and ruff is clean. Check with:
  ```
  OPENBLAS_NUM_THREADS=1 uv run --no-sync pytest -q -n 20 tests/unit/test_synthetic_parts.py tests/smoke/test_synthetic_generator_smoke.py
  ```
- **Fidelity gate:** passes.
- **Leakage gate:** fails.
  - Worst single feature: log_amount 0.684 (the limit is 0.70, so this passes).
  - Tabular model: AUC 0.920 (the limit is 0.85, so this fails).
  - Do not change the gate, its thresholds or the methodology without Viraj's approval.

### What generator 1.1 added (Viraj approved "add licit look-alikes" and "fix part 1 leakage")

**Look-alikes and stream use.** Licit look-alikes draw from `STREAM_LOOKALIKE` (6):

| Sub-stream | Used for |
|---|---|
| `(6, i, 1)` | everyday flows |
| `(6, i, 2)` | weekly cash depositors |

**Individuals** (`_individual_everyday` in `behaviour.py`):

| Flow | Who | What |
|---|---|---|
| (e) Rent from tenants | 8% | |
| (f) Support paid outside the bank | 7% | |
| (g) Family at this bank | 10% | |
| (h) Paying local firms here | 25% | |
| (l) Large cash deposits | 6% | 1-4 over two years, $2k-$14k, median $5.5k |
| (m) Personal domestic wires | 8% in, 8% out | median $12k in, $7k out |

**Corporates** (`_corporate_everyday`):

- (i) Owner draws and top-ups.
- (j) Business debit card.
- (k) People paying the business.
- 35% of cash businesses deposit weekly, with larger deposits.

**Typologies** (`typologies.py`):

- `PERSON_ACH_KEEP = 0.25`: ACH between two people mostly becomes P2P.
- `REUSE_POWER = 2.0`: `pick_alive` prefers actors that have not been used yet.
- `Scheduler.fits()`, plus re-timing in `send()`. This fixes a bug I introduced: pieces that changed rail, or that the 40-minute split window pushed outside a rail's hours, kept clock hours that licit traffic on that rail never uses.

### Experiment history (3000 customers, illicit rate 0.003)

| Run | Tabular AUC | Reweighted to the illicit channel mix |
|---|---|---|
| before 1.1 | 0.94 | |
| exp4 | 0.919 | 0.868 |
| exp5 (re-timing, large cash, wires) | 0.920 | 0.855 |

Fixing the channel mix mostly worked. The leak that remains is inside channels.

**Within-channel AUC (exp5):**

| Channel | AUC |
|---|---|
| ach | 0.983 |
| cash_deposit | 0.997 |
| wire_domestic | 0.972 |
| wire_international | 0.967 |
| p2p | 0.898 |
| cash_withdrawal | 0.822 |
| card | 0.744 |

### Latest finding (diag10, drop-one-feature inside a channel, exp5)

**Account age is a major signal.** Single-feature AUC of `dst_account_age_days` by channel:

| Channel | AUC |
|---|---|
| cash_deposit | 0.905 |
| p2p | 0.777 |
| ach | 0.764 |

It is the biggest drop-one loss in p2p. Mule and front accounts are probably much younger than licit accounts. Next step: compare account-age distributions of illicit actors with licit ones. Either make `pick_alive` draw mules from realistic ages, or give licit young accounts the same activity.

**Cash deposits.** log_amount alone gives 0.993 (structuring sits at $5.5k-$9.4k). The 6% large-cash flow added too few rows: licit cash deposits went from 12.4k to 12.7k. It needs more volume, or more cash businesses depositing in the $5k-$10k band.

**ACH.** src_type alone gives 0.835. Payments from an outside person into an operating account are 7.7% of illicit rows but only 0.9% of licit rows. Raise the licit volume of flow (k), or move more of the illicit payments from outside people to fronts onto P2P.

**Wires.** src_type and dst_type each give about 0.77. Individuals take part in 20-30% of illicit wires and very few licit ones, even after (m).

**Diagnostics.** No single drop-one loss in ACH is big (all under 0.005). Many features are redundant there, so expect to fix several at once.

### Scratchpad scripts (temporary folders; copy them somewhere durable if they are needed long term)

**Old scratchpad:** `C:/Users/Viraj/AppData/Local/Temp/claude/0ec47fe138d00ec0/b9d087e5-32cd-4cbc-88b2-f982867840b8/scratchpad/`

- Scripts:

  | Script | Purpose |
  |---|---|
  | `exp.py <out> <n> <rate>` | generates data and runs both gates |
  | `diag7.py <dir>` | stratum reweighting and within-channel AUC |
  | `diag8.py <dir> <channel-name>` | single-feature AUCs inside one channel; the channel is a string such as `cash_deposit` |
  | `mutants.py` | 21 mutants, not run yet |

- Data: `exp4/`, `exp5/`.

**New scratchpad:** `C:/Users/Viraj/AppData/Local/Temp/claude/6de0fb52b636c8c5/b9d087e5-32cd-4cbc-88b2-f982867840b8/scratchpad/`

| Script | Purpose |
|---|---|
| `diag9.py <dir> <channels...>` | src/dst type and hour crosstabs |
| `diag10.py <dir> <channels...>` | drop-one-feature HGB AUC inside each channel |

**Running them:**

- Set `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1`.
- `exp.py` uses 14 workers (22 ran out of memory).
- Use `uv run --no-sync`. Never run plain `uv sync`: it strips the shared global venv.

### Part 1 to-do

1. Get the tabular AUC to 0.85 or below:
   - fix account age;
   - add more licit cash volume in the $3k-$10k band;
   - fix ACH from outside people into operating accounts;
   - add more licit wires that involve individuals.

   Re-run `exp.py` and then `diag7.py` after each change.
2. Mutation testing (`~/.claude/scripts/mutate.py`). Add mutants for the look-alikes, everyday flows, `PERSON_ACH_KEEP`, `REUSE_POWER`, `fits` and the re-timing.
3. Dev preset run. Ask Viraj about Ultimate Performance first, then regenerate dev-7.
4. Update `docs/SYNTHETIC_DATA.md` with the final numbers and a section on everyday flows. Update `docs/ROADMAP.md`.
5. Milestone 2.

---

## Part 2: frontend and backend integration

- **Session:** [Vigilia step 2b](#local_c86fa103-0f3c-4dd6-9e38-aedd0176ee38). It stopped on the 5-hour usage limit.
- **Worktree:** `C:\Storage\Projects\Vigilia\.claude\worktrees\frontend-backend-integration-cd62db`
- **Branch:** `claude/frontend-backend-integration-cd62db`
- **Commits:** 3 (the plan, analytics read-side WIP, tests).
- **Uncommitted:** about 25 frontend files, including `analyticsApi.ts`, `LedgerMeta.tsx`, `LedgerPanels.tsx`, new tests, and edits to App, Header, Kpis and the pages.
- **To resume:** continue that session (send it a message) rather than starting a new one. Its branch is separate from `development` until it is merged, and merging needs Viraj's OK.

## Parts 3 to 5

- Each part starts in its own session, after the previous part finishes.
- For part 5, Viraj must authorize the Cloudflare MCP via `/mcp` first.

---

## Other notes

- **Global venv repair (not yet reported to Viraj):**
  - On 2026-12-04, `C:\Users\Viraj\venv` lost 89 packages whose names start with a to c (annotated_types, anyio, click, certifi, ...). The likely cause is a non-inexact `uv sync` run somewhere else.
  - Restored with:
    ```
    uv pip install --python C:/Users/Viraj/venv/Scripts/python.exe -r <new scratchpad>/missing.txt
    ```
  - `uv pip check` now reports nothing missing.
- **Project rules:**
  - Every code change needs a stated "why". Changes to the gate or methodology need Viraj's approval.
  - No em dashes. Address the user as Viraj.
