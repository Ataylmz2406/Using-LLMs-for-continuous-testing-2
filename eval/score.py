#!/usr/bin/env python3
"""Score the rankings produced by eval/run_swebench.py.

Pure offline scoring: no LLM calls, no repo checkout. For each K, computes
the LLM's recall and "caught at least one" rate over the top-K of the
ranking, the cost (K / pool size), and a random-baseline recall averaged
over several samples.
"""

import argparse
import json
import random
import statistics
import sys
from pathlib import Path


def _load_rows(rankings_path: Path) -> list[dict]:
    rows = []
    with rankings_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def _score_row(row: dict, k: int, seeds: int) -> dict:
    pool = row["pool"]
    fail = set(row["fail_to_pass"])
    ranking = row["ranking"]

    top_k_ids = {item["test_id"] for item in ranking[:k]}
    llm_hits = fail & top_k_ids

    llm_recall = len(llm_hits) / len(fail)
    llm_caught = 1.0 if llm_hits else 0.0
    cost = k / len(pool) if pool else 0.0

    sample_size = min(k, len(pool))
    rand_recalls = []
    for seed in range(seeds):
        rng = random.Random(f"{row['instance_id']}-{k}-{seed}")
        sampled = set(rng.sample(pool, sample_size)) if sample_size else set()
        rand_recalls.append(len(fail & sampled) / len(fail))
    rand_recall = statistics.mean(rand_recalls)

    return {
        "pool_size": len(pool),
        "fail_size": len(fail),
        "llm_recall": llm_recall,
        "llm_caught": llm_caught,
        "rand_recall": rand_recall,
        "cost": cost,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rankings", default="rankings.jsonl", help="Input JSONL from run_swebench.py")
    parser.add_argument("--k", default="3,5,10,20", help="Comma-separated list of K values")
    parser.add_argument("--seeds", type=int, default=5, help="Random-baseline samples per instance")
    parser.add_argument("--out", default="metrics.json", help="Output JSON file")
    args = parser.parse_args()

    ks = [int(k.strip()) for k in args.k.split(",") if k.strip()]

    rankings_path = Path(args.rankings)
    rows = _load_rows(rankings_path)
    scored_rows = [row for row in rows if row.get("fail_to_pass")]

    if not scored_rows:
        print(f"No scorable rows (with non-empty fail_to_pass) in {rankings_path}.")
        return 1

    n = len(scored_rows)
    metrics_by_k = {}

    header = f"{'K':>4} {'n':>5} {'avg_pool':>9} {'avg_fail':>9} {'llm_recall':>10} {'llm_caught':>10} {'rand_recall':>11} {'cost':>6}"
    print(header)
    print("-" * len(header))

    for k in ks:
        per_row = [_score_row(row, k, args.seeds) for row in scored_rows]

        avg_pool = statistics.mean(r["pool_size"] for r in per_row)
        avg_fail = statistics.mean(r["fail_size"] for r in per_row)
        llm_recall = statistics.mean(r["llm_recall"] for r in per_row)
        llm_caught = statistics.mean(r["llm_caught"] for r in per_row)
        rand_recall = statistics.mean(r["rand_recall"] for r in per_row)
        cost = statistics.mean(r["cost"] for r in per_row)

        metrics_by_k[str(k)] = {
            "n": n,
            "avg_pool": avg_pool,
            "avg_fail": avg_fail,
            "llm_recall": llm_recall,
            "llm_caught": llm_caught,
            "rand_recall": rand_recall,
            "cost": cost,
        }

        print(
            f"{k:>4} {n:>5} {avg_pool:>9.1f} {avg_fail:>9.2f} "
            f"{llm_recall:>10.3f} {llm_caught:>10.3f} {rand_recall:>11.3f} {cost:>6.3f}"
        )

    headline_k = 10 if 10 in ks else ks[0]
    headline = metrics_by_k[str(headline_k)]
    print()
    print(
        f"LLM recall@{headline_k} = {headline['llm_recall']:.2f} "
        f"vs random {headline['rand_recall']:.2f} "
        f"(running {headline['cost']:.0%} of the suite)"
    )

    out_data = {
        "config": {"n": n, "k": ks, "seeds": args.seeds, "rankings": str(rankings_path)},
        "metrics": metrics_by_k,
    }
    Path(args.out).write_text(json.dumps(out_data, indent=2), encoding="utf-8")
    print(f"\nWrote metrics to {args.out}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
