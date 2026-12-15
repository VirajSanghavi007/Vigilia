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
MAX_PREDECESSORS = 8
TRANSACTION_COLUMNS = ["tx_id", "ts", "src_account_id", "dst_account_id", "amount_cents", "channel"]
FEATURE_NAMES = ["log_amount_usd", "hour_sin", "hour_cos", "weekday_sin", "weekday_cos", *CHANNELS]
CHANNEL_START = 5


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


def read_month(path: Path, scale: tuple[float, float], previous: Path | None = None) -> GraphMonth:
    import pandas as pd

    rows = transaction_frame(path)
    first_target = 0
    if previous is not None:
        boundary = pd.Timestamp(f"{path.stem}-01", tz="UTC") - pd.Timedelta(seconds=2 * LOOKBACK_SECONDS)
        context = transaction_frame(previous)
        context = context[context.ts >= boundary]
        first_target = len(context)
        rows = pd.concat([context, rows], ignore_index=True)
    seconds = rows.ts.to_numpy(dtype="datetime64[s]").astype(np.int64)
    src, dst, ids = (rows[name].to_numpy() for name in ("src_account_id", "dst_account_id", "tx_id"))
    return GraphMonth(rows, first_target, model_features(rows, seconds, scale), causal_predecessors(src, dst, ids, seconds))


def input_digest(paths: list[Path]) -> str:
    combined = sha256()
    for path in paths:
        with path.open("rb") as stream:
            combined.update(file_digest(stream, "sha256").digest())
    return combined.hexdigest()
