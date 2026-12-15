import json
import subprocess
import sys

import pytest
from tests.elliptic_fixture import write_elliptic


def test_elliptic_cli_runs_both_models(tmp_path):
    for name in ("torch", "pandas", "pyarrow", "sklearn"):
        pytest.importorskip(name)
    data_dir = write_elliptic(tmp_path / "data")
    output = tmp_path / "nested" / "results.json"
    run = subprocess.run(
        [sys.executable, "-m", "vigilia.ml.training.benchmark_elliptic", "--data-dir", str(data_dir),
         "--output", str(output), "--threads", "1", "--epochs", "1", "--hidden", "4"],
        check=True, capture_output=True, text=True, timeout=120,
    )
    report = json.loads(output.read_text(encoding="utf-8"))
    assert set(report["models"]) == {"supervised", "masked_pretrained"}
    assert report["config"]["device"] == "cpu"
    assert "pretrain 4/4 (100%)" in run.stdout
