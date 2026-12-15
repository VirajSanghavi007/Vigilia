import argparse
import json
import subprocess
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import numpy as np
import pyarrow.parquet as pq
import torch

from vigilia.ml.graph.temporal import (
    FEATURE_NAMES,
    HISTORY_FEATURES,
    LOOKBACK_SECONDS,
    MAX_PREDECESSORS,
    fit_feature_scale,
    input_digest,
    read_month,
    split_months,
)
from vigilia.ml.registry import ModelMetadata, get_registry, make_version
from vigilia.ml.training.transaction_evaluation import alert_metrics, replay_rules
from vigilia.ml.training.transaction_gnn import TrainingConfig, fit_gnn, training_labels

MODEL_NAMES = ("transaction-gnn-supervised", "transaction-gnn-ssl", "transaction-xgboost", "rules")
MAX_TRANSACTIONS = 500_000


def fit_xgboost(paths, scale, labels, seed, threads):
    from xgboost import XGBClassifier

    features, targets = [], []
    previous = None
    for path in paths:
        graph = read_month(path, scale, previous)
        previous = path
        investigated = training_labels(graph, labels).numpy()
        known = investigated >= 0
        features.append(graph.features[known])
        targets.append(investigated[known])
    y = np.concatenate(targets)
    model = XGBClassifier(
        n_estimators=150, max_depth=4, learning_rate=0.1, tree_method="hist", n_jobs=threads,
        random_state=seed, scale_pos_weight=float((y == 0).sum() / (y == 1).sum()),
    )
    model.fit(np.concatenate(features), y)
    return model


def read_owners(root: Path) -> dict[int, int]:
    accounts = pq.read_table(root / "accounts.parquet", columns=["account_id", "customer_id"])
    return {row["account_id"]: row["customer_id"] for row in accounts.to_pylist() if row["customer_id"] is not None}


@torch.inference_mode()
def evaluate_split(paths, previous, scale, models, xgb, owners, truth, budget, progress):
    labels = []
    scores = {name: [] for name in MODEL_NAMES}
    for path in paths:
        graph = read_month(path, scale, previous)
        target = slice(graph.first_target, None)
        x, edges = torch.from_numpy(graph.features), torch.from_numpy(graph.predecessors)
        labels.append(np.isin(graph.transactions.tx_id.to_numpy()[target], truth))
        for name, model in zip(MODEL_NAMES[:2], models, strict=True):
            scores[name].append(model(x, edges)[target].numpy())
        scores[MODEL_NAMES[2]].append(xgb.predict_proba(graph.features[target])[:, 1])
        scores["rules"].append(replay_rules(graph.transactions, owners)[target])
        previous = path
        progress(f"scored {path.stem}")
    y = np.concatenate(labels)
    return {
        "transactions": len(y), "positives": int(y.sum()), "prevalence": float(y.mean()),
        "models": {name: alert_metrics(y, np.concatenate(value), budget, abstain=name == "rules")
                   for name, value in scores.items()},
    }


