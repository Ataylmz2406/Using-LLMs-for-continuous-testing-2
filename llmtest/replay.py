import itertools
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import gitdiff, prioritize
from .config import load_config

FAILING_RE = re.compile(r"^(?:FAILED|ERROR)\s+(\S+)")


def _git(cwd, args) -> str:
    result = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def _add_worktree(repo_path, worktree_path, ref) -> None:
    _git(repo_path, ["worktree", "add", "--detach", str(worktree_path), ref])


def _remove_worktree(repo_path, worktree_path) -> None:
    result = subprocess.run(
        ["git", "-C", str(repo_path), "worktree", "remove", "--force", str(worktree_path)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        shutil.rmtree(worktree_path, ignore_errors=True)
        subprocess.run(
            ["git", "-C", str(repo_path), "worktree", "prune"],
            capture_output=True,
            text=True,
        )


def _parse_failing_ids(output: str) -> set[str]:
    failing = set()
    for line in output.splitlines():
        match = FAILING_RE.match(line.strip())
        if match:
            failing.add(match.group(1))
    return failing


def _run_full_suite(worktree_path, config) -> set[str]:
    result = subprocess.run(
        [*config.test_command.split(), "-q"],
        cwd=str(worktree_path),
        capture_output=True,
        text=True,
    )
    return _parse_failing_ids(result.stdout + result.stderr)


def _summarize(rows: list[dict]) -> dict:
    breaking = [r for r in rows if r["n_failures"] > 0]

    sum_failures = sum(r["n_failures"] for r in breaking)
    sum_caught = sum(r["n_failures_in_selection"] for r in breaking)

    ratios = [r["n_selected"] / r["n_total"] for r in breaking if r["n_total"]]

    return {
        "commits_scored": len(rows),
        "breaking_commits": len(breaking),
        "failure_recall": (sum_caught / sum_failures) if sum_failures else None,
        "pct_caught": (
            sum(1 for r in breaking if r["caught"]) / len(breaking) if breaking else None
        ),
        "avg_tests_run_ratio": (sum(ratios) / len(ratios)) if ratios else None,
    }


def _fmt_pct(value) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _print_summary(summary: dict) -> None:
    print("Replay summary")
    print(f"  commits scored:      {summary['commits_scored']}")
    print(f"  breaking commits:    {summary['breaking_commits']}")
    print(f"  pct caught:          {_fmt_pct(summary['pct_caught'])}")
    print(f"  failure recall:      {_fmt_pct(summary['failure_recall'])}")
    print(f"  avg tests-run ratio: {_fmt_pct(summary['avg_tests_run_ratio'])}")


def replay(repo_path, ref, config=None, max_commits=None, out_path="llmtest_replay.json") -> dict:
    config = config or load_config(repo_path)
    repo_path = str(Path(repo_path).resolve())

    worktree_path = Path(tempfile.mkdtemp(prefix="llmtest_replay_"))
    _add_worktree(repo_path, worktree_path, ref)

    try:
        commits = gitdiff.iter_commits(repo_path, ref)
        if max_commits is not None:
            commits = itertools.islice(commits, max_commits)

        rows = []
        for commit_sha, parent_ref in commits:
            diff = gitdiff.get_diff(str(worktree_path), parent_ref, commit_sha)

            _git(worktree_path, ["checkout", "-f", commit_sha])

            test_ids = prioritize.collect_tests(str(worktree_path), config)
            selection = prioritize.select_tests(diff, test_ids, config)
            selected = set(selection["selected"])

            failing_ids = _run_full_suite(worktree_path, config)

            n_total = len(test_ids)
            n_selected = len(selected)
            n_failures = len(failing_ids)
            failures_in_selection = failing_ids & selected
            n_failures_in_selection = len(failures_in_selection)

            rows.append({
                "commit": commit_sha,
                "parent": parent_ref,
                "n_total": n_total,
                "n_selected": n_selected,
                "selected": selection["selected"],
                "n_failures": n_failures,
                "failing_ids": sorted(failing_ids),
                "n_failures_in_selection": n_failures_in_selection,
                "caught": n_failures_in_selection >= 1,
                "full_recall": failing_ids.issubset(selected),
            })

        summary = _summarize(rows)
        result = {"commits": rows, "summary": summary}

        Path(out_path).write_text(json.dumps(result, indent=2), encoding="utf-8")
        _print_summary(summary)

        return result
    finally:
        _remove_worktree(repo_path, worktree_path)
