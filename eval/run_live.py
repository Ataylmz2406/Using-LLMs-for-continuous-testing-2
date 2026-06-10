#!/usr/bin/env python3
"""Fast end-to-end smoke test of the llmtest prioritization loop.

Replays the last N commits of a healthy repo (e.g. Black or Flask),
running `prioritize.select_tests` against the real diff and pool of
collected tests for each one. This validates that the plumbing (diffing,
test collection, Claude calls, test execution) works end to end. It is
NOT an accuracy benchmark -- mainline commits rarely break tests, so
"no failures" here is expected. Real accuracy comes from the SWE-bench
phase.
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

from llmtest import gitdiff, prioritize
from llmtest.config import Config


def _git(repo, args) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def _run_commit(repo, sha, config) -> dict:
    _git(repo, ["checkout", "-q", sha])

    files_changed = gitdiff.changed_files(str(repo), f"{sha}~1", sha)
    diff = gitdiff.get_diff(str(repo), f"{sha}~1", sha)

    start = time.monotonic()
    test_ids = prioritize.collect_tests(str(repo), config)
    selection = prioritize.select_tests(diff, test_ids, config)
    llm_seconds = time.monotonic() - start

    selected = selection["selected"]
    valid_ids = set(test_ids)
    no_hallucinations = all(test_id in valid_ids for test_id in selected)

    result = subprocess.run(
        [*config.test_command.split(), *selected, "-q"],
        cwd=str(repo),
        capture_output=True,
        text=True,
    )

    return {
        "sha": sha[:8],
        "files_changed": len(files_changed),
        "pool_size": len(test_ids),
        "n_selected": len(selected),
        "passed": result.returncode == 0,
        "llm_seconds": llm_seconds,
        "no_hallucinations": no_hallucinations,
    }


def _print_table(rows) -> None:
    header = f"{'SHA':<10} {'files':>6} {'pool':>6} {'selected':>9} {'result':>8} {'llm_s':>7} {'ids ok':>7}"
    print(header)
    print("-" * len(header))

    ok_count = 0
    total_llm_seconds = 0.0

    for row in rows:
        if row.get("error"):
            print(f"{row['sha']:<10} ERROR: {row['error']}")
            continue

        ok_count += 1
        total_llm_seconds += row["llm_seconds"]
        status = "PASS" if row["passed"] else "FAIL"
        ids_ok = "yes" if row["no_hallucinations"] else "NO"
        print(
            f"{row['sha']:<10} {row['files_changed']:>6} {row['pool_size']:>6} "
            f"{row['n_selected']:>9} {status:>8} {row['llm_seconds']:>7.1f} {ids_ok:>7}"
        )

    print("-" * len(header))
    print(f"commits ok: {ok_count}/{len(rows)}")
    print(f"total LLM seconds: {total_llm_seconds:.1f}")
    print()
    print(
        "Note: 'no failures' is expected for mainline commits. This run only "
        "checks that the prioritization plumbing works end to end -- real "
        "accuracy is measured in the SWE-bench phase."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="Path to the cloned repo")
    parser.add_argument("--n", type=int, default=5, help="Number of recent commits to replay")
    parser.add_argument("--k", type=int, default=10, help="Number of tests to select per commit")
    parser.add_argument("--model", default="sonnet", help="Claude model to use")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    config = Config(model=args.model, num_tests=args.k)

    original_ref = _git(repo, ["rev-parse", "--abbrev-ref", "HEAD"])
    if original_ref == "HEAD":
        original_ref = _git(repo, ["rev-parse", "HEAD"])

    shas = _git(repo, ["rev-list", "-n", str(args.n), "HEAD"]).splitlines()

    rows = []
    try:
        for sha in shas:
            try:
                rows.append(_run_commit(repo, sha, config))
            except Exception as exc:
                rows.append({"sha": sha[:8], "error": str(exc)})
    finally:
        _git(repo, ["checkout", "-q", original_ref])

    _print_table(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
