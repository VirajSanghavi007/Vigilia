import numpy as np
import pytest

from vigilia.ml.graph import temporal
from vigilia.ml.graph.temporal import (
    CHANNEL_END,
    DAY_SECONDS,
    FEATURE_NAMES,
    HISTORY_FEATURES,
    LOOKBACK_SECONDS,
    MAX_PREDECESSORS,
    causal_predecessors,
    fit_amount_scale,
    fit_feature_scale,
    history_features,
    input_digest,
    read_month,
    split_months,
)


def test_predecessors_strictly_precede_target_and_obey_window():
    seconds = np.array([0, 1, 2, LOOKBACK_SECONDS + 1, LOOKBACK_SECONDS + 1, LOOKBACK_SECONDS + 2])
    src = np.array([5, 5, 5, 9, 5, 5])
    dst = np.array([9, 9, 7, 5, 9, 7])
    edges = causal_predecessors(src, dst, np.arange(len(src)), seconds)
    assert edges[3].tolist() == [2] + [0] * (MAX_PREDECESSORS - 1)
    assert not edges[4].any()
    assert edges[5, 0] == 4
    assert not edges[0].any()


def test_predecessor_limit_and_simultaneous_eligible_tie_break():
    amounts = MAX_PREDECESSORS + 4
    src = np.array([5] * amounts + [8])
    dst = np.array([8] * amounts + [5])
    ids = np.arange(amounts + 1)[::-1]
    seconds = np.array([1] * amounts + [2])
    edges = causal_predecessors(src, dst, ids, seconds)
    assert edges[-1].tolist() == list(range(1, MAX_PREDECESSORS + 1))
    assert edges.shape == (amounts + 1, MAX_PREDECESSORS)


def test_empty_edge_set():
    empty = np.array([], dtype=np.int64)
    assert causal_predecessors(empty, empty, empty, empty).shape == (0, MAX_PREDECESSORS)


def test_account_history_covers_both_roles_and_windows():
    t = 10 * DAY_SECONDS
    transfers = np.array([
        [1, 10, t - LOOKBACK_SECONDS, 100],
        [6, 10, t - LOOKBACK_SECONDS - 1, 700],
        [2, 10, t - DAY_SECONDS, 250],
        [2, 10, t - 10, 300],
        [2, 10, t - 10, 125],
        [10, 3, t - 5, 500],
        [10, 4, t - 2 * DAY_SECONDS, 750],
        [10, 3, t - 1, 50],
        [10, 10, t - 2, 100],
        [7, 20, t - 3 * DAY_SECONDS, 600],
        [7, 20, t - 30, 25],
        [20, 8, t - 20, 200],
        [20, 9, t - DAY_SECONDS - 1, 400],
        [10, 20, t, 999],
    ])
    expected = [
        *np.log1p([2, 2, 4, 3, 7.75, 6.50]), 8.75 / 7.50, 3 / 6,
        *np.log1p([3, 3, 5, 4, 8.75, 14]), 9.75 / 15, 4 / 8, np.log1p(2),
        *np.log1p([1, 1, 1, 1, 0.25, 2]), 1.25 / 3, 1 / 2,
        *np.log1p([1, 2, 2, 2, 6.25, 6]), 7.25 / 7, 3 / 4, np.log1p(30),
    ]
    assert len(FEATURE_NAMES) == 48
    assert history_features(*transfers.T)[-1] == pytest.approx(expected)


def test_account_history_excludes_the_target_same_second_and_future():
    transfers = np.array([[4, 1, 10, 500], [1, 2, 20, 100], [2, 1, 12, 55]])
    added = np.array([[1, 3, 20, 900], [3, 2, 20, 400], [2, 1, 21, 700], [3, 2, 22, 999]])
    unmodified = history_features(*transfers.T)
    changed = np.vstack([added, transfers])
    changed[len(added) + 1, -1] = 777
    np.testing.assert_array_equal(history_features(*changed.T)[len(added):], unmodified)
    expected = np.zeros(len(HISTORY_FEATURES))
    for name in ("sender_in_out_ratio_1d", "sender_in_out_ratio_7d", "receiver_in_out_ratio_1d",
                 "receiver_in_out_ratio_7d"):
        expected[HISTORY_FEATURES.index(name)] = 1
    assert unmodified[0] == pytest.approx(expected)
    assert history_features(*transfers[:0].T).shape == (0, len(HISTORY_FEATURES))


