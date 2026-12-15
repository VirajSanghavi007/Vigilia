import numpy as np
import pytest

from vigilia.ml.graph import temporal
from vigilia.ml.graph.temporal import (
    LOOKBACK_SECONDS,
    MAX_PREDECESSORS,
    causal_predecessors,
    fit_amount_scale,
    input_digest,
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
