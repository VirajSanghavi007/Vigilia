import argparse
import json
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from time import monotonic
from uuid import uuid4

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import average_precision_score, f1_score, precision_recall_curve, roc_auc_score
from torch import Tensor, nn

from vigilia.ml.graph.temporal import MAX_PREDECESSORS, input_digest
from vigilia.ml.models.transaction_gnn import TransactionGNN
from vigilia.ml.training.transaction_gnn import TrainingConfig, masked_loss, supervised_loss

DATA_DIR = Path("C:/Storage/Projects/Vigilia/data/elliptic_bitcoin_dataset")
INPUT_FILES = ("elliptic_txs_features.csv", "elliptic_txs_classes.csv", "elliptic_txs_edgelist.csv")
FEATURE_COUNT = 165
PERIODS = {"train": (1, 29), "validation": (30, 34), "test": (35, 49),
           "test_35_42": (35, 42), "test_43_49": (43, 49)}


@dataclass(frozen=True)
class EllipticGraph:
    features: np.ndarray
    steps: np.ndarray
    labels: np.ndarray
    predecessors: np.ndarray


@dataclass(frozen=True)
class Batch:
    features: Tensor
    predecessors: Tensor
    labels: Tensor
    targets: Tensor


def causal_neighbors(ids: pd.Index, steps: np.ndarray, edges: pd.DataFrame) -> np.ndarray:
    left = ids.get_indexer(edges["txId1"])
    right = ids.get_indexer(edges["txId2"])
    if (left < 0).any() or (right < 0).any():
        raise ValueError("Elliptic edge references a transaction absent from the feature file")
    pairs = np.unique(np.column_stack([np.r_[left, right], np.r_[right, left]]), axis=0)
    node, neighbor = pairs.T
    keep = (node != neighbor) & (steps[neighbor] <= steps[node])
    node, neighbor = node[keep], neighbor[keep]
    order = np.lexsort((ids.to_numpy()[neighbor], -steps[neighbor], node))
    node, neighbor = node[order], neighbor[order]
    starts = np.searchsorted(node, node)
    slot = np.arange(len(node)) - starts
    keep = slot < MAX_PREDECESSORS
    predecessors = np.zeros((len(ids), MAX_PREDECESSORS), dtype=np.int64)
    predecessors[node[keep], slot[keep]] = neighbor[keep] + 1
    return predecessors


def read_elliptic(data_dir: Path) -> EllipticGraph:
    features_path, classes_path, edges_path = (data_dir / name for name in INPUT_FILES)
    dtypes = {0: np.int64, 1: np.int64, **dict.fromkeys(range(2, 2 + FEATURE_COUNT), np.float32)}
    frame = pd.read_csv(features_path, header=None, dtype=dtypes).set_index(0, verify_integrity=True)
    steps = frame.pop(1).to_numpy()
    features = frame.to_numpy(dtype=np.float32, copy=True)
    first, last = PERIODS["train"]
    training = (steps >= first) & (steps <= last)
    if features.shape[1] != FEATURE_COUNT or not np.isfinite(features).all() or not training.any():
        raise ValueError("Expected 165 finite features per transaction and nonempty training steps")
    train_features = features[training]
    mean = train_features.mean(axis=0, dtype=np.float64)
    std = train_features.std(axis=0, dtype=np.float64)
    features -= mean
    features /= np.where(std > 0, std, 1)
    classes = pd.read_csv(classes_path, dtype={"class": str}).set_index("txId", verify_integrity=True)
    labels = classes["class"].map({"1": 1, "2": 0, "unknown": -1})
    if labels.isna().any():
        raise ValueError("Elliptic classes must be 1, 2, or unknown")
    labels = labels.reindex(frame.index, fill_value=-1).to_numpy(dtype=np.int64)
    edges = pd.read_csv(edges_path)
    return EllipticGraph(features, steps, labels, causal_neighbors(frame.index, steps, edges))


def step_batch(graph: EllipticGraph, step: int, device: torch.device) -> Batch:
    targets = np.flatnonzero(graph.steps == step) + 1
    context = targets
    for _ in range(2):
        neighbors = graph.predecessors[context - 1].ravel()
        context = np.union1d(context, neighbors[neighbors != 0])
    local = np.zeros(len(graph.steps) + 1, dtype=np.int64)
    local[context] = np.arange(1, len(context) + 1)
    rows = context - 1
    is_target = graph.steps[rows] == step
    return Batch(
        torch.as_tensor(graph.features[rows], device=device),
        torch.as_tensor(local[graph.predecessors[rows]], device=device),
        torch.as_tensor(np.where(is_target, graph.labels[rows], -1), device=device),
        torch.as_tensor(is_target, device=device),
    )


