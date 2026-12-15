# Synthetic bank-transaction data: design (draft for review)

Status: **implemented, milestone 1 (generator 1.3.0).** With generator 1.2.0, both gates passed on `dev` seed 7. Tabular AUC was 0.796 against a 0.85 limit, the worst single attribute (`dst_type`) scored 0.672 against a 0.70 limit, and fidelity was 1.000. The static graph-degree baseline reached AUC 0.948. Decided 2026-11-03 (ROADMAP step 14.0.1): Vigilia generates its own realistic synthetic bank data instead of using AMLworld or building the product on Elliptic. Elliptic stays the research benchmark for the GNN.

Generator 1.3.0 fixes front-loaded fraud. The pattern builders reserved up to 150 days before the calendar ended, even when the actual sequence was much shorter. The generator now places completed patterns across the simulation, fitting the longest first and balancing monthly starts and transaction counts. It moves each sequence by whole weeks within the main actors' account lifetimes and the channels' settlement calendars. The move preserves every pattern's transactions, amounts, channels, hours and time between transfers. Label simulation still runs on the resulting chronological ledger, and the leakage-gate procedure and thresholds stay the same.

Not to be confused with `scripts/generate_synthetic_stream.py`, which samples Elliptic's anonymous 165-feature space to load-test ingestion. That stays as is; it has no customers, amounts or typologies.

## 1. What "good" means here

The data is only useful if a model trained on it learns laundering behaviour, not generator artefacts. So the bar is:

1. **Coherent world, not independent rows.** Every transaction is made by a simulated customer with a profile, so amounts, channels, counterparties and timing are consistent with who that customer is.
2. **Laundering hidden inside normal behaviour.** Launderers are ordinary customers most of the time; the illicit activity is injected into the same world and graph, not generated as a separate population.
3. **No shortcut features.** Nothing the model can see may separate illicit from licit by itself unless real laundering also shows it: round amounts, a channel, a country, an account age, an ID range, a time-of-day pattern. Checked automatically (section 6).
4. **Hard negatives.** Legitimate activity that looks suspicious on purpose: payroll and merchant fan-in, treasury sweeps between a company's own accounts (cycles), seasonal businesses with bursts, remittance-heavy customers on high-risk corridors, cash-intensive small businesses.
5. **Realistic label situation.** Elliptic-like: most transactions unlabelled; labels come from "investigated" cases, with configurable label noise and delay, so the self-supervised work in step 8 stays meaningful.
6. **Every parameter documented.** Each distribution parameter has a comment citing where it came from (public payment statistics, regulatory thresholds, typology guidance such as FATF / FinCEN advisories) or saying plainly that it is an assumption.
7. **Reproducible.** Same config + seed gives the same dataset, byte for byte, regardless of worker count.

## 2. The world

A US-based bank (USD reporting currency, FinCEN thresholds: CTR at $10,000 cash, so structuring sits just under it) with international corridors. That matches the frontend (SAR/CTR, USD, SWIFT corridors).

| Entity | Key attributes |
|---|---|
| Customer | type (Individual / Corporate / MSB), country, business unit (Retail / Corporate / Payments & remittance), industry (corporates), income or turnover band, onboarding date, KYC status and review dates, risk tier |
| Account | owner customer, type (checking / savings / business / correspondent), opened date, currency, home bank (ours vs. external) |
| Counterparty | external accounts at other banks, with country; customers' suppliers, employers, landlords, family abroad |
| Transaction | id, timestamp (UTC), from account, to account, amount, currency, channel (card, ACH, wire domestic, SWIFT, cash deposit, cash withdrawal, check, internal transfer), payment reference, corridor |

The graph (for Memgraph and the GNN) is `(:Customer)-[:OWNS]->(:Account)-[:TX {id, ts, amount, channel, ...}]->(:Account)`, a directed multigraph. The Elliptic-style transaction-as-node view is derived from it (section 8, decision 2).

## 3. Normal behaviour

Agent-based, one behaviour profile per customer segment, simulated day by day:

