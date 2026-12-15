import json
import sys
from dataclasses import dataclass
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
def test_benchmark_writes_leakage_result(benchmark_module, tmp_path, monkeypatch, validation):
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
    monkeypatch.setattr(module, "split_months", lambda root: ([Path("2024-01.parquet")], [Path("2024-02.parquet")],
                                                              [Path("2024-03.parquet")]))
    table = MagicMock()
    table[0].to_numpy.return_value = np.array([1])
    labels = table.to_pandas.return_value.set_index.return_value.label
    labels.index.to_numpy.return_value = np.array([1])
    labels.eq.return_value.sum.return_value = 1
    monkeypatch.setattr(module, "pq", Mock(read_table=Mock(return_value=table)))
    monkeypatch.setattr(module, "input_digest", lambda files: "digest")
    monkeypatch.setattr(module, "fit_amount_scale", lambda paths: (0.0, 1.0))
    monkeypatch.setattr(module, "fit_gnn", fit_gnn)
    monkeypatch.setattr(module, "fit_xgboost", Mock(return_value=Mock(save_model=lambda path: path.touch())))
    monkeypatch.setattr(module, "read_owners", lambda root: {})
    monkeypatch.setattr(module, "evaluate_split", lambda *args: {"models": {name: {} for name in module.MODEL_NAMES}})
    monkeypatch.setattr(module, "get_registry", Mock())
    module.get_registry.return_value.register.return_value.version = "unit"
    output = tmp_path / "results.json"
    expected = validation["leakage"] if validation else None

    report = module.benchmark(tmp_path, output, "abcdef01234", "unit", TrainingConfig(), progress=lambda _: None)

    assert report["leakage_gate"] == expected
    assert json.loads(output.read_text(encoding="utf-8"))["leakage_gate"] == expected
