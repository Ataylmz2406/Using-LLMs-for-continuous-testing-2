#!/usr/bin/env python3
"""Run llmtest's prioritize.select_tests once per SWE-bench Verified instance.

This is the expensive LLM pass: for each instance it builds the candidate
test pool from FAIL_TO_PASS / PASS_TO_PASS, asks Claude to rank the pool
against the gold patch diff, and writes one JSON line per instance to
--out. Resumable: instances already present in --out are skipped, and new
results are appended.

Requires: pip install datasets
"""

import argparse
import json
import random
import sys
from pathlib import Path

from datasets import load_dataset

from llmtest import prioritize
from llmtest.config import Config


def _load_done_ids(out_path: Path) -> set[str]:
    done = set()
    if not out_path.exists():
        return done

    with out_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            instance_id = row.get("instance_id")
            if instance_id:
                done.add(instance_id)

    return done


def _build_pool(fail: list[str], pass_: list[str], max_pool: int, instance_id: str) -> list[str]:
    fail_set = set(fail)
    remaining_pass = [t for t in dict.fromkeys(pass_) if t not in fail_set]

    rng = random.Random(instance_id)
    slots = max(0, max_pool - len(fail_set))
    sampled_pass = rng.sample(remaining_pass, min(slots, len(remaining_pass)))

    return list(dict.fromkeys(fail)) + sampled_pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=50, help="Process the first N instances")
    parser.add_argument("--model", default="sonnet", help="Claude model to use")
    parser.add_argument("--max-pool", type=int, default=300, help="Max test pool size shown to the model")
    parser.add_argument("--out", default="rankings.jsonl", help="Output JSONL file")
    args = parser.parse_args()

    out_path = Path(args.out)
    done_ids = _load_done_ids(out_path)
    if done_ids:
        print(f"Resuming: {len(done_ids)} instance(s) already done, will skip them.")

    print("Loading SWE-bench_Verified...")
    ds = load_dataset("princeton-nlp/SWE-bench_Verified", split="test")

    config = Config(model=args.model)

    rows = ds.select(range(min(args.limit, len(ds))))
    total = len(rows)

    with out_path.open("a", encoding="utf-8") as out_f:
        for i, row in enumerate(rows, start=1):
            instance_id = row["instance_id"]

            if instance_id in done_ids:
                continue

            try:
                fail = json.loads(row["FAIL_TO_PASS"])
                pass_ = json.loads(row["PASS_TO_PASS"])
                pool = list(dict.fromkeys(fail + pass_))

                if not fail or not pool:
                    print(f"{i}/{total} {instance_id} SKIP (fail={len(fail)}, pool={len(pool)})")
                    continue

                if len(pool) > args.max_pool:
                    pool = _build_pool(fail, pass_, args.max_pool, instance_id)

                diff = row["patch"]

                ranking = prioritize.select_tests(diff, pool, config)["ranking"]

                result = {
                    "instance_id": instance_id,
                    "repo": row["repo"],
                    "pool": pool,
                    "fail_to_pass": fail,
                    "ranking": ranking,
                }

                out_f.write(json.dumps(result) + "\n")
                out_f.flush()

                print(f"{i}/{total} {instance_id} (pool={len(pool)}, fail={len(fail)})")
            except Exception as exc:
                print(f"{i}/{total} {instance_id} ERROR: {exc}")
                continue

    return 0


if __name__ == "__main__":
    sys.exit(main())