- **Individuals:** salary in (monthly / biweekly), rent or mortgage, utilities, card spend (many small, lognormal), occasional transfers to family (some cross-border remittances), cash withdrawals, rare large purchases.
- **Corporates:** supplier and client networks with heavy-tailed degree (a few hubs, many small firms), invoices with net-30/60 timing, payroll fan-out, tax payments, intra-group transfers, seasonality by industry.
- **MSBs:** high-volume remittance in and out on specific corridors, cash-heavy.
- **Time:** daily and weekly cycles, payday spikes, month and quarter ends, holidays; behaviour drifts slowly over months (income growth, new counterparties, churn) so there is real temporal drift.
- **Amounts:** per segment and per transaction purpose, lognormal or mixture distributions, with realistic rounding habits for *both* licit and illicit (people pay rent in round numbers too).

### 3.1 Licit look-alikes (generator 1.1)

The first leakage runs showed laundering rows stood out less by amount than by *who* and *how*: bursts of payments from many outside people into one personal account, money paid on within a day or two, ACH and wire hops between the bank's own customers, inbound wires, and $3k-$10k cash deposits by individuals were all rare in licit traffic. Honest customers produce every one of those shapes, so the generator now adds the honest versions (`behaviour._individual_lookalikes`, `behaviour._corporate_lookalikes`, own random stream so the older behaviours keep their draws). Rates are assumptions:

| Look-alike | Real activity it stands for | Shape it covers |
|---|---|---|
| Collect and pay on (5% of individuals, 12% of accounts opened in the window) | lease holder collecting roommates' rent, trip organiser, family pooling money | fan-in / fan-out collection |
| Larger transfers to fellow customers (25% of individuals, ~2 in two years, median $2.5k) | family loans and gifts, private car sale, local contractor | person-to-person and person-to-company layering hops |
| Inbound wires (15% of individuals, median $4k; 40% paid on within days) and wires from family abroad (40% of remitters) | house-sale proceeds, inheritance, settlements | the wire that starts a layering chain |
| Large cash deposits (4% of individuals, median $4.5k, uncapped) | car sold for cash, cash kept at home, cash-paid side work | structuring placements |
| Intermediary companies (~10% of corporates, more if cash-intensive or high-risk rated) | property managers, staffing agencies, escrow / title and travel agents | front companies in pass-through and layering |

### 3.2 Launderers' camouflage (generator 1.1)

Launderers keep each payment the size the rail normally carries: a payment more than 2.5 times the rail's typical piece (P2P $300, ACH $1.5k, domestic wire $6k, international wire $2.5k) is split into up to 10 pieces sent within 40 minutes (`typologies.PatternFactory.pieces` / `send`). Pattern sizes scale with the actor's own income or revenue. Layering exits leave half by international wire and half by ACH to a domestic business, not always abroad.

### 3.3 Everyday counterparty and rail coverage (generator 1.2)

Diagnosing generator 1.1.0 on `dev` (seed 7: tabular OOF AUC 0.887, worst single feature `log_amount` 0.692, top permutation importances `dst_type` 0.114, `src_type` 0.107, `log_amount` 0.107, `channel` 0.067) showed two main leakage sources:

1. Honest customers rarely used several common routes that laundering patterns hit (`checking -> business` ACH and international wires, `checking -> person` ACH and domestic wires, `checking <-> checking` domestic wires, `operating -> checking` domestic wires, and `operating -> cash` withdrawals), and licit `$3k-$9.9k` cash deposits were too sparse relative to structuring.
2. Pattern transactions leaked through generator artefacts: `send()` flipped `ach -> p2p` after timestamps and `"invoice"` rounding were already drawn (creating 6 AM P2P batch hours and decimal P2P amounts), `Scheduler.on_day` piled weekend draws onto Monday (`dow=0` was 24.7% of illicit vs 15.6% of licit), corporate fronts used consumer P2P and wired internationally to random outside individuals, small actor pools (3% mules, 5% fronts) let the model memorise front industries and ages across folds, and `PIECE` medians sat near licit upper quartiles rather than rail medians.

