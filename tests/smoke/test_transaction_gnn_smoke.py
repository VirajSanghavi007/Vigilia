import subprocess
import sys

import numpy as np
import pytest


def test_benchmark_cli_starts():
    pytest.importorskip("torch")
    run = subprocess.run(
        [sys.executable, "-m", "vigilia.ml.training.benchmark_gnn", "--help"],
        capture_output=True, text=True, check=True,
    )
    assert "Benchmark causal transaction GNNs" in run.stdout
    assert "--output" in run.stdout


def test_alert_metrics_scores_a_tiny_split():
    pytest.importorskip("sklearn")
    from vigilia.ml.training.transaction_evaluation import alert_metrics

    result = alert_metrics(np.array([0, 1, 0, 1]), np.array([0.1, 0.9, 0.8, 0.7]), 1)
    assert result == pytest.approx({"pr_auc": 5 / 6, "roc_auc": 0.75, "recall_at_budget": 0.5, "alerts": 1})


def test_transaction_gnn_forward_and_single_training_step():
    torch = pytest.importorskip("torch")
    from vigilia.ml.graph.temporal import FEATURE_NAMES
    from vigilia.ml.models.transaction_gnn import TransactionGNN

    torch.manual_seed(9)
    assert len(FEATURE_NAMES) == 48
    model = TransactionGNN(feature_count=len(FEATURE_NAMES), hidden=4)
    features = torch.rand((3, len(FEATURE_NAMES)))
    predecessors = torch.tensor([[0, 0], [1, 0], [2, 0]])
    initial = model(features, predecessors)
    assert initial.shape == (3,)
    torch.testing.assert_close(initial[:2], model(features[:2], predecessors[:2]))
    changed = features.clone()
    changed[0, -1] = 100
    assert not torch.isclose(model(changed, predecessors)[2], initial[2])
    optimizer = torch.optim.AdamW(model.parameters())
    loss = torch.nn.functional.binary_cross_entropy_with_logits(initial, torch.tensor([0., 1., 0.]))
    loss.backward()
    optimizer.step()
    assert torch.isfinite(loss)
    assert not torch.equal(model(features, predecessors), initial)
