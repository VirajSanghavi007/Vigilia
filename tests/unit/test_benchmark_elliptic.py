from unittest.mock import Mock

import pytest
from tests.elliptic_fixture import write_elliptic


@pytest.fixture
def elliptic():
    for name in ("torch", "pandas", "pyarrow", "sklearn"):
        pytest.importorskip(name)
    from vigilia.ml.training import benchmark_elliptic

    return benchmark_elliptic


def test_read_elliptic_scales_fitting_steps_and_builds_causal_edges(elliptic, tmp_path):
    graph = elliptic.read_elliptic(write_elliptic(tmp_path / "data"))
    assert graph.features.shape == (30, 165)
    fitting = graph.features[graph.steps <= 29]
    assert fitting[:, 0].mean() == pytest.approx(0, abs=1e-6)
    assert fitting[:, 0].std() == pytest.approx(1)
    assert fitting[:, 2:].tolist() == [[0] * 163] * 12
    assert graph.features[graph.steps == 49, 0].min() > 3
    assert graph.labels[:6].tolist() == [0, 1, -1, 0, 1, -1]
    assert graph.predecessors[0].tolist() == [2] + [0] * 7
    assert graph.predecessors[1, 0] == 1
    assert graph.predecessors[3].tolist() == [5, 1] + [0] * 6
    assert graph.predecessors[6].tolist() == [8, 4] + [0] * 6
    assert not graph.predecessors[2].any()


def test_neighbors_deduplicate_and_cap_by_recency_then_id(elliptic):
    import numpy as np
    import pandas as pd

    ids = pd.Index([100, 42, 41, 40, 39, 38, 37, 36, 35, 34, 33, 32])
    steps = np.array([4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 3, 5])
    edges = pd.DataFrame({"txId1": [100] * 13, "txId2": [*ids, 33]})
    predecessors = elliptic.causal_neighbors(ids, steps, edges)
    assert predecessors[0].tolist() == [10, 9, 8, 7, 6, 5, 4, 3]
    assert predecessors[11, 0] == 1
    assert not predecessors[10].any()
    edges.loc[0, "txId2"] = -5
    with pytest.raises(ValueError, match="absent"):
        elliptic.causal_neighbors(ids, steps, edges)


def test_two_hop_batch_matches_full_graph_and_masks_context_labels(elliptic, tmp_path):
    import torch

    graph = elliptic.read_elliptic(write_elliptic(tmp_path / "data"))
    batch = elliptic.step_batch(graph, 43, torch.device("cpu"))
    torch.manual_seed(7)
    model = elliptic.TransactionGNN(165, 8)
    with torch.inference_mode():
        full = model(torch.tensor(graph.features), torch.tensor(graph.predecessors))
        local = model(batch.features, batch.predecessors)
    torch.testing.assert_close(local[batch.targets], full[graph.steps == 43])
    assert batch.labels.tolist() == [-1, -1, -1, 0, 1, -1]
    assert batch.targets.tolist() == [False, False, False, True, True, True]


def test_threshold_and_metrics(elliptic):
    import numpy as np

    truth = np.array([1, 0, 0, 1])
    logits = np.array([4.0, 3.0, 2.0, 1.0])
    assert elliptic.choose_threshold(truth, logits) == 4.0
    assert elliptic.metrics(truth, logits, 4.0) == pytest.approx(
        {"labelled": 4, "illicit": 2, "roc_auc": 0.5, "pr_auc": 0.75, "f1": 2 / 3},
    )
    assert elliptic.metrics(truth[1:3], logits[1:3], 4.0) == {
        "labelled": 2, "illicit": 0, "roc_auc": None, "pr_auc": 0.0, "f1": 0.0,
    }
    assert elliptic.metrics(truth[:0], logits[:0], 4.0) == {
        "labelled": 0, "illicit": 0, "roc_auc": None, "pr_auc": None, "f1": None,
    }


def test_shared_losses_mask_continuous_features_and_exclude_unknown_labels(elliptic):
    import torch
    from torch.nn import functional as F

    features = torch.tensor([[1., 2.], [3., 4.], [5., 6.]])
    predecessors = torch.tensor([[0], [1], [2]])
    masked = torch.tensor([False, True, False])
    model = Mock(return_value=torch.tensor([-1., 7., 2.]))
    model.encode.side_effect = lambda inputs, edges, indicator: inputs
    result = elliptic.masked_loss(model, torch.nn.Identity(), features, predecessors, masked, continuous=True)
    assert result.item() == pytest.approx(12.5)
    corrupted, passed_edges, indicator = model.encode.call_args.args
    torch.testing.assert_close(corrupted, torch.tensor([[1., 2.], [0., 0.], [5., 6.]]))
    assert passed_edges is predecessors
    assert indicator is masked
    labels = torch.tensor([0, -1, 1])
    weight = torch.tensor(3.)
    loss = elliptic.supervised_loss(model, features, predecessors, labels, weight)
    expected = F.binary_cross_entropy_with_logits(torch.tensor([-1., 2.]), torch.tensor([0., 1.]), pos_weight=weight)
    torch.testing.assert_close(loss, expected)
    assert elliptic.supervised_loss(model, features, predecessors, torch.full_like(labels, -1), weight) is None
    model.assert_called_once()


def test_fit_phase_keeps_first_epoch_when_validation_ap_ties(elliptic, tmp_path, monkeypatch):
    import numpy as np
    import torch

    torch.set_num_threads(1)
    model = elliptic.TransactionGNN(165, 4)
    batch = elliptic.Batch(torch.ones(2, 165), torch.zeros(2, 8, dtype=torch.long),
                           torch.tensor([0, 1]), torch.ones(2, dtype=torch.bool))
    score = Mock(return_value=(np.array([0, 1]), np.array([0.0, 1.0])))
    monkeypatch.setattr(elliptic, "score", score)
    chosen = elliptic.fit_phase(model, [batch], [batch], elliptic.TrainingConfig(hidden=4, epochs=2),
                                torch.tensor(1.), tmp_path, "supervised", lambda _: None)
    assert score.call_count == 2
    assert chosen == 1
    best = torch.load(tmp_path / "supervised-00001.pt", weights_only=True)
    for key, value in model.state_dict().items():
        torch.testing.assert_close(value, best["network"][key])


def test_main_passes_cli_configuration(elliptic, tmp_path, monkeypatch):
    output = tmp_path / "result.json"
    benchmark = Mock()
    git = Mock(return_value="sample-head\n")
    monkeypatch.setattr(elliptic, "benchmark", benchmark)
    monkeypatch.setattr(elliptic.subprocess, "check_output", git)
    elliptic.main(["--data-dir", str(tmp_path), "--output", str(output), "--epochs", "2",
                   "--hidden", "4", "--threads", "3", "--device", "cuda", "--seed", "5"])
    assert benchmark.call_args.args == (tmp_path, output, "sample-head", elliptic.TrainingConfig(4, 2, 2, 5))
    assert benchmark.call_args.kwargs["threads"] == 3
    assert benchmark.call_args.kwargs["device"] == "cuda"
    git.assert_called_once_with(["git", "rev-parse", "HEAD"], text=True)