Generator 1.2 adds honest traffic on those missing routes in `behaviour._individual_everyday_ext` and `behaviour._corporate_everyday_ext` using a separate random stream `(STREAM_LOOKALIKE, i, 3)` so earlier draws are preserved. Every rate below is an assumption:

| Everyday / look-alike behaviour | Rate and size (assumption) | Reason it belongs in normal traffic |
|---|---|---|
| Individuals paying domestic businesses by ACH | 45% of individuals, 0.8-2.2/month, median $200 (sigma 0.9) | Routine bill-pay and eCheck payments (insurance, medical, tuition, HOA, local services) |
| Individuals paying outside people by ACH | 15% of individuals, 0.5-1.5/month, median $400 (sigma 0.8) | Rent to private landlords, contractors, nannies, family support paid by ACH |
| Individuals sending domestic wires to fellow customers and outside people | 10% each, 1-3 over 24 months, median $3.5k internal / $3.2k external (sigma 0.8) | Shared down payments, family transfers, private vehicle purchases |
| Individuals sending domestic wires to domestic businesses | 8%, 1-2 over 24 months, median $5k (sigma 0.9) | Escrow, contractors, tuition, major purchases |
| Individuals sending international wires to foreign businesses | 6%, 1-2 over 24 months, median $2.2k (sigma 0.8) | Foreign tuition, travel/tours, overseas professionals and purchases |
| Individuals making mid-to-large cash deposits | 5% at 1-2/month (median $3.5k, $500-$13k) plus 10% at 1-4 over 24 months (median $5.5k, $2k-$14k) | Cash-paid tradespeople, landlords, market vendors, private cash sales, savings kept at home |
| Individuals receiving mid-size P2P | 25%, 1.5-3.0/month, median $150 (sigma 0.85) | Reimbursements, shared travel/rent, marketplace sales |
| Cash-intensive corporates batching weekly cash deposits | 35% of cash-intensive firms, 2.0-4.5/month, median clip(8% rev, $2k-$12k) (sigma 0.5) | Small shops taking cash to the branch twice a week instead of daily |
| Corporates paying individuals by domestic wire or ACH | 15% at 1-4 wires over 24 months (median $4.5k); 20% at 1-2.5/month ACH (median $1.2k) | Owner distributions, bonuses, 1099 contractor payouts |
| Cash-intensive corporates withdrawing teller/ATM cash | 25% of cash-intensive firms, 2/month, median $160 | Register change funds and petty cash |

### 3.4 Rail and schedule alignment in typologies (generator 1.2)

- **Larger actor pools (`typologies.PatternFactory.__init__`):** mules raised from 3% to 8% of individuals and front companies from 5% to 15% of corporates (assumptions) so individual actors are not reused heavily across folds and memorized by industry or account age.
- **Rail-consistent counterparties and channels (`PatternFactory.resolve_channel`, `foreign_dest`, `outside_source`):** B2B transfers do not use consumer P2P; external business <-> person transfers use ACH rather than P2P; corporate-to-person P2P is reduced (70% moved to ACH); corporate front `pass_through` inflows/outflows go predominantly to businesses (70% business vs 30% person) and corporate `wire_international` exits go to foreign businesses; individual `wire_international` exits go 75% to foreign persons and 25% to foreign businesses; `wire_domestic` between an external person and an internal corporate moves to ACH; `layering` chains starting at an individual enter via ACH from a domestic business. All are assumptions reflecting how real banks and front companies use payment rails.
- **Channel resolved before rounding and scheduling (`Scheduler.pick_day`, `Scheduler.same_day_after`, `PatternFactory.send`):** patterns pick random initiation days from `allowed_days(ch)` instead of rolling weekend draws onto Monday, and `send()` resamples time-of-day on the target rail when a piece changes rail.
- **Rail-median splitting and typology sizing:** `PIECE` medians aligned near licit rail medians (P2P $180, ACH $850, domestic wire $3,000, international wire $900; `SPLIT_TRIGGER = 2.0`, `PERSON_ACH_KEEP = 0.20`); `structuring` deposits span 4-10 deposits of $3,000-$9,850 (`beta(1.1, 1.6)`, median ~$5.9k, always >= $10k total and < $10k each) exiting 60% ACH / 20% P2P / 12% domestic wire / 8% international wire; `pass_through` scales to 20% of monthly flow per cycle (72% ACH / 20% P2P / 8% domestic wire in; 58% ACH / 18% P2P / 12% domestic wire / 12% international wire out); `layering` scales to 18% of bottleneck monthly flow; `fan_in_out` collects 6-20 senders at median $140 and exits 42% card (median $30), 42% transfers, 16% ATM cash (median $110) for individuals (35% card / 55% transfers / 10% cash for corporates).

