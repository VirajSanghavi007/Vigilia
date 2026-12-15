import json
import sys
from dataclasses import asdict, dataclass
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import MagicMock, Mock

import numpy as np
import pytest

from vigilia.ml.synthetic.config import get_preset


@dataclass(frozen=True)
class TrainingConfig:
    seed: int = 7


@pytest.fixture
def benchmark_module(monkeypatch):
    torch = Mock()
    torch.inference_mode.return_value = lambda function: function
    training = Mock(TrainingConfig=TrainingConfig)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "vigilia.ml.training.transaction_gnn", training)
    source = Path(__file__).resolve().parents[2] / "src/vigilia/ml/training/benchmark_gnn.py"
    spec = spec_from_file_location("benchmark_under_test", source)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_manifest(root, rows, name="tiny"):
    manifest = {"generator_version": "test", "seed": 7, "config": {"name": name}, "counts": {"transactions": rows}}
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_gnn_dev_preset_spans_one_year_and_fits_the_benchmark_bound():
    preset = get_preset("gnn-dev")
    assert preset.name == "gnn-dev"
    assert preset.n_customers == 800
    assert preset.illicit_rate == 0.005
    assert preset.months == 12


@pytest.mark.parametrize("rows", [0, 500_001, 9_969_914])
def test_benchmark_rejects_out_of_bounds_before_training(benchmark_module, tmp_path, rows):
    write_manifest(tmp_path, rows)
    with pytest.raises(ValueError, match="1 to 500,000 synthetic transactions"):
        benchmark_module.benchmark(tmp_path, tmp_path / "results.json", "abcdef01234", "unit", TrainingConfig())
    benchmark_module.torch.set_num_threads.assert_not_called()


@pytest.mark.parametrize("name", ["tiny", "gnn-dev", "custom"])
def test_benchmark_accepts_row_limit_and_requests_snapshot_at_split(benchmark_module, tmp_path, name):
    write_manifest(tmp_path, 500_000, name)
    months = tmp_path / "transactions"
    months.mkdir()
    for month in range(1, 8):
        (months / f"2024-{month:02}.parquet").touch()
    with pytest.raises(ValueError, match=r"--training-cutoff 2024-05-01"):
        benchmark_module.benchmark(tmp_path, tmp_path / "results.json", "abcdef01234", "unit", TrainingConfig())


@pytest.mark.parametrize(
    "validation",
    [None, {"passed": True, "leakage": None}, {"leakage": {"passed": True}},
     {"passed": False, "leakage": {"passed": False, "tabular_auc": 0.887}}],
)
def test_benchmark_writes_results_and_ignores_old_feature_cache(benchmark_module, tmp_path, monkeypatch, validation):
    write_manifest(tmp_path, 1)
    (tmp_path / "labels").mkdir()
    (tmp_path / "labels" / "investigated_before_2024-02-01.parquet").touch()
    if validation is not None:
        (tmp_path / "reports").mkdir()
        (tmp_path / "reports" / "validation.json").write_text(json.dumps(validation), encoding="utf-8")

    def fit_gnn(paths, scale, labels, config, run_dir, **options):
        run_dir.mkdir(parents=True)
        return Mock()

    module = benchmark_module
    config = TrainingConfig()
    old_key = sha256(json.dumps(asdict(config), sort_keys=True).encode()).hexdigest()[:16]
    legacy = tmp_path / "checkpoints" / "abcdef0" / "unit" / "digest" / old_key
    (legacy / "supervised").mkdir(parents=True)
    (legacy / "supervised" / "supervised-00001.pt").touch()
    (legacy / "xgboost.json").touch()
    monkeypatch.setattr(module, "split_months", lambda root: ([Path("2024-01.parquet")], [Path("2024-02.parquet")],
                                                              [Path("2024-03.parquet")]))
    table = MagicMock()
    table[0].to_numpy.return_value = np.array([1])
    labels = table.to_pandas.return_value.set_index.return_value.label
    labels.index.to_numpy.return_value = np.array([1])
    labels.eq.return_value.sum.return_value = 1
    monkeypatch.setattr(module, "pq", Mock(read_table=Mock(return_value=table)))
    monkeypatch.setattr(module, "input_digest", lambda files: "digest")
    scale = Mock(amount_mean=0.0, amount_std=1.0,
                 history_mean=np.zeros(len(module.HISTORY_FEATURES)), history_std=np.ones(len(module.HISTORY_FEATURES)))
    monkeypatch.setattr(module, "fit_feature_scale", Mock(return_value=scale))
    monkeypatch.setattr(module, "fit_gnn", fit_gnn)
    monkeypatch.setattr(module, "fit_xgboost", Mock(return_value=Mock(save_model=lambda path: path.touch())))
    monkeypatch.setattr(module, "read_owners", lambda root: {})
    monkeypatch.setattr(module, "evaluate_split", lambda *args: {"models": {name: {} for name in module.MODEL_NAMES}})
    monkeypatch.setattr(module, "get_registry", Mock())
    module.get_registry.return_value.register.return_value.version = "unit"
    output = tmp_path / "results.json"
    expected = validation["leakage"] if validation else None

    report = module.benchmark(tmp_path, output, "abcdef01234", "unit", config, progress=lambda _: None)

    assert report["leakage_gate"] == expected
    assert report["features"] == module.FEATURE_NAMES
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert saved["leakage_gate"] == expected
    assert saved["features"] == module.FEATURE_NAMES
    module.fit_feature_scale.assert_called_once_with([Path("2024-01.parquet")])
    module.fit_xgboost.assert_called_once()
    metadata = module.get_registry.return_value.register.call_args.args[3]
    assert metadata.feature_schema["history_mean"] == dict.fromkeys(module.HISTORY_FEATURES, 0.0)
    assert metadata.feature_schema["history_std"] == dict.fromkeys(module.HISTORY_FEATURES, 1.0)

    new_features = ["renamed_amount", *module.FEATURE_NAMES[1:]]
    monkeypatch.setattr(module, "FEATURE_NAMES", new_features)
    changed = module.benchmark(tmp_path, output, "abcdef01234", "unit", config, progress=lambda _: None)
    assert changed["features"] == new_features
    assert module.fit_xgboost.call_count == 2


def test_xgboost_uses_the_full_graph_features_and_previous_month(benchmark_module, monkeypatch):
    module = benchmark_module
    first, second = Path("2024-01.parquet"), Path("2024-02.parquet")
    features = np.arange(3 * len(module.FEATURE_NAMES)).reshape(3, -1)
    monkeypatch.setattr(module, "read_month", Mock(side_effect=[
        Mock(features=features[:1]), Mock(features=features),
    ]))
    monkeypatch.setattr(module, "training_labels", Mock(side_effect=[
        Mock(numpy=lambda: np.array([0])), Mock(numpy=lambda: np.array([-1, -1, 1])),
    ]))
    xgboost = Mock()
    monkeypatch.setitem(sys.modules, "xgboost", xgboost)

    model = module.fit_xgboost([first, second], "scale", "labels", 7, 1)

    assert [call.args for call in module.read_month.call_args_list] == [
        (first, "scale", None), (second, "scale", first),
    ]
    x, y = model.fit.call_args.args
    np.testing.assert_array_equal(x, features[[0, 2]])
    np.testing.assert_array_equal(y, [0, 1])