def test_distinct_counterparty_stays_active_until_its_latest_transfer_expires():
    transfers = np.array([
        [4, 1, 100, 500],
        [4, 1, 110, 500],
        [1, 2, 100 + LOOKBACK_SECONDS + 1, 100],
        [1, 3, 110 + LOOKBACK_SECONDS, 100],
        [1, 5, 110 + LOOKBACK_SECONDS + 1, 100],
    ])
    history = history_features(*transfers.T)
    assert history[2:, HISTORY_FEATURES.index("sender_log_distinct_senders_7d")] == pytest.approx(
        [np.log(2), np.log(2), 0],
    )
    assert history[2:, HISTORY_FEATURES.index("sender_log_seconds_since_receipt_7d")] == pytest.approx(
        [np.log1p(LOOKBACK_SECONDS - 9), np.log1p(LOOKBACK_SECONDS), 0],
    )


def test_monthly_history_warms_up_predecessors_and_fits_only_training_targets(tmp_path, monkeypatch):
    pd = pytest.importorskip("pandas")
    train, second_train, held_out = [tmp_path / f"2024-{month:02}.parquet" for month in range(1, 4)]
    boundary = pd.Timestamp("2024-02-01", tz="UTC")
    times = [boundary - pd.Timedelta(days=days) for days in (21, 14, 7, 0)]
    rows = pd.DataFrame({
        "tx_id": [1, 2, 3, 4], "ts": times, "src_account_id": [99, 4, 5, 6],
        "dst_account_id": [4, 5, 6, 7], "amount_cents": [100] * 4, "channel": ["ach"] * 4,
    })
    frames = {train: rows.iloc[:3], second_train: rows.iloc[3:]}
    read_paths = []

    def transaction_frame(path):
        read_paths.append(path)
        return frames[path]

    monkeypatch.setattr(temporal, "transaction_frame", transaction_frame)
    monkeypatch.setattr(temporal, "fit_amount_scale", lambda paths: (np.log(2), 1))
    scale = fit_feature_scale([train, second_train])
    assert read_paths == [train, second_train, train]
    assert held_out not in read_paths
    column = HISTORY_FEATURES.index("sender_log_in_count_7d")
    expected = np.log1p([0, 1, 1, 1])
    assert scale.history_mean[column] == pytest.approx(expected.mean())
    assert scale.history_std[column] == pytest.approx(expected.std())
    empty_column = HISTORY_FEATURES.index("receiver_log_out_count_7d")
    assert scale.history_mean[empty_column] == 0
    assert scale.history_std[empty_column] == 1

    graph = read_month(second_train, scale, train)
    assert graph.transactions.tx_id.tolist() == [2, 3, 4]
    assert graph.first_target == 2
    assert graph.predecessors[:, 0].tolist() == [0, 1, 2]
    assert graph.features.shape == (3, 48)
    assert graph.features.dtype == np.float32
    assert graph.features[:, CHANNEL_END + column] == pytest.approx([1 / np.sqrt(3)] * 3)


def test_amount_scaling_reads_only_training_and_hash_is_order_sensitive(tmp_path, monkeypatch):
    folder = tmp_path / "transactions"
    folder.mkdir()
    train, validation, test = [folder / f"2024-{month:02}.parquet" for month in range(1, 4)]
    data = {train: [0, 300], validation: [900], test: [9900]}
    for path in data:
        path.write_bytes(path.stem.encode())

    class Column:
        def __init__(self, values):
            self.values = values

        def to_numpy(self):
            return np.array(self.values)

    def read_table(path, *, columns):
        assert columns == ["amount_cents"]
        return [Column(data[path])]

    monkeypatch.setattr(temporal.pq, "read_table", read_table)
    assert split_months(tmp_path) == ([train], [validation], [test])
    assert fit_amount_scale([train]) == pytest.approx((np.log(2), np.log(2)))
    assert fit_amount_scale([validation])[1] == 1
    assert input_digest([train, validation]) != input_digest([validation, train])
    test.unlink()
    with pytest.raises(ValueError, match="three nonempty splits"):
        split_months(tmp_path)
