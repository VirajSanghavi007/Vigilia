# Temporal transaction GNN and masked-feature pretraining

## Graph and temporal split

Each transfer in the synthetic bank ledger is a node. A directed edge joins a previous transfer to a current transfer when the previous recipient is the current sender. Use up to eight most recent predecessors from the preceding seven days. Exclude same-second transfers because their order is unknown. For simultaneous eligible predecessors, break ties by transaction ID. Neither transaction nor account IDs are model features.

Node inputs are standardized log dollar amount, one-hot payment channel and fixed cyclic UTC hour and weekday features. Fit amount scaling on the training months. Each scoring graph contains one target month and up to 14 preceding days of context, enough for two message-passing layers. Graphs use strictly forward edges, and normalization is per node, so processing an entire month together cannot change a node's result based on later transactions.

Split monthly files in chronological order, with the first 60% for training, the next 20% for validation and the remainder for test, rounding boundaries down. Generate an investigated-label snapshot from the transaction prefix ending immediately before validation. The generator's standard investigated labels use investigations across the entire dataset and can leak future information back into training. The snapshot simulates investigations using prefix events and still inherits synthetic discovery, noise and selection bias. The training pipeline uses this snapshot for both supervised labels and the definition of unlabelled nodes. Synthetic ground truth is read for evaluation after fitting.

## Model and pretraining

Use a two-layer directed mean-aggregation network with separate self and predecessor transforms, per-node layer normalization and a binary scoring head. The SSL experiment masks the amount and channel inputs of randomly selected unlabelled training nodes and predicts standardized amount and channel from the remaining time and graph context. An explicit mask indicator distinguishes corrupted values. Fit a freshly initialized head and fine-tune the encoder on investigated training rows using class-weighted binary cross-entropy. Train the supervised-only GNN with the same architecture, initial seed and labelled data to isolate the contribution of pretraining.

## Evaluation

Use fixed training settings and report validation and test results against synthetic ground truth on every transaction in each period. Compare to XGBoost trained on the same investigated labels and transaction features, and the existing domain rules replayed chronologically. Assign rule findings to the triggering transaction, with the maximum score across rules and zero for no finding. Retrospective assignment to earlier evidence transactions would use future information.

Report PR-AUC as average precision, ROC-AUC, and recall at a maximum of 100 transactions per split, with deterministic chronological tie-breaking. A split with one class has a null ROC-AUC. A split with zero positives also has null PR-AUC and recall. The rule baseline abstains on zero scores, so it can use fewer than 100 slots. Include prevalence as the no-skill average precision reference. Use the held-out test as a single check of the fixed configuration. Accounts and activity patterns can span time boundaries, as they would in a rolling deployment. Registry artifacts capture the Git revision, the inputs used for training and the feature schema. Use the leakage-gate result to qualify conclusions about real-world performance.

## Reproduction and results

Run from the worktree root using PowerShell and an environment with the existing ML extra and XGBoost from the research environment. The `gnn-dev` preset simulates 800 customers over 12 months with a 0.5% illicit rate. With generator 1.2.0, this preset passed the leakage gate on seeds 7, 11, 23, 31 and 47. The benchmark accepts synthetic datasets with 1 to 500,000 transactions. These commands use CPU Torch, eight epochs per phase and hidden width 24.

The generator partitions by UTC month, so late local transactions at the end of December create a January 2025 file. The training prefix runs through July 2024, validation starts August 1, and the test window starts November 1.

```powershell
$env:PYTHONPATH = 'src'
& C:/Users/Viraj/venv/Scripts/python.exe scripts/generate_bank_data.py --preset gnn-dev --seed 7 --out data/synthetic/gnn-timing-7 --workers 4 --training-cutoff 2024-08-01
& C:/Users/Viraj/venv/Scripts/python.exe -m vigilia.ml.training.benchmark_gnn data/synthetic/gnn-timing-7 --output data/gnn/timing-7.json --run-id timing-7 --threads 4
```

A generator exit code of 2 means it wrote the dataset and a failing validation report. The benchmark still runs and copies the leakage section of `reports/validation.json` into `leakage_gate` in its results JSON. The field is `null` when the report is absent or the gate was skipped. Repeating the same benchmark command resumes completed training epochs.

### Generator 1.3.0 results

Each model cell uses PR-AUC / ROC-AUC / recall at 100. Record the split's positive count and prevalence alongside the scores.

