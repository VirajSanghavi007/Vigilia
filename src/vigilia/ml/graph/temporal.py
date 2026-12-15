from __future__ import annotations

from dataclasses import dataclass
from hashlib import file_digest, sha256
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pyarrow.parquet as pq

from vigilia.ml.synthetic.timeline import CHANNELS

if TYPE_CHECKING:
    import pandas as pd

DAY_SECONDS = 86_400
LOOKBACK_SECONDS = 7 * DAY_SECONDS
HISTORY_WINDOWS = (DAY_SECONDS, LOOKBACK_SECONDS)
MAX_PREDECESSORS = 8
TRANSACTION_COLUMNS = ["tx_id", "ts", "src_account_id", "dst_account_id", "amount_cents", "channel"]
CHANNEL_START = 5
CHANNEL_END = CHANNEL_START + len(CHANNELS)
WINDOW_FEATURES = (
    "log_distinct_senders", "log_distinct_recipients", "log_in_count", "log_out_count",
    "log_in_usd", "log_out_usd", "in_out_ratio", "round_amount_share",
)
ACCOUNT_FEATURES = [
    f"{name}_{window // DAY_SECONDS}d" for window in HISTORY_WINDOWS for name in WINDOW_FEATURES
] + ["log_seconds_since_receipt_7d"]
HISTORY_FEATURES = [f"{role}_{name}" for role in ("sender", "receiver") for name in ACCOUNT_FEATURES]
FEATURE_NAMES = [
    "log_amount_usd", "hour_sin", "hour_cos", "weekday_sin", "weekday_cos", *CHANNELS, *HISTORY_FEATURES,
]


@dataclass(frozen=True)
class FeatureScale:
    amount_mean: float
    amount_std: float
    history_mean: np.ndarray
    history_std: np.ndarray


@dataclass(frozen=True)
class DirectionWindow:
    distinct: np.ndarray
    count: np.ndarray
    cents: np.ndarray
    round_count: np.ndarray
    share_count: np.ndarray


@dataclass(frozen=True)
class GraphMonth:
    transactions: pd.DataFrame
    first_target: int
    features: np.ndarray
    predecessors: np.ndarray


def split_months(root: Path) -> tuple[list[Path], list[Path], list[Path]]:
    paths = sorted((root / "transactions").glob("????-??.parquet"))
    train_end, validation_end = 3 * len(paths) // 5, 4 * len(paths) // 5
    if not 0 < train_end < validation_end < len(paths):
        raise ValueError("Expected enough monthly transaction files for three nonempty splits")
    return paths[:train_end], paths[train_end:validation_end], paths[validation_end:]


def transaction_frame(path: Path) -> pd.DataFrame:
    return pq.read_table(path, columns=TRANSACTION_COLUMNS).to_pandas().sort_values(["ts", "tx_id"])


def log_amounts(cents: np.ndarray) -> np.ndarray:
    return np.log1p(cents / 100)


def fit_amount_scale(paths: list[Path]) -> tuple[float, float]:
    count = total = squares = 0
    for path in paths:
        amounts = log_amounts(pq.read_table(path, columns=["amount_cents"])[0].to_numpy())
        count += len(amounts)
        total += amounts.sum()
        squares += amounts @ amounts
    if not count:
        raise ValueError("Training period contains no transactions")
    mean = total / count
    std = np.sqrt(max(0, squares / count - mean * mean))
    return float(mean), float(std or 1)


def direction_history(
    account: np.ndarray, counterparty: np.ndarray, seconds: np.ndarray, cents: np.ndarray,
    query_accounts: np.ndarray, query_seconds: np.ndarray, share_eligible: np.ndarray,
) -> tuple[list[DirectionWindow], np.ndarray]:
    order = np.lexsort((seconds, account))
    sorted_accounts, sorted_seconds = account[order], seconds[order]
    events = np.rec.fromarrays([sorted_accounts, sorted_seconds])
    upper = np.searchsorted(events, np.rec.fromarrays([query_accounts, query_seconds]))
    previous_seconds = np.pad(sorted_seconds, (1, 0))[upper]

    prefix = np.zeros((len(order) + 1, 3), dtype=np.int64)
    prefix[1:, 0] = cents[order]
    prefix[1:, 1] = share_eligible[order] & (cents[order] % 100 == 0)
    prefix[1:, 2] = share_eligible[order]
    np.cumsum(prefix, axis=0, out=prefix)
    totals = prefix[upper]

    pair_order = np.lexsort((seconds, counterparty, account))
    earlier, later = pair_order[:-1], pair_order[1:]
    same_pair = (account[earlier] == account[later]) & (counterparty[earlier] == counterparty[later])
    earlier, later = earlier[same_pair], later[same_pair]
    windows = []
    for window in HISTORY_WINDOWS:
        lower = np.searchsorted(events, np.rec.fromarrays([query_accounts, query_seconds - window]))
        expires = seconds + window
        expires[earlier] = np.minimum(expires[earlier], seconds[later])
        expiry_order = np.lexsort((expires, account))
        expired = np.searchsorted(
            np.rec.fromarrays([account[expiry_order], expires[expiry_order]]),
            np.rec.fromarrays([query_accounts, query_seconds]),
        )
        amounts, round_count, share_count = (totals - prefix[lower]).T
        windows.append(DirectionWindow(upper - expired, upper - lower, amounts, round_count, share_count))
    age = np.where(windows[-1].count > 0, np.log1p(np.maximum(query_seconds - previous_seconds, 0)), 0)
    return windows, age