Before/after leakage gate on `dev` (seed 7, 400k licit subsample + all illicit, 3 pattern-grouped folds):

| Metric | Generator 1.1.0 | Generator 1.2.0 | Gate limit |
|---|---|---|---|
| Tabular GBDT OOF AUC | 0.887 (0.920 prior baseline) | 0.796 | <= 0.85 |
| Worst single attribute AUC | 0.692 (`log_amount`) | 0.672 (`dst_type`) | <= 0.70 |
| `src_type` / `dst_type` / `channel` / `log_amount` | 0.679 / 0.676 / 0.669 / 0.692 | 0.653 / 0.672 / 0.645 / 0.625 | <= 0.70 |
| Typology fidelity min pass share | 1.000 | 1.000 | >= 0.95 |
| Tabular + static account degree AUC | - | 0.948 | (graph signal check) |

Generator 1.2.0 across seeds (2026-12-15):

| Preset | Seed | Transactions | Worst single attribute AUC | Tabular AUC | Gate |
|---|---|---|---|---|---|
| `dev` | 7 | about 10.2M | 0.672 (`dst_type`) | 0.796 | passed |
| `dev` | 11 | 10,215,237 | 0.666 (`dst_type`) | 0.816 | passed |
| `dev` | 23 | 10,351,537 | 0.662 (`dst_type`) | 0.806 | passed |
| `gnn-dev` | 7 | 168,742 | 0.727 (`src_type`) | 0.805 | failed |
| `gnn-dev` | 11 | about 169k | 0.667 (`src_account_age_days`) | 0.848 | passed |
| `gnn-dev` | 23 | about 169k | 0.669 (`dst_type`) | 0.860 | failed |

The `gnn-dev` rows above are the old preset (300 customers, 1% illicit). It
was retuned on 2026-12-15 after a sweep over five seeds (7, 11, 23, 31, 47):

| Customers | Illicit rate | Seeds passing |
|---|---|---|
| 600 | 1% | 3 of 5 |
| 800 | 1% | 2 of 5 |
| 800 | 0.3% | 4 of 5 |
| 800 | 0.5% | 5 of 5 (chosen) |

With 800 customers and 0.5%, seed 7 gives 427,243 transactions (2,176
illicit), worst single attribute 0.643 and tabular 0.666; the tightest seed
is 11 at 0.695 on `dst_type`, still under the 0.70 limit.

## 4. Injected typologies (each labelled with typology and pattern-instance id)

Matching the frontend's typology list:

| Typology | Mechanism |
|---|---|
| Structuring / smurfing | repeated cash deposits under $10k, across days and branches, possibly several people into one account |
| Rapid movement of funds (pass-through) | money in, out within hours, little balance retained |
| Layering / circular flows | multi-hop chains and cycles across accounts and jurisdictions, back to origin |
| Fan-in / fan-out (money mules) | many accounts funnel into one, or one spreads to many, then consolidate |
| High-risk jurisdiction | flows routed through elevated-risk corridors without business rationale |
| Dormant account activity | 180+ days quiet, then sudden large outflows |
| Unusual cash activity | cash volume inconsistent with the customer's profile |
| Trade-based laundering | invoice payments whose amounts don't match the supplier relationship's history |
| Unusual remittance activity | new corridors or beneficiary concentration for an MSB or individual |
| Sanctions proximity | payments to counterparties linked to a (synthetic) watchlist entity |