| Seed | Split | Positives | Prevalence | Supervised GNN | Masked-pretrained GNN | XGBoost | Domain rules |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 7 | validation | 452 | 0.0041 | 0.0066 / 0.651 / 0.000 | 0.0055 / 0.586 / 0.000 | 0.0118 / 0.556 / 0.029 | 0.0060 / 0.578 / 0.000 |
| 7 | test | 371 | 0.0051 | 0.0086 / 0.656 / 0.000 | 0.0067 / 0.593 / 0.000 | 0.0117 / 0.658 / 0.013 | 0.0091 / 0.591 / 0.000 |
| 11 | validation | 526 | 0.0048 | 0.0097 / 0.538 / 0.015 | 0.0077 / 0.522 / 0.000 | 0.0073 / 0.553 / 0.004 | 0.0079 / 0.573 / 0.000 |
| 11 | test | 396 | 0.0054 | 0.0060 / 0.494 / 0.000 | 0.0094 / 0.465 / 0.018 | 0.0066 / 0.508 / 0.003 | 0.0066 / 0.537 / 0.000 |
| 23 | validation | 498 | 0.0046 | 0.0083 / 0.556 / 0.006 | 0.0076 / 0.540 / 0.010 | 0.0064 / 0.532 / 0.000 | 0.0086 / 0.585 / 0.002 |
| 23 | test | 364 | 0.0050 | 0.0079 / 0.454 / 0.011 | 0.0065 / 0.483 / 0.000 | 0.0058 / 0.489 / 0.000 | 0.0086 / 0.590 / 0.000 |

Reading (2026-12-15): with fraud now spread across the year, each test window holds 364 to 396 positives, so these numbers are no longer noise from a starved window. They are still close to random: ROC-AUC 0.45 to 0.66 for every model, and no model wins on every seed (XGBoost and the supervised GNN lead on seed 7, the rules on seeds 11 and 23). Masked pretraining does not beat the supervised GNN consistently. The training snapshot has only 247 to 647 labelled positives, because labels come from simulated investigations before the cutoff (22% labelled share, 60% discovery, 3% noise); that is the most likely limit, followed by model size (eight epochs, width 24, CPU).

### Elliptic check (2026-12-15)

To separate a model bug from a data problem, the same TransactionGNN and training code ran on Elliptic (`benchmark_elliptic.py`, standard split, test steps 35-49): supervised ROC-AUC 0.893, PR-AUC 0.638, F1 0.557; masked-pretrained 0.869 / 0.593 / 0.534. That is in line with this repo's earlier GNNs (docs/elliptic_benchmark/BENCHMARK.md), so the model and training loop can learn. The near-random synthetic scores therefore come from what the model is given there: only amount, hour, weekday and channel per transaction, mean aggregation that cannot count neighbours, and at most eight earlier incoming transfers with no outgoing history, so fan-in and fan-out patterns are invisible to it. Next step: add causal per-account counts of distinct senders and recipients over the trailing seven days (and similar velocity features) before truncating neighbours.

### Generator 1.2.0 results

Historical results with the retuned preset (2026-12-15, CPU, eight epochs per phase, hidden width 24). Model cells use PR-AUC / recall at 100.

| Seed | Split (positives, prevalence) | Supervised GNN | Masked-pretrained GNN | XGBoost | Domain rules |
| --- | --- | --- | --- | --- | --- |
| 7 | validation (344, 0.0031) | 0.0116 / 0.006 | 0.0079 / 0.000 | 0.0110 / 0.012 | 0.0087 / 0.000 |
| 7 | test (95, 0.0013) | 0.0012 / 0.000 | 0.0016 / 0.000 | 0.0021 / 0.000 | 0.0045 / 0.000 |
| 11 | validation (243, 0.0022) | 0.0033 / 0.004 | 0.0030 / 0.000 | 0.0051 / 0.012 | 0.0059 / 0.000 |
| 11 | test (6, 0.0001) | 0.0002 / 0.000 | 0.0001 / 0.000 | 0.0001 / 0.000 | 0.0003 / 0.000 |
| 23 | validation (636, 0.0059) | 0.0081 / 0.005 | 0.0067 / 0.002 | 0.0081 / 0.000 | 0.0096 / 0.002 |
| 23 | test (107, 0.0015) | 0.0022 / 0.000 | 0.0032 / 0.000 | 0.0018 / 0.000 | 0.0044 / 0.019 |

Cells are PR-AUC / recall at 100. Reading: once attribute leakage is removed, no model separates illicit transactions well on this bounded world. Every PR-AUC is within about 1x to 4x of prevalence, the rules are best on most test splits, and masked pretraining gives no consistent gain over the supervised GNN. Seed 11's test window holds only 6 positives and should not be read at all. The full `dev` preset showed a strong static graph signal (tabular plus account degree AUC 0.948), so the open question is why the transaction GNN does not pick up that signal at this scale: candidates are too few labelled positives in training (403 to 1,261 after the 22% labelled share and 3% label noise), eight epochs, and evaluation windows with very few positives. This is a model result, not a pipeline failure, and is the next research step.
