"""Integration tests for the synthetic generator: real worker processes, real
Parquet on disk. No external service is needed, so nothing is skipped.

- the same seed gives byte-identical data whatever the worker count,
- an interrupted run resumes from its finished shards and ends identical,
- a work folder from a different run is refused instead of silently mixed,
- the tiny preset's labelled patterns pass the fidelity checks."""

from __future__ import annotations

import shutil

import pyarrow.parquet as pq
import pytest

from vigilia.ml.synthetic.config import get_preset
from vigilia.ml.synthetic.generate import _check_manifest, generate, run_shards
from vigilia.ml.synthetic.validate import validate

QUIET = {"progress": lambda s: None}


def _tables(out):
    tx = pq.read_table(out / "transactions").to_pandas().sort_values("tx_id").reset_index(drop=True)
    truth = pq.read_table(out / "truth" / "labels_truth.parquet").to_pandas().sort_values("tx_id").reset_index(drop=True)
    acc = pq.read_table(out / "accounts.parquet").to_pandas().sort_values("account_id").reset_index(drop=True)
    return tx, truth, acc


def _assert_same(a, b):
    for x, y in zip(_tables(a), _tables(b), strict=True):
        assert x.equals(y)


@pytest.fixture(scope="module")
def reference(tmp_path_factory):
    out = tmp_path_factory.mktemp("synthetic") / "ref"
    generate(get_preset("tiny"), seed=11, out_dir=out, workers=1, **QUIET)
    return out


def test_worker_count_does_not_change_the_data(reference, tmp_path):
    generate(get_preset("tiny"), seed=11, out_dir=tmp_path / "w3", workers=3, **QUIET)
    _assert_same(reference, tmp_path / "w3")


def test_different_seed_changes_the_data(reference, tmp_path):
    generate(get_preset("tiny"), seed=12, out_dir=tmp_path / "s12", workers=1, **QUIET)
    assert not _tables(reference)[0].equals(_tables(tmp_path / "s12")[0])


def test_interrupted_run_resumes_to_the_same_result(reference, tmp_path):
    cfg, out = get_preset("tiny"), tmp_path / "resumed"
    work = out / "_work"
    work.mkdir(parents=True)
    _check_manifest(work, cfg, 11)
    run_shards(cfg, 11, work, workers=1, progress=lambda s: None)
    done = sorted((work / "shards").glob("part-*.parquet"))
    for p in done[len(done) // 2:]:  # "crash" halfway: drop the later shards
        p.unlink()
    seen = []
    generate(cfg, seed=11, out_dir=out, workers=2, progress=seen.append)
    assert any(s.startswith("resume:") for s in seen)
    _assert_same(reference, out)


def test_work_folder_from_another_run_is_refused(tmp_path):
    work = tmp_path / "x" / "_work"
    work.mkdir(parents=True)
    _check_manifest(work, get_preset("tiny"), 1)
    with pytest.raises(RuntimeError, match="different run"):
        generate(get_preset("tiny"), seed=2, out_dir=tmp_path / "x", workers=1, **QUIET)
    shutil.rmtree(work)


def test_tiny_patterns_pass_fidelity(reference):
    fid = validate(reference, run_gate=False, **QUIET)["fidelity"]
    assert fid["passed"], fid


def test_dev_dataset_passes_leakage_and_fidelity_gates(tmp_path):
    out = tmp_path / "dev"
    generate(get_preset("dev"), seed=7, out_dir=out, workers=2, **QUIET)
    res = validate(out, run_gate=True, **QUIET)
    assert res["passed"], res
    assert res["fidelity"]["passed"]
    assert res["leakage"]["passed"]
    assert res["leakage"]["tabular_auc"] <= 0.85
    assert max(res["leakage"]["single_feature_auc"].values()) <= 0.70
