import sys
from datetime import UTC, datetime
from types import ModuleType
from unittest.mock import Mock

import numpy as np
import pytest


def test_masked_feature_loss_preserves_history_and_predicts_amount_and_channel():
    torch = pytest.importorskip("torch")
    from vigilia.ml.graph.temporal import CHANNEL_END, CHANNEL_START, FEATURE_NAMES
    from vigilia.ml.training.transaction_gnn import masked_loss

    features = torch.ones((2, len(FEATURE_NAMES)))
    features[0, 0] = 4
    features[0, CHANNEL_START:CHANNEL_END] = 0
    features[0, CHANNEL_START + 1] = 1
    features[0, CHANNEL_END:] = 10
    masked = torch.tensor([True, False])
    model = Mock()
    model.encode.return_value = torch.tensor([[1.], [2.]])
    logits = torch.zeros((1, 1 + CHANNEL_END - CHANNEL_START))
    logits[0, 0] = 3
    logits[0, 2] = 2
    decoder = Mock(return_value=logits)
    loss = masked_loss(model, decoder, features, torch.zeros((2, 1), dtype=torch.long), masked)
    passed = model.encode.call_args.args[0]
    expected = features[0].clone()
    expected[0] = 0
    expected[CHANNEL_START:CHANNEL_END] = 0
    torch.testing.assert_close(passed[0], expected)
    torch.testing.assert_close(passed[1], features[1])
    torch.testing.assert_close(decoder.call_args.args[0], torch.tensor([[1.]]))
    assert loss.item() == pytest.approx(1 + np.log1p((CHANNEL_END - CHANNEL_START - 1) * np.exp(-2)))


def test_training_labels_do_not_treat_unknowns_or_context_as_negatives():
    pytest.importorskip("torch")
    import pandas as pd

    from vigilia.ml.graph.temporal import GraphMonth
    from vigilia.ml.training.transaction_gnn import training_labels

    graph = GraphMonth(pd.DataFrame({"tx_id": [4, 7, 2, 1]}), 1, np.empty(0), np.empty(0))
    labels = pd.Series([1, 1, 0], index=[4, 7, 1])
    assert training_labels(graph, labels).tolist() == [-1, 1, -1, 0]


def test_alert_budget_uses_stable_order_and_all_ground_truth_positives(monkeypatch):
    from vigilia.ml.training.transaction_evaluation import alert_metrics

    metrics = ModuleType("sklearn.metrics")
    metrics.average_precision_score = Mock(return_value=0.5)
    metrics.roc_auc_score = Mock(return_value=0.625)
    monkeypatch.setitem(sys.modules, "sklearn.metrics", metrics)
    truth = np.array([True, False, True, False])
    scores = np.array([1., 1., 0., 0.])
    assert alert_metrics(truth, scores, 1) == {"pr_auc": 0.5, "roc_auc": 0.625, "recall_at_budget": 0.5, "alerts": 1}
    for metric in (metrics.average_precision_score, metrics.roc_auc_score):
        passed_truth, passed_scores = metric.call_args.args
        assert passed_truth is truth and passed_scores is scores
    assert alert_metrics(truth, scores, 3, abstain=True)["recall_at_budget"] == 0.5
    assert alert_metrics(truth, scores, 3)["recall_at_budget"] == 1
    assert alert_metrics(truth, np.zeros_like(scores), 3, abstain=True)["alerts"] == 0


@pytest.mark.parametrize(("label", "pr_auc", "recall"), [(False, None, None), (True, 1.0, 0.5)])
def test_alert_metrics_returns_null_roc_auc_for_single_class(monkeypatch, label, pr_auc, recall):
    from vigilia.ml.training.transaction_evaluation import alert_metrics

    metrics = ModuleType("sklearn.metrics")
    metrics.average_precision_score = Mock(return_value=1.0)
    metrics.roc_auc_score = Mock(side_effect=AssertionError("ROC-AUC requires two classes"))
    monkeypatch.setitem(sys.modules, "sklearn.metrics", metrics)

    truth = np.full(4, label)
    assert alert_metrics(truth, np.arange(4), 2) == {
        "pr_auc": pr_auc, "roc_auc": None, "recall_at_budget": recall, "alerts": 2,
    }


def test_rules_credit_only_the_triggering_transaction():
    from vigilia.ml.training.transaction_evaluation import replay_rules

    rows = Mock()
    rows.itertuples.return_value = [
        (i, datetime(2024, 2, i, tzinfo=UTC), i + 3, 10, 400_000, "cash_deposit") for i in range(1, 4)
    ]
    assert replay_rules(rows, {10: 100}).tolist() == [0, 0, 50]
