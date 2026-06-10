import os
import subprocess
from pathlib import Path

from . import claude, gitdiff
from .config import load_config


def repo_env(repo_path: str) -> dict:
    env = os.environ.copy()
    repo_abspath = str(Path(repo_path).resolve())
    env["PYTHONPATH"] = os.pathsep.join(p for p in (repo_abspath, env.get("PYTHONPATH")) if p)
    return env

SELECT_INSTRUCTION = (
    "Given this code diff and this list of existing pytest node IDs, "
    "return ONLY a JSON array ordered MOST-likely-to-break first. Each "
    'element: {"test_id": str, "reason": str}. Include every provided '
    "test id exactly once."
)


def collect_tests(repo_path, config) -> list[str]:
    result = subprocess.run(
        [*config.test_command.split(), "--collect-only", "-q"],
        cwd=repo_path,
        capture_output=True,
        text=True,
        env=repo_env(repo_path),
    )

    test_ids = []
    for line in result.stdout.splitlines():
        line = line.strip()
        if "::" in line and not line.startswith(("=", "<")):
            test_ids.append(line)
    return test_ids


def select_tests(diff, test_ids, config) -> dict:
    context = diff + "\n\n--- TEST IDS ---\n" + "\n".join(test_ids)
    raw_ranking = claude.ask_json(SELECT_INSTRUCTION, context=context, model=config.model)

    if not isinstance(raw_ranking, list):
        raw_ranking = []

    valid_ids = set(test_ids)
    seen = set()
    ranking = []

    for item in raw_ranking:
        if not isinstance(item, dict):
            continue
        test_id = item.get("test_id")
        if test_id in valid_ids and test_id not in seen:
            ranking.append({"test_id": test_id, "reason": item.get("reason", "")})
            seen.add(test_id)

    for test_id in test_ids:
        if test_id not in seen:
            ranking.append({"test_id": test_id, "reason": ""})
            seen.add(test_id)

    selected = [item["test_id"] for item in ranking[: config.num_tests]]

    return {"ranking": ranking, "selected": selected, "all_test_ids": test_ids}


def prioritize_and_run(repo_path, base_ref="HEAD~1", head_ref="HEAD", config=None) -> dict:
    config = config or load_config(repo_path)

    diff = gitdiff.get_diff(repo_path, base_ref, head_ref)
    test_ids = collect_tests(repo_path, config)
    selection = select_tests(diff, test_ids, config)
    selected = selection["selected"]

    result = subprocess.run(
        [*config.test_command.split(), *selected, "-q"],
        cwd=repo_path,
        capture_output=True,
        text=True,
        env=repo_env(repo_path),
    )

    return {
        "selected": selected,
        "ranking": selection["ranking"],
        "all_test_ids": selection["all_test_ids"],
        "result": {
            "returncode": result.returncode,
            "output": result.stdout + result.stderr,
        },
    }