Each pattern has randomised size, duration, hop count, amount split and camouflage (how much normal activity the launderers keep doing). Overall illicit rate configurable (default 0.1% of transactions, section 8).

## 5. Outputs

- **Parquet shards** (customers, accounts, counterparties, transactions, labels, pattern instances), append-only per chunk so a killed run resumes (global rule: checkpoint/resume, progress + ETA).
- **Loaders:** Postgres event log (step 4) and Memgraph (extending the existing loader pattern).
- **Ground truth kept separate** from what the model and the app see: the full pattern labels for evaluation; a partial, noisy "investigated" label set for training.
- **Sizes:** `dev` (~10k customers, seconds), `medium` (~1M customers), and a streaming mode for the ~1B-edge benchmark in step 11.

## 6. Validation (part of the deliverable, not an afterthought)

1. **Leakage check:** train simple baselines (per-transaction tabular model, single-feature models) on the generated data. Any single raw attribute giving near-perfect separation, or a tabular baseline near AUC 1.0, fails the build. The point is that graph structure should matter, as in real AML.
2. **Distribution report:** amounts, degree distribution, inter-arrival times, channel mix, cross-border share, per segment, rendered to a report, compared against the cited public statistics.
3. **Typology fidelity:** each injected pattern instance is recoverable by its defining rule (e.g. structuring instances really are sub-threshold cash) and the rule-based detector (step 6) finds a plausible but imperfect share of them.
4. **Determinism:** two runs with the same seed and different worker counts produce identical files.

## 7. Where the code goes (proposal)

- `src/vigilia/ml/synthetic/`: world config, entity generation, behaviour profiles, typology injectors, writers. In `ml/` because it produces training and evaluation data; no framework imports, so it is testable in isolation.
- `scripts/generate_bank_data.py`: thin CLI (size preset, seed, output dir, workers).
- New dependency: **pyarrow** for Parquet (pandas is already a dependency; pyarrow would be added to `pyproject.toml` + `uv.lock`).
- Parallelism: customers are partitioned into shards generated by a `Pool` with per-shard seeds derived from the master seed; cross-shard flows (counterparties, laundering rings spanning shards) are planned first, in the main process, so shards stay independent.

## 8. Decisions (agreed 2026-11-03)

1. **Jurisdiction: US bank** with international corridors. USD, FinCEN SAR/CTR, $10,000 CTR cash threshold.
2. **Graph shape: transactions are edges** in a directed account multigraph (the canonical form). An Elliptic-style transaction-as-node view is *derived* from it (line-graph style: transaction A links to transaction B when A's receiving account later sends B), so the existing GNN code still runs on this data.
3. **Labels:** default illicit rate **0.1% of transactions** (configurable; also to be tested at 0.05% and 0.5%). Two label views:
   - **ground truth**: every transaction's true class, typology and pattern-instance id; evaluation only, never a training input;
   - **investigated labels**: ~20-25% of transactions labelled, chosen with an alert-driven bias (customers that a simple rule would flag are far more likely to be investigated), only part of the illicit patterns discovered, and 2-5% label noise. Training uses only this view.
4. **Milestone 1:** `dev` size (~10k customers), individuals + corporates, 4 typologies (structuring, rapid pass-through, layering / cycles, fan-in / fan-out), Parquet output, leakage check and distribution report, plus unit / smoke / integration tests. MSBs, the other 6 typologies, Postgres / Memgraph loaders and the large-scale streaming mode come after milestone 1's leakage check passes.
5. **Leakage gate (agreed 2026-11-04), "stricter":** the build fails if any single raw attribute reaches out-of-fold AUC above **0.70**, or a per-transaction tabular gradient-boosted model with no graph features reaches AUC above **0.85**. Illicit rows are grouped by pattern across folds, so a model cannot memorise one pattern's amounts and score them again.
6. **Simulated span (agreed 2026-11-04): 24 months**, starting 2024-01-01: two full years for seasonality, drift and a temporal train / validation / test split.
7. **pyarrow (agreed 2026-11-04)** goes in core dependencies, since Parquet output is part of the data contract, not an optional extra.