def benchmark(
    root: Path, output: Path, git_sha: str, run_id: str, config: TrainingConfig,
    *, budget: int = 100, threads: int = 2, progress: Callable[[str], None] = print,
) -> dict:
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if not 1 <= manifest["counts"]["transactions"] <= MAX_TRANSACTIONS:
        raise ValueError(f"The benchmark expects 1 to {MAX_TRANSACTIONS:,} synthetic transactions")
    if budget < 1 or threads < 1:
        raise ValueError("Alert budget and thread count must be positive")
    validation_report = root / "reports" / "validation.json"
    leakage_gate = (
        json.loads(validation_report.read_text(encoding="utf-8")).get("leakage")
        if validation_report.is_file() else None
    )
    torch.set_num_threads(threads)
    train, validation, test = split_months(root)
    snapshot = root / "labels" / f"investigated_before_{validation[0].stem}-01.parquet"
    if not snapshot.is_file():
        raise ValueError(f"Generate the required point-in-time label snapshot with --training-cutoff {validation[0].stem}-01")
    labels = pq.read_table(snapshot, columns=["tx_id", "label"]).to_pandas().set_index("tx_id", verify_integrity=True).label
    training_ids = np.concatenate([pq.read_table(path, columns=["tx_id"])[0].to_numpy() for path in train])
    if not np.isin(labels.index.to_numpy(), training_ids).all():
        raise ValueError("The investigated snapshot contains transactions outside the training period")
    del training_ids
    digest = input_digest([*train, snapshot])
    version = make_version(git_sha, run_id)
    config_digest = sha256(json.dumps({
        "config": asdict(config), "features": FEATURE_NAMES,
        "predecessors": MAX_PREDECESSORS, "lookback_seconds": LOOKBACK_SECONDS,
    }, sort_keys=True).encode()).hexdigest()[:16]
    work = output.parent / "checkpoints" / git_sha[:7] / run_id / digest / config_digest
    scale = fit_feature_scale(train)
    supervised = fit_gnn(train, scale, labels, config, work / "supervised", ssl=False, progress=progress)
    ssl = fit_gnn(train, scale, labels, config, work / "ssl", ssl=True, progress=progress)
    xgb_path = work / "xgboost.json"
    if xgb_path.exists():
        from xgboost import XGBClassifier

        xgb = XGBClassifier(n_jobs=threads)
        xgb.load_model(xgb_path)
    else:
        progress("fitting XGBoost")
        xgb = fit_xgboost(train, scale, labels, config.seed, threads)
        pending = xgb_path.with_suffix(".tmp.json")
        xgb.save_model(pending)
        pending.replace(xgb_path)

    owners = read_owners(root)
    truth = pq.read_table(root / "truth" / "labels_truth.parquet", columns=["tx_id"])[0].to_numpy()
    report = {"budget": budget, "training_data_hash": digest, "dataset": root.name, "generator": {
        "version": manifest["generator_version"], "seed": manifest["seed"], "config": manifest["config"],
    }, "training_labels": {"positive": int(labels.eq(1).sum()), "total": len(labels)}, "features": FEATURE_NAMES,
        "leakage_gate": leakage_gate, "splits": {}, "versions": {}}
    for name, paths, previous in (("validation", validation, train[-1]), ("test", test, validation[-1])):
        report["splits"][name] = evaluate_split(paths, previous, scale, (supervised, ssl), xgb, owners, truth, budget, progress)
    registry = get_registry()
    feature_schema = {
        "columns": FEATURE_NAMES, "amount_mean": scale.amount_mean, "amount_std": scale.amount_std,
        "history_mean": dict(zip(HISTORY_FEATURES, scale.history_mean.tolist(), strict=True)),
        "history_std": dict(zip(HISTORY_FEATURES, scale.history_std.tolist(), strict=True)),
        "predecessors": MAX_PREDECESSORS, "lookback_seconds": LOOKBACK_SECONDS,
    }
    periods = {name: [paths[0].stem, paths[-1].stem] for name, paths in
               (("train", train), ("validation", validation), ("test", test))}
    report["periods"] = periods
    for name, model in zip(MODEL_NAMES[:3], (supervised, ssl, xgb), strict=True):
        weights = xgb_path
        if name != MODEL_NAMES[2]:
            weights = work / f"{name}.pt"
            torch.save(model.state_dict(), weights)
        metadata = ModelMetadata(
            git_sha, run_id, datetime.now(UTC).isoformat(),
            metrics={f"{split}_{key}": value for split, results in report["splits"].items()
                     for key, value in results["models"][name].items()},
            training_data_hash=digest, feature_schema=feature_schema,
            extra={"format": "xgboost-json" if name == MODEL_NAMES[2] else "torch-state-dict",
                   "config": asdict(config), "alert_budget": budget, "periods": periods,
                   "generator": report["generator"], "training_labels": report["training_labels"]},
        )
        report["versions"][name] = registry.register(name, version, str(weights), metadata).version
    pending = output.with_suffix(output.suffix + ".tmp")
    pending.write_text(json.dumps(report, indent=2), encoding="utf-8")
    pending.replace(output)
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Benchmark causal transaction GNNs on synthetic bank data")
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--run-id", default=None, help="Reuse an ID to resume the same training run")
    parser.add_argument("--threads", type=int, default=2)
    args = parser.parse_args(argv)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    benchmark(args.dataset, args.output, sha, args.run_id or uuid4().hex[:12], TrainingConfig(),
              threads=args.threads, progress=lambda message: print(message, flush=True))


if __name__ == "__main__":
    main()
