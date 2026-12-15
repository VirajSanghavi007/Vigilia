import subprocess
import sys

import pytest


def test_benchmark_cli_starts():
    pytest.importorskip("torch")
    run = subprocess.run(
        [sys.executable, "-m", "vigilia.ml.training.benchmark_gnn", "--help"],
        capture_output=True, text=True, check=True,
    )
    assert "Benchmark causal transaction GNNs" in run.stdout
    assert "--output" in run.stdout


def test_transaction_gnn_forward_and_single_training_step():
    torch = pytest.importorskip("torch")
    from vigilia.ml.models.transaction_gnn import TransactionGNN

    torch.manual_seed(9)
    model = TransactionGNN(feature_count=3, hidden=4)
    features = torch.arange(9, dtype=torch.float32).reshape(3, 3)
    predecessors = torch.tensor([[0, 0], [1, 0], [2, 0]])
    initial = model(features, predecessors)
    assert initial.shape == (3,)
    torch.testing.assert_close(initial[:2], model(features[:2], predecessors[:2]))
    changed = features.clone()
    changed[0] = torch.tensor([10., 1., 3.])
    assert not torch.isclose(model(changed, predecessors)[2], initial[2])
    optimizer = torch.optim.AdamW(model.parameters())
    loss = torch.nn.functional.binary_cross_entropy_with_logits(initial, torch.tensor([0., 1., 0.]))
    loss.backward()
    optimizer.step()
    assert torch.isfinite(loss)
    assert not torch.equal(model(features, predecessors), initial)