@torch.inference_mode()
def score(model: TransactionGNN, batches: list[Batch]) -> tuple[np.ndarray, np.ndarray]:
    if not batches:
        return np.empty(0, dtype=np.int64), np.empty(0, dtype=np.float32)
    model.eval()
    truth, logits = [], []
    for batch in batches:
        labelled = batch.labels.ge(0)
        truth.append(batch.labels[labelled].cpu().numpy())
        logits.append(model(batch.features, batch.predecessors)[labelled].cpu().numpy())
    return np.concatenate(truth), np.concatenate(logits)


def choose_threshold(truth: np.ndarray, logits: np.ndarray) -> float:
    precision, recall, thresholds = precision_recall_curve(truth, logits, drop_intermediate=False)
    total = precision[:-1] + recall[:-1]
    f1 = np.divide(2 * precision[:-1] * recall[:-1], total, out=np.zeros_like(total), where=total > 0)
    return float(thresholds[len(f1) - 1 - np.argmax(f1[::-1])])


def metrics(truth: np.ndarray, logits: np.ndarray, threshold: float) -> dict:
    positives = int(truth.sum())
    return {
        "labelled": len(truth),
        "illicit": positives,
        "roc_auc": float(roc_auc_score(truth, logits)) if 0 < positives < len(truth) else None,
        "pr_auc": float(average_precision_score(truth, logits)) if positives else (0.0 if len(truth) else None),
        "f1": float(f1_score(truth, logits >= threshold, zero_division=0)) if len(truth) else None,
    }


