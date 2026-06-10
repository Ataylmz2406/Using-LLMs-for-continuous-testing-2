# llmtest

Use Claude to generate tests for your changes and to pick which existing
tests are most likely to catch a regression — before you push.

## How it works

- `llmtest generate` — looks at the diff between two refs, asks Claude to
  write a pytest file covering the changed behavior, runs it, and (if it
  fails to even collect) gives Claude one chance to repair imports/setup.
- `llmtest prioritize` — looks at the diff, collects all existing pytest
  node IDs, asks Claude to rank them by how likely they are to break, and
  runs only the top `num_tests`.
- `llmtest replay` — replays `prioritize`'s selection logic over the history
  of a branch (in a throwaway `git worktree`) and reports how often the
  selection would have caught real regressions, plus how much test time it
  would have saved.
- `llmtest install-hook` — installs a `pre-push` git hook that runs
  `generate` or `prioritize` and blocks the push on failure.

## Requirements

- **Python 3.11+** (standard library only — no third-party Python
  dependencies)
- **git**, available on `PATH`
- **pytest** (or whatever you set `test_command` to) installed in the
  project you're running `llmtest` against
- **[Claude Code CLI](https://docs.claude.com/en/docs/claude-code)**
  (`claude`), available on `PATH` and logged in (`claude /login`) — `llmtest`
  shells out to `claude -p ... --bare` to talk to the model

## Install

From this directory:

```bash
pip install -e .
```

This installs the `llmtest` console script (entry point
`llmtest.cli:main`).

## Configuration

Optional `.llmtest.toml` at the root of the repo you're analyzing. Any
keys you omit fall back to the defaults below:

```toml
model = "haiku"           # Claude model to use
num_tests = 3              # how many tests `prioritize` runs
test_command = "pytest"    # how to invoke your test runner
source_globs = ["**/*.py"]
test_globs = ["tests/**/*.py"]
```

## Usage

All commands take `--repo` (default `.`). `generate` and `prioritize` also
take `--base` (default `HEAD~1`) and `--head` (default `HEAD`).

### Generate tests for the latest change

```bash
llmtest generate
```

Writes the generated test to `.llmtest/generated/test_generated.py`, runs
it, and exits non-zero if it fails.

### Run the tests most likely to catch a regression

```bash
llmtest prioritize
```

Prints the selected test IDs with Claude's reasoning, runs them, and exits
non-zero if any fail.

### Cover everything in an upcoming push

By default `--base HEAD~1` only covers the last commit. To cover everything
that would be pushed (all commits ahead of the upstream branch), use the
upstream tracking ref:

```bash
llmtest prioritize --base @{u}
```

### Install a pre-push hook

```bash
llmtest install-hook --mode prioritize   # or --mode generate
```

Writes an executable `.git/hooks/pre-push` that runs
`llmtest <mode> --base HEAD~1 --head HEAD` and aborts the push if it exits
non-zero.

### Replay history to evaluate the prioritizer

```bash
llmtest replay --ref main --max-commits 50 --out llmtest_replay.json
```

Walks the commits on `main` (oldest first) in a separate git worktree,
scores how often the `prioritize` selection would have caught a real test
failure, and writes per-commit details plus a summary to
`llmtest_replay.json`. Your working tree is never touched.
