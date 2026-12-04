import json
from pathlib import Path

from benchmarks.real_llm_harness import (
    generate_distinct_eval_items,
    paired_bootstrap_ci_95,
    parse_numeric_answer,
    summarize_predictions_jsonl,
    wilson_ci_95,
    write_predictions_jsonl,
)


def test_distinct_eval_items_floor_200():
    items = generate_distinct_eval_items(n_items=200, seed=20261203)
    assert len(items) == 200
    prompts = {it["prompt"] for it in items}
    assert len(prompts) == 200


def test_parse_and_ci_and_jsonl_roundtrip(tmp_path: Path):
    s, t = parse_numeric_answer("Reasoning... #### 42")
    assert s == "42" and t == "42"
    lo, hi = wilson_ci_95(100, 200)
    assert 0.4 < lo < 0.5 < hi < 0.6

    boot = paired_bootstrap_ci_95([1, 1, 0, 1] * 50, [0, 1, 0, 0] * 50)
    assert boot["n"] == 200
    assert boot["mean_diff"] > 0.0

    pred_file = tmp_path / "predictions.jsonl"
    recs = [
        {"item_id": f"i{i}", "arm": "a", "correct_strict": i % 2 == 0, "correct_tolerant": True, "latency_ms": 1.0}
        for i in range(10)
    ]
    assert write_predictions_jsonl(pred_file, recs) == 10
    summary = summarize_predictions_jsonl(pred_file)
    assert summary["a"]["n"] == 10
    assert summary["a"]["strict_hits"] == 5
    assert summary["a"]["tolerant_hits"] == 10
