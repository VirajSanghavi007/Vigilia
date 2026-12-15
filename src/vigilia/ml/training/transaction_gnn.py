from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

import pandas as pd
import torch
from torch import Tensor, nn
from torch.nn import functional as F

from vigilia.ml.graph.temporal import (
    CHANNEL_END,
    CHANNEL_START,
    FEATURE_NAMES,
    FeatureScale,
    GraphMonth,
    read_month,
)
from vigilia.ml.models.transaction_gnn import TransactionGNN


@dataclass(frozen=True)
class TrainingConfig:
    hidden: int = 24
    epochs: int = 8
    ssl_epochs: int = 8
    seed: int = 7
    learning_rate: float = 0.003
    mask_rate: float = 0.30


def training_labels(graph: GraphMonth, labels: pd.Series) -> Tensor:
    values = labels.reindex(graph.transactions.tx_id, fill_value=-1).to_numpy(copy=True)
    values[:graph.first_target] = -1
    return torch.from_numpy(values)


def masked_loss(
    model: TransactionGNN, decoder: nn.Linear, x: Tensor, edges: Tensor,
    masked: Tensor, *, continuous: bool = False,
) -> Tensor:
    corrupted = x.clone()
    if continuous:
        corrupted[masked] = 0
    else:
        corrupted[masked, 0] = 0
        corrupted[masked, CHANNEL_START:CHANNEL_END] = 0
    reconstructed = decoder(model.encode(corrupted, edges, masked)[masked])
    if continuous:
        return F.mse_loss(reconstructed, x[masked])
    return F.mse_loss(reconstructed[:, 0], x[masked, 0]) + F.cross_entropy(
        reconstructed[:, 1:], x[masked, CHANNEL_START:CHANNEL_END].argmax(dim=1),
    )


def supervised_loss(model: TransactionGNN, x: Tensor, edges: Tensor, y: Tensor, weight: Tensor) -> Tensor | None:
    labelled = y.ge(0)
    if not labelled.any():
        return None
    return F.binary_cross_entropy_with_logits(model(x, edges)[labelled], y[labelled].float(), pos_weight=weight)


def run_phase(
    model: TransactionGNN, paths: list[Path], scale: FeatureScale, labels: pd.Series,
    config: TrainingConfig, phase: str, run_dir: Path, progress: Callable[[str], None],
) -> None:
    pretraining = phase == "pretrain"
    epochs = config.ssl_epochs if pretraining else config.epochs
    if pretraining:
        decoder = nn.Linear(config.hidden, 1 + CHANNEL_END - CHANNEL_START)
        network = nn.ModuleDict({"encoder": model, "decoder": decoder})
    else:
        network = model
    optimizer = torch.optim.AdamW(network.parameters(), lr=config.learning_rate)
    positive = int(labels.eq(1).sum())
    weight = torch.tensor((len(labels) - positive) / positive)
    done = sorted(run_dir.glob(f"{phase}-*.pt"))
    start = 0
    if done:
        state = torch.load(done[-1], weights_only=True)
        network.load_state_dict(state["network"])
        optimizer.load_state_dict(state["optimizer"])
        start = state["epoch"]
    steps = epochs * len(paths)
    t0 = monotonic()
    for epoch in range(start, epochs):
        rng = torch.Generator().manual_seed(config.seed + epoch)
        for offset, index in enumerate(torch.randperm(len(paths), generator=rng).tolist(), 1):
            graph = read_month(paths[index], scale, paths[index - 1] if index else None)
            x, edges = torch.from_numpy(graph.features), torch.from_numpy(graph.predecessors)
            y = training_labels(graph, labels)
            if pretraining:
                masked = (torch.rand(len(x), generator=rng) < config.mask_rate) & y.eq(-1)
                masked[:graph.first_target] = False
                loss = masked_loss(model, decoder, x, edges, masked) if masked.any() else None
            else:
                loss = supervised_loss(model, x, edges, y, weight)
            if loss is not None:
                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                optimizer.step()
            step = epoch * len(paths) + offset
            if step % max(1, steps // 20) == 0 or step == steps:
                elapsed = monotonic() - t0
                eta = elapsed / (step - start * len(paths)) * (steps - step)
                progress(f"{phase} {step}/{steps} ({100 * step / steps:.0f}%) - elapsed {elapsed:.0f}s, eta {eta:.0f}s")
        checkpoint = run_dir / f"{phase}-{epoch + 1:05}.pt"
        pending = checkpoint.with_suffix(".tmp")
        torch.save({"network": network.state_dict(), "optimizer": optimizer.state_dict(), "epoch": epoch + 1}, pending)
        pending.replace(checkpoint)


def fit_gnn(
    paths: list[Path], scale: FeatureScale, labels: pd.Series, config: TrainingConfig,
    run_dir: Path, *, ssl: bool, progress: Callable[[str], None],
) -> TransactionGNN:
    if set(labels.unique()) != {0, 1}:
        raise ValueError("Investigated training labels must contain both binary classes")
    if config.epochs < 1 or (ssl and config.ssl_epochs < 1) or not 0 < config.mask_rate < 1:
        raise ValueError("Training requires positive epoch counts and a mask rate between zero and one")
    torch.manual_seed(config.seed)
    model = TransactionGNN(len(FEATURE_NAMES), config.hidden)
    run_dir.mkdir(parents=True, exist_ok=True)
    if ssl:
        run_phase(model, paths, scale, labels, config, "pretrain", run_dir, progress)
    run_phase(model, paths, scale, labels, config, "supervised", run_dir, progress)
    return model.eval()
