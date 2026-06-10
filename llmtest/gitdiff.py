import subprocess
from typing import Iterator

EMPTY_TREE_SHA = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def _run_git(repo_path: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo_path), *args],
        capture_output=True,
        text=True,
    )


def _git(repo_path: str, args: list[str]) -> str:
    result = _run_git(repo_path, args)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def _ref_exists(repo_path: str, ref: str) -> bool:
    result = _run_git(repo_path, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"])
    return result.returncode == 0


def _resolve_base(repo_path: str, base_ref: str) -> str:
    return base_ref if _ref_exists(repo_path, base_ref) else EMPTY_TREE_SHA


def get_diff(repo_path: str, base_ref: str = "HEAD~1", head_ref: str = "HEAD") -> str:
    base = _resolve_base(repo_path, base_ref)
    return _git(repo_path, ["diff", f"{base}..{head_ref}"])


def changed_files(repo_path: str, base_ref: str = "HEAD~1", head_ref: str = "HEAD") -> list[str]:
    base = _resolve_base(repo_path, base_ref)
    output = _git(repo_path, ["diff", "--name-only", f"{base}..{head_ref}"])
    return output.splitlines() if output else []


def iter_commits(repo_path: str, ref: str) -> Iterator[tuple[str, str]]:
    output = _git(repo_path, ["rev-list", "--reverse", "--first-parent", ref])
    if not output:
        return
    for sha in output.splitlines():
        yield sha, f"{sha}~1"