def history_features(src: np.ndarray, dst: np.ndarray, seconds: np.ndarray, cents: np.ndarray) -> np.ndarray:
    accounts = np.concatenate([src, dst])
    times = np.tile(seconds, 2)
    incoming, age = direction_history(dst, src, seconds, cents, accounts, times, np.ones(len(src), dtype=bool))
    outgoing, _ = direction_history(src, dst, seconds, cents, accounts, times, src != dst)
    features = np.empty((len(accounts), len(ACCOUNT_FEATURES)), dtype=np.float32)
    for index, (received, sent) in enumerate(zip(incoming, outgoing, strict=True)):
        start = index * len(WINDOW_FEATURES)
        share_count = received.share_count + sent.share_count
        features[:, start:start + len(WINDOW_FEATURES)] = np.column_stack([
            np.log1p(received.distinct), np.log1p(sent.distinct),
            np.log1p(received.count), np.log1p(sent.count), log_amounts(received.cents), log_amounts(sent.cents),
            (received.cents + 100.0) / (sent.cents + 100.0),
            (received.round_count + sent.round_count) / np.maximum(share_count, 1),
        ])
    features[:, -1] = age
    return features.reshape(2, len(src), len(ACCOUNT_FEATURES)).transpose(1, 0, 2).reshape(len(src), len(HISTORY_FEATURES))


def fit_feature_scale(paths: list[Path]) -> FeatureScale:
    amount_mean, amount_std = fit_amount_scale(paths)
    count = 0
    mean = np.zeros(len(HISTORY_FEATURES))
    squared_deviations = np.zeros_like(mean)
    previous = None
    for path in paths:
        rows, first_target, _ = monthly_rows(path, previous)
        previous = path
        batch = history_features(*history_inputs(rows))[first_target:]
        if len(batch):
            batch_mean = batch.mean(axis=0, dtype=np.float64)
            total = count + len(batch)
            delta = batch_mean - mean
            squared_deviations += batch.var(axis=0, dtype=np.float64) * len(batch) + delta**2 * (count * len(batch) / total)
            mean += delta * (len(batch) / total)
            count = total
    std = np.sqrt(squared_deviations / count)
    return FeatureScale(amount_mean, amount_std, mean, np.where(std > 0, std, 1))


def model_features(rows: pd.DataFrame, seconds: np.ndarray, scale: tuple[float, float]) -> np.ndarray:
    import pandas as pd

    channels = pd.Categorical(rows.channel, categories=CHANNELS).codes
    if (channels < 0).any():
        raise ValueError("Unknown payment channel")
    hour = seconds % DAY_SECONDS * (2 * np.pi / DAY_SECONDS)
    weekday = (seconds // DAY_SECONDS + 3) % 7 * (2 * np.pi / 7)
    mean, std = scale
    return np.column_stack([
        (log_amounts(rows.amount_cents.to_numpy()) - mean) / std,
        np.sin(hour), np.cos(hour), np.sin(weekday), np.cos(weekday),
        np.eye(len(CHANNELS), dtype=np.float32)[channels],
    ]).astype(np.float32)


def causal_predecessors(src: np.ndarray, dst: np.ndarray, ids: np.ndarray, seconds: np.ndarray) -> np.ndarray:
    order = np.lexsort((ids, seconds, dst))
    destinations = np.rec.fromarrays([dst[order], seconds[order]])
    lower = np.searchsorted(destinations, np.rec.fromarrays([src, seconds - LOOKBACK_SECONDS]))
    upper = np.searchsorted(destinations, np.rec.fromarrays([src, seconds]))
    slots = upper[:, None] - np.arange(1, MAX_PREDECESSORS + 1)
    return np.where(slots >= lower[:, None], np.pad(order + 1, (1, 0))[slots.clip(min=-1) + 1], 0)


def monthly_rows(path: Path, previous: Path | None) -> tuple[pd.DataFrame, int, int]:
    import pandas as pd

    rows = transaction_frame(path)
    if previous is None:
        return rows, 0, 0
    boundary = pd.Timestamp(f"{path.stem}-01", tz="UTC")
    context = transaction_frame(previous)
    first_history = context.ts.searchsorted(boundary - pd.Timedelta(seconds=3 * LOOKBACK_SECONDS))
    first_node = context.ts.searchsorted(boundary - pd.Timedelta(seconds=2 * LOOKBACK_SECONDS))
    return pd.concat([context.iloc[first_history:], rows], ignore_index=True), len(context) - first_history, first_node - first_history


def history_inputs(rows: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    seconds = rows.ts.to_numpy(dtype="datetime64[s]").astype(np.int64)
    return rows.src_account_id.to_numpy(), rows.dst_account_id.to_numpy(), seconds, rows.amount_cents.to_numpy()


def read_month(path: Path, scale: FeatureScale, previous: Path | None = None) -> GraphMonth:
    rows, first_target, first_node = monthly_rows(path, previous)
    src, dst, seconds, cents = history_inputs(rows)
    history = history_features(src, dst, seconds, cents)[first_node:]
    history -= scale.history_mean
    history /= scale.history_std
    nodes = slice(first_node, None)
    rows = rows.iloc[nodes].reset_index(drop=True)
    base = model_features(rows, seconds[nodes], (scale.amount_mean, scale.amount_std))
    predecessors = causal_predecessors(src[nodes], dst[nodes], rows.tx_id.to_numpy(), seconds[nodes])
    return GraphMonth(rows, first_target - first_node, np.column_stack([base, history]), predecessors)


def input_digest(paths: list[Path]) -> str:
    combined = sha256()
    for path in paths:
        with path.open("rb") as stream:
            combined.update(file_digest(stream, "sha256").digest())
    return combined.hexdigest()
