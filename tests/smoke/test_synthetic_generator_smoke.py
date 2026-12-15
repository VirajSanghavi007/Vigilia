"""Smoke test: the synthetic generator builds the tiny preset end to end and
writes every file the loaders and the validator read."""

from __future__ import annotations

import json

import pyarrow.parquet as pq

from vigilia.ml.synthetic.config import get_preset
from vigilia.ml.synthetic.generate import GENERATOR_VERSION, generate
from vigilia.ml.synthetic.validate import validate


def test_tiny_preset_generates_and_validates(tmp_path):
    out = tmp_path / "tiny"
    manifest = generate(get_preset("tiny"), seed=3, out_dir=out, workers=1, progress=lambda s: None)

    assert manifest["generator_version"] == GENERATOR_VERSION
    counts = manifest["counts"]
    assert counts["customers"] == 300 and counts["normal_transactions"] > 1_000
    assert counts["illicit_transactions"] > 0 and counts["patterns"] > 0
    for rel in ("transactions", "customers.parquet", "accounts.parquet",
                "labels/labels_investigated.parquet", "truth/labels_truth.parquet", "truth/patterns.parquet"):
        assert (out / rel).exists(), rel
    assert not (out / "_work").exists(), "scratch shards must be removed after a finished run"
    assert pq.read_table(out / "transactions").num_rows == counts["transactions"]
    truth = set(pq.read_table(out / "truth" / "labels_truth.parquet")["tx_id"].to_pylist())
    for month in range(1, 7):
        tx_ids = pq.read_table(out / "transactions" / f"2024-{month:02d}.parquet", columns=["tx_id"])
        assert truth.intersection(tx_ids["tx_id"].to_pylist())

    result = validate(out, progress=lambda s: None, run_gate=False)
    assert result["passed"]
    assert result["fidelity"]["typologies"], "fidelity must check at least one typology"
    assert json.loads((out / "reports" / "validation.json").read_text(encoding="utf-8"))["leakage"] is None
    assert (out / "reports" / "distribution.md").read_text(encoding="utf-8").strip()