def fit_phase(
    model: TransactionGNN, train: list[Batch], validation: list[Batch], config: TrainingConfig,
    weight: Tensor, run_dir: Path, phase: str, progress: Callable[[str], None],
) -> int:
    pretraining = phase == "pretrain"
    epochs = config.ssl_epochs if pretraining else config.epochs
    network = model
    if pretraining:
        decoder = nn.Linear(config.hidden, FEATURE_COUNT, device=weight.device)
        network = nn.ModuleDict({"encoder": model, "decoder": decoder})
    optimizer = torch.optim.AdamW(network.parameters(), lr=config.learning_rate)
    checkpoints = sorted(run_dir.glob(f"{phase}-*.pt"))
    start, best_epoch, best_ap = 0, 0, -1.0
    if checkpoints:
        state = torch.load(checkpoints[-1], map_location=weight.device, weights_only=True)
        network.load_state_dict(state["network"])
        optimizer.load_state_dict(state["optimizer"])
        start, best_epoch, best_ap = state["epoch"], state["best_epoch"], state["best_ap"]
    remaining = (epochs - start) * len(train)
    done = 0
    t0 = monotonic()
    for epoch in range(start + 1, epochs + 1):
        network.train()
        rng = torch.Generator().manual_seed(config.seed + epoch)
        for index in torch.randperm(len(train), generator=rng).tolist():
            batch = train[index]
            if pretraining:
                draw = torch.rand(len(batch.labels), generator=rng).to(weight.device)
                masked = (draw < config.mask_rate) & batch.targets & batch.labels.eq(-1)
                loss = masked_loss(model, decoder, batch.features, batch.predecessors, masked, continuous=True) if masked.any() else None
            else:
                loss = supervised_loss(model, batch.features, batch.predecessors, batch.labels, weight)
            if loss is not None:
                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                optimizer.step()
            done += 1
            if done % max(1, remaining // 20) == 0 or done == remaining:
                elapsed = monotonic() - t0
                eta = elapsed / done * (remaining - done)
                progress(f"{phase} {done}/{remaining} ({100 * done / remaining:.0f}%) - elapsed {elapsed:.0f}s, eta {eta:.0f}s")
        if not pretraining:
            truth, logits = score(model, validation)
            ap = float(average_precision_score(truth, logits))
            if ap > best_ap:
                best_ap, best_epoch = ap, epoch
        checkpoint = run_dir / f"{phase}-{epoch:05}.pt"
        pending = checkpoint.with_suffix(f".{uuid4().hex}.tmp")
        torch.save({"network": network.state_dict(), "optimizer": optimizer.state_dict(), "epoch": epoch,
                    "best_epoch": best_epoch, "best_ap": best_ap}, pending)
        pending.replace(checkpoint)
    if pretraining:
        return epochs
    state = torch.load(run_dir / f"{phase}-{best_epoch:05}.pt", map_location=weight.device, weights_only=True)
    model.load_state_dict(state["network"])
    return best_epoch


def benchmark(
    data_dir: Path, output: Path, git_sha: str, config: TrainingConfig,
    *, threads: int, device: str, progress: Callable[[str], None] = print,
) -> dict:
    if min(config.hidden, config.epochs, config.ssl_epochs, threads) < 1 or not 0 < config.mask_rate < 1:
        raise ValueError("Hidden size, epoch counts and thread count must be positive, and mask rate must be in (0, 1)")
    torch.set_num_threads(threads)
    torch_device = torch.device(device)
    graph = read_elliptic(data_dir)
    for period in ("train", "validation"):
        first, last = PERIODS[period]
        if not {0, 1}.issubset(graph.labels[(graph.steps >= first) & (graph.steps <= last)]):
            raise ValueError(f"Elliptic {period} steps must contain both labelled classes")
    batches = {int(step): step_batch(graph, int(step), torch_device) for step in np.unique(graph.steps)}
    splits = {name: [batches[step] for step in range(first, last + 1) if step in batches]
              for name, (first, last) in PERIODS.items() if name != "test"}
    train = splits["train"]
    train_labels = torch.cat([batch.labels[batch.targets] for batch in train])
    if not train_labels.eq(-1).any():
        raise ValueError("Elliptic masked pretraining requires unknown-class nodes in the fitting steps")
    weight = train_labels.eq(0).sum() / train_labels.eq(1).sum()
    settings = {**asdict(config), "threads": threads, "device": device, "features": FEATURE_COUNT,
                "max_predecessors": MAX_PREDECESSORS, "data_dir": str(data_dir.resolve()), "periods": PERIODS,
                "epoch_selection": "validation_average_precision", "threshold_selection": "validation_illicit_f1"}
    data_hash = input_digest([data_dir / name for name in INPUT_FILES])
    checkpoint_key = sha256(json.dumps([git_sha, data_hash, settings], sort_keys=True).encode()).hexdigest()
    report = {"git_sha": git_sha, "data_sha256": data_hash, "config": settings, "models": {}}
    validation = splits["validation"]
    for name in ("supervised", "masked_pretrained"):
        progress(f"Fitting {name} on Elliptic steps 1-29")
        torch.manual_seed(config.seed)
        model = TransactionGNN(FEATURE_COUNT, config.hidden).to(torch_device)
        run_dir = output.parent / f"{output.name}.checkpoints" / checkpoint_key / name
        run_dir.mkdir(parents=True, exist_ok=True)
        if name == "masked_pretrained":
            fit_phase(model, train, validation, config, weight, run_dir, "pretrain", progress)
        epoch = fit_phase(model, train, validation, config, weight, run_dir, "supervised", progress)
        truth, logits = score(model, validation)
        threshold = choose_threshold(truth, logits)
        early = score(model, splits["test_35_42"])
        late = score(model, splits["test_43_49"])
        combined = tuple(np.concatenate(parts) for parts in zip(early, late, strict=True))
        report["models"][name] = {
            "selected_epoch": epoch, "threshold_logit": threshold,
            "validation": metrics(truth, logits, threshold),
            "test": metrics(*combined, threshold),
            "test_35_42": metrics(*early, threshold),
            "test_43_49": metrics(*late, threshold),
        }
    pending = output.with_suffix(f".{uuid4().hex}.tmp")
    pending.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    pending.replace(output)
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Benchmark Vigilia's TransactionGNN on Elliptic")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--output", type=Path, default=Path("elliptic_results.json"))
    parser.add_argument("--epochs", type=int, default=12, help="Epochs for each training phase")
    parser.add_argument("--hidden", type=int, default=64)
    parser.add_argument("--threads", type=int, default=22)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--seed", type=int, default=TrainingConfig.seed)
    args = parser.parse_args(argv)
    git_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    config = TrainingConfig(hidden=args.hidden, epochs=args.epochs, ssl_epochs=args.epochs, seed=args.seed)
    benchmark(args.data_dir, args.output, git_sha, config, threads=args.threads, device=args.device,
              progress=lambda message: print(message, flush=True))


if __name__ == "__main__":
    main()
