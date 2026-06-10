import argparse
import stat
import sys
import time
from pathlib import Path

from . import generate, prioritize, replay
from .config import load_config

BASE_TIP = (
    "Tip: to cover everything being pushed rather than just the last "
    "commit, pass --base @{u} (the upstream tracking ref)."
)


def _add_common_args(parser):
    parser.add_argument("--repo", default=".", help="Path to the git repository (default: .)")
    parser.add_argument("--base", default="HEAD~1", help="Base ref to diff from (default: HEAD~1)")
    parser.add_argument("--head", default="HEAD", help="Head ref to diff to (default: HEAD)")


def _cmd_generate(args) -> int:
    config = load_config(args.repo)

    start = time.monotonic()
    result = generate.generate_and_run(args.repo, base_ref=args.base, head_ref=args.head, config=config)
    elapsed = time.monotonic() - start

    status = result["status"]
    if status == "no_changes":
        print(f"No changes between {args.base} and {args.head}; nothing to generate.")
        return 0

    print(f"Generated: {result['test_file']}")
    print(f"Status: {status.upper()} ({elapsed:.1f}s)")

    if status != "passed":
        print(result["output"])

    return 0 if status == "passed" else 1


def _cmd_prioritize(args) -> int:
    config = load_config(args.repo)

    start = time.monotonic()
    result = prioritize.prioritize_and_run(args.repo, base_ref=args.base, head_ref=args.head, config=config)
    elapsed = time.monotonic() - start

    selected = result["selected"]
    reasons = {item["test_id"]: item["reason"] for item in result["ranking"]}
    returncode = result["result"]["returncode"]
    status = "PASSED" if returncode == 0 else "FAILED"

    print(f"Ran {len(selected)}/{len(result['all_test_ids'])} test(s) ({elapsed:.1f}s):")
    for test_id in selected:
        reason = reasons.get(test_id, "")
        suffix = f"  ({reason})" if reason else ""
        print(f"  - {test_id}{suffix}")

    print(f"Status: {status}")

    if returncode != 0:
        print(result["result"]["output"])

    return 0 if returncode == 0 else 1


def _cmd_bootstrap(args) -> int:
    config = load_config(args.repo)

    try:
        result = generate.bootstrap_regression_tests(
            args.repo, base_ref=args.base, head_ref=args.head, config=config
        )
    except Exception as exc:
        print(f"bootstrap failed: {exc}")
        return 1

    status = result["status"]

    if status == "skipped_has_tests":
        print("Repo already has tests; bootstrap only runs for repos with no test suite.")
    elif status == "no_changes":
        print(f"No changes between {args.base} and {args.head}; nothing to bootstrap.")
    elif status == "tests_not_green":
        print(f"Generated tests did not pass; left candidate at {result['candidate']}")
        print(result["output"])
    elif status == "added":
        print(f"Added regression test: {result['path']}")
        print(f"Run `git add {result['path']}` and commit it to lock in this regression suite.")

    return 0


def _cmd_install_hook(args) -> int:
    hooks_dir = Path(args.repo) / ".git" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path = hooks_dir / "pre-push"

    script = (
        "#!/bin/sh\n"
        f"llmtest {args.mode} --base HEAD~1 --head HEAD\n"
        "exit $?\n"
    )
    hook_path.write_text(script)
    hook_path.chmod(hook_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    print(f"Installed {args.mode} pre-push hook at {hook_path}")
    return 0


def _cmd_replay(args) -> int:
    config = load_config(args.repo)

    replay.replay(
        args.repo,
        args.ref,
        config=config,
        max_commits=args.max_commits,
        out_path=args.out,
    )

    print(f"Replay results written to {args.out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="llmtest",
        description="Generate and prioritize tests with Claude based on git diffs.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    gen_parser = subparsers.add_parser(
        "generate",
        help="Generate and run new tests for a diff",
        epilog=BASE_TIP,
    )
    _add_common_args(gen_parser)
    gen_parser.set_defaults(func=_cmd_generate)

    prio_parser = subparsers.add_parser(
        "prioritize",
        help="Select and run the existing tests most likely to break",
        epilog=BASE_TIP,
    )
    _add_common_args(prio_parser)
    prio_parser.set_defaults(func=_cmd_prioritize)

    bootstrap_parser = subparsers.add_parser(
        "bootstrap",
        help="Generate a permanent regression test for repos with no existing tests",
        epilog=BASE_TIP,
    )
    _add_common_args(bootstrap_parser)
    bootstrap_parser.set_defaults(func=_cmd_bootstrap)

    hook_parser = subparsers.add_parser("install-hook", help="Install a git pre-push hook")
    hook_parser.add_argument("--repo", default=".", help="Path to the git repository (default: .)")
    hook_parser.add_argument(
        "--mode",
        choices=["prioritize", "generate"],
        default="prioritize",
        help="Which subcommand the hook should run (default: prioritize)",
    )
    hook_parser.set_defaults(func=_cmd_install_hook)

    replay_parser = subparsers.add_parser("replay", help="Replay llmtest across a range of commits")
    replay_parser.add_argument("--repo", default=".", help="Path to the git repository (default: .)")
    replay_parser.add_argument("--ref", default="HEAD", help="Branch or ref to replay (default: HEAD)")
    replay_parser.add_argument(
        "--max-commits", type=int, default=None, help="Limit the number of commits replayed"
    )
    replay_parser.add_argument(
        "--out", default="llmtest_replay.json", help="Output JSON file (default: llmtest_replay.json)"
    )
    replay_parser.set_defaults(func=_cmd_replay)

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
