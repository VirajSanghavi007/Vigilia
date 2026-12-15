import json
from unittest.mock import patch

import pytest
from tests.elliptic_fixture import write_elliptic


@pytest.fixture
def elliptic_training_available():
    for name in ("torch", "pandas", "pyarrow", "sklearn"):
        pytest.importorskip(name)
    from vigilia.ml.training import benchmark_elliptic

    return benchmark_elliptic


def test_elliptic_benchmark_reports_temporal_slices_and_resumes(tmp_path, elliptic_training_available):
    import numpy as np
    import torch

    elliptic = elliptic_training_available
    dataset = write_elliptic(tmp_path / "data")
    output = tmp_path / "benchmark.json"
    config = elliptic.TrainingConfig(hidden=8, epochs=2, ssl_epochs=1, mask_rate=0.99)
    options = {"threads": 1, "device": "cpu", "progress": lambda _: None}
    with patch.object(elliptic, "masked_loss", wraps=elliptic.masked_loss) as masked_loss:
        report = elliptic.benchmark(dataset, output, "test-sha", config, **options)
    assert masked_loss.called
    for call in masked_loss.call_args_list:
        assert call.kwargs == {"continuous": True}
        assert int(call.args[-1].sum()) == 1
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert saved["git_sha"] == "test-sha"
    assert saved["config"]["periods"] == {
        "train": [1, 29], "validation": [30, 34], "test": [35, 49], "test_35_42": [35, 42], "test_43_49": [43, 49],
    }
    assert saved["models"] == report["models"]
    graph = elliptic.read_elliptic(dataset)
    batches = {int(step): elliptic.step_batch(graph, int(step), torch.device("cpu")) for step in np.unique(graph.steps)}
    for name, model_report in report["models"].items():
        model = elliptic.TransactionGNN(165, 8)
        run_dir, = (output.parent / f"{output.name}.checkpoints").glob(f"*/{name}")
        assert (run_dir / "pretrain-00001.pt").is_file() == (name == "masked_pretrained")
        validations = []
        for epoch in (1, 2):
            checkpoint = torch.load(run_dir / f"supervised-{epoch:05}.pt", weights_only=True)
            model.load_state_dict(checkpoint["network"])
            truth, logits = elliptic.score(model, [batches[30], batches[34]])
            validations.append((elliptic.average_precision_score(truth, logits), truth, logits))
        best = max(range(2), key=lambda index: validations[index][0])
        assert model_report["selected_epoch"] == best + 1
        _, truth, logits = validations[best]
        threshold = model_report["threshold_logit"]
        assert threshold == elliptic.choose_threshold(truth, logits)
        checkpoint = torch.load(run_dir / f"supervised-{best + 1:05}.pt", weights_only=True)
        model.load_state_dict(checkpoint["network"])
        for split, count in {"validation": 4, "test": 9, "test_35_42": 4, "test_43_49": 5}.items():
            results = model_report[split]
            assert results["labelled"] == count
            assert results["illicit"] == count // 2
            assert all(0 <= results[key] <= 1 for key in ("roc_auc", "pr_auc", "f1"))
            first, last = elliptic.PERIODS[split]
            truth, logits = elliptic.score(model, [batch for step, batch in batches.items() if first <= step <= last])
            assert results == elliptic.metrics(truth, logits, threshold)
    with patch("torch.optim.AdamW.step", side_effect=AssertionError("training should resume from checkpoints")):
        assert elliptic.benchmark(dataset, output, "test-sha", config, **options) == report
