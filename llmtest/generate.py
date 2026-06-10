import hashlib
import subprocess
from pathlib import Path

from . import claude, gitdiff, prioritize
from .config import Config, load_config

GENERATED_TEST_PATH = ".llmtest/generated/test_generated.py"
CANDIDATE_TEST_PATH = ".llmtest/generated/_candidate.py"

GENERATE_INSTRUCTION = (
    "You are writing pytest tests for ONLY the behavior changed in the "
    "following diff. Import the real modules from this repository. Cover "
    "the new/changed behavior and obvious edge cases. Output ONLY the "
    "complete text of a single pytest test file — no markdown fences, no "
    "explanation. If you use tempfile.NamedTemporaryFile, close the file "
    "handle (or exit its `with` block) before deleting the path, so the "
    "tests pass on Windows."
)

REPAIR_INSTRUCTION = (
    "The pytest test file below failed during collection/import. Fix the "
    "imports and setup so it runs correctly against this repository, "
    "keeping the existing test cases. If the file needs no changes, output "
    "it unchanged verbatim. Output ONLY the complete file's text — no "
    "markdown fences, and no commentary, confirmation, or explanation "
    "before or after the code."
)


def _strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines)
    return text.strip() + "\n"


def _generate_test_code(repo_path: str, diff: str, config: Config) -> str:
    code = claude.ask(
        GENERATE_INSTRUCTION,
        context=diff,
        allow_read=True,
        cwd=repo_path,
        model=config.model,
    )
    return _strip_code_fences(code)


def _run_pytest_file(repo_path: str, file_path, config: Config) -> dict:
    result = subprocess.run(
        [*config.test_command.split(), str(file_path), "-q"],
        cwd=repo_path,
        capture_output=True,
        text=True,
        env=prioritize.repo_env(repo_path),
    )
    output = result.stdout + result.stderr
    # pytest exit codes: 0 = passed, 1 = test failures, >=2 = collection/usage/internal error.
    collection_error = result.returncode not in (0, 1)

    return {
        "returncode": result.returncode,
        "output": output,
        "passed": result.returncode == 0,
        "collection_error": collection_error,
    }


def _is_valid_python(code: str) -> bool:
    try:
        compile(code, "<generated test>", "exec")
        return True
    except SyntaxError:
        return False


def _repair(repo_path: str, code: str, output: str, config: Config) -> str:
    repaired = claude.ask(
        REPAIR_INSTRUCTION,
        context=f"Test file:\n\n{code}\n\nPytest output:\n\n{output}",
        allow_read=True,
        cwd=repo_path,
        model=config.model,
    )
    repaired = _strip_code_fences(repaired)

    # If the model responded with prose instead of code, keep the original
    # rather than overwriting a valid file with something uncollectable.
    return repaired if _is_valid_python(repaired) else code


def has_existing_tests(repo_path: str, config: Config) -> bool:
    return len(prioritize.collect_tests(repo_path, config)) > 0


def generate_and_run(repo_path, base_ref="HEAD~1", head_ref="HEAD", config=None) -> dict:
    config = config or load_config(repo_path)

    diff = gitdiff.get_diff(repo_path, base_ref, head_ref)
    if not diff.strip():
        return {"status": "no_changes"}

    code = _generate_test_code(repo_path, diff, config)

    test_path = Path(repo_path) / GENERATED_TEST_PATH
    test_path.parent.mkdir(parents=True, exist_ok=True)
    test_path.write_text(code, encoding="utf-8")

    result = _run_pytest_file(repo_path, GENERATED_TEST_PATH, config)

    if result["collection_error"]:
        code = _repair(repo_path, code, result["output"], config)
        test_path.write_text(code, encoding="utf-8")
        result = _run_pytest_file(repo_path, GENERATED_TEST_PATH, config)

    if result["passed"]:
        status = "passed"
    elif result["collection_error"]:
        status = "error"
    else:
        status = "failed"

    return {"status": status, "test_file": str(test_path), "output": result["output"]}


def _is_test_file(path: str) -> bool:
    name = Path(path).name
    return name.startswith("test_") or name.endswith("_test.py")


def bootstrap_regression_tests(repo_path, base_ref="HEAD~1", head_ref="HEAD", config=None) -> dict:
    config = config or load_config(repo_path)

    if has_existing_tests(repo_path, config):
        return {"status": "skipped_has_tests"}

    diff = gitdiff.get_diff(repo_path, base_ref, head_ref)
    if not diff.strip():
        return {"status": "no_changes"}

    code = _generate_test_code(repo_path, diff, config)

    candidate_path = Path(repo_path) / CANDIDATE_TEST_PATH
    candidate_path.parent.mkdir(parents=True, exist_ok=True)
    candidate_path.write_text(code, encoding="utf-8")

    result = _run_pytest_file(repo_path, CANDIDATE_TEST_PATH, config)

    if result["collection_error"]:
        code = _repair(repo_path, code, result["output"], config)
        candidate_path.write_text(code, encoding="utf-8")
        result = _run_pytest_file(repo_path, CANDIDATE_TEST_PATH, config)

    if not result["passed"]:
        return {
            "status": "tests_not_green",
            "candidate": str(candidate_path),
            "output": result["output"],
        }

    changed = gitdiff.changed_files(repo_path, base_ref, head_ref)
    source_file = next(
        (f for f in changed if f.endswith(".py") and not _is_test_file(f)), None
    )
    stem = Path(source_file).stem if source_file else "changes"
    base_name = f"test_{stem}"

    test_dir = Path(repo_path) / config.test_dir
    dest_name = f"{base_name}.py"
    if (test_dir / dest_name).exists():
        suffix = hashlib.sha1(diff.encode("utf-8")).hexdigest()[:6]
        dest_name = f"{base_name}_{suffix}.py"

    test_dir.mkdir(parents=True, exist_ok=True)
    (test_dir / dest_name).write_text(code, encoding="utf-8")
    candidate_path.unlink()

    return {"status": "added", "path": f"{config.test_dir}/{dest_name}"}
