import json
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture
def gnn_dependencies_available():
    pytest.importorskip("pandas")
    return pytest.importorskip("torch"), pytest.importorskip("xgboost")


def test_generated_bank_benchmark_registers_models_and_resumes(tmp_path, monkeypatch, gnn_dependencies_available):
    torch, xgboost = gnn_dependencies_available
    import pyarrow.parquet as pq

    from vigilia.ml.graph.temporal import FEATURE_NAMES, HISTORY_FEATURES, split_months
    from vigilia.ml.models.transaction_gnn import TransactionGNN
    from vigilia.ml.registry import get_registry
    from vigilia.ml.synthetic.config import get_preset
    from vigilia.ml.synthetic.generate import generate
    from vigilia.ml.training.benchmark_gnn import MODEL_NAMES, TrainingConfig, benchmark

    monkeypatch.chdir(tmp_path)
    root = tmp_path / "generated"
    cutoff = date(2024, 8, 1)
    generate(get_preset("gnn-dev"), seed=7, out_dir=root, workers=1, training_cutoff=cutoff, progress=lambda _: None)
    snapshot = root / "labels" / f"investigated_before_{cutoff}.parquet"
    training, validation, _ = split_months(root)
    assert cutoff == date.fromisoformat(f"{validation[0].stem}-01")
    matching = set(pq.read_table(snapshot)["tx_id"].to_pylist())
    training_ids = set(pq.read_table(training, columns=["tx_id"])["tx_id"].to_pylist())
    assert matching and matching <= training_ids
    all_labels = pq.read_table(root / "labels" / "labels_investigated.parquet")["tx_id"].to_pylist()
    assert set(all_labels) - training_ids
    truth = set(pq.read_table(root / "truth" / "labels_truth.parquet")["tx_id"].to_pylist())
    monthly_counts = [
        len(truth.intersection(pq.read_table(
            root / "transactions" / f"2024-{month:02d}.parquet", columns=["tx_id"],
        )["tx_id"].to_pylist()))
        for month in range(1, 13)
    ]
    assert min(monthly_counts) >= sum(monthly_counts) / 36

    config = TrainingConfig(hidden=8, epochs=1, ssl_epochs=1)
    output = tmp_path / "results.json"
    args = (root, output, "abcdef01234", "integration", config)
    options = {"budget": 10, "threads": 1, "progress": lambda _: None}
    report = benchmark(*args, **options)
    assert output.exists()
    assert len(report["features"]) == 48
    assert report["features"] == FEATURE_NAMES
    assert set(report["versions"]) == set(MODEL_NAMES[:3])
    assert report["periods"]["test"] == ["2024-11", "2025-01"]
    assert report["leakage_gate"] is None
    for split in report["splits"].values():
        assert 0 < split["positives"] < split["transactions"]
        assert set(split["models"]) == set(MODEL_NAMES)
        for metrics in split["models"].values():
            assert 0 <= metrics["recall_at_budget"] <= 1
            assert 0 < metrics["pr_auc"] <= 1
            assert 0 <= metrics["roc_auc"] <= 1
            assert metrics["alerts"] <= 10
    registry = get_registry()
    for name, version in report["versions"].items():
        artifact = registry.get(name, version)
        assert artifact.metadata.training_data_hash == report["training_data_hash"]
        schema = artifact.metadata.feature_schema
        assert schema["columns"] == report["features"]
        assert set(schema["history_mean"]) == set(schema["history_std"]) == set(HISTORY_FEATURES)
        for split, results in report["splits"].items():
            assert artifact.metadata.metrics[f"{split}_roc_auc"] == results["models"][name]["roc_auc"]
        weights = registry.resolve_weights(artifact)
        if name == MODEL_NAMES[2]:
            model = xgboost.XGBClassifier()
            model.load_model(bytearray(Path(weights).read_bytes()))
            assert model.n_features_in_ == 48
        else:
            model = TransactionGNN(len(FEATURE_NAMES), config.hidden)
            model.load_state_dict(torch.load(weights, weights_only=True))
    validation_report = root / "reports" / "validation.json"
    validation_report.parent.mkdir()
    leakage_gate = {"passed": False, "tabular_auc": 0.887}
    validation_report.write_text(json.dumps({"passed": False, "leakage": leakage_gate}), encoding="utf-8")
    with (
        patch("torch.optim.AdamW.step", side_effect=AssertionError("checkpoint should be reused")),
        patch.object(xgboost.XGBClassifier, "fit", side_effect=AssertionError("XGBoost cache should be reused")),
    ):
        resumed = benchmark(*args, **options)
    assert resumed["splits"] == report["splits"]
    assert json.loads(output.read_text(encoding="utf-8"))["leakage_gate"] == resumed["leakage_gate"] == leakage_gate
