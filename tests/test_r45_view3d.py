from eqtwin.llm.calls import summarize_calls


def _row(n, pin, pout, est_in=100, est_out=20):
    return {"n": n, "stage": "S2", "client": "openai", "prompt_tokens": pin, "completion_tokens": pout,
            "est_in_tokens": est_in, "est_out_tokens": est_out, "n_images": 0, "ok": True, "seconds": 1.0}


def test_usage_by_stage_and_total():
    rows = [_row(1, 2000, 300), _row(2, 1500, 200), dict(_row(3, None, None), stage="S3")]
    usage = summarize_calls(rows)
    for row, expected in [(usage["by_stage"]["S2"], (2, 3500, 500, "measured")),
                          (usage["by_stage"]["S3"], (1, 100, 20, "estimated")),
                          (usage["total"], (3, 3600, 520, "mixed"))]:
        assert (row["calls"], row["in_tokens"], row["out_tokens"], row["tokens"]) == expected
    assert summarize_calls([])["total"]["calls"] == 0
