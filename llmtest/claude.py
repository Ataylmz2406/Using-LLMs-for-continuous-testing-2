import json
import os
import re
import shutil
import subprocess
from typing import Any

CLAUDE_BIN = shutil.which("claude") or "claude"


def ask(
    instruction: str,
    context: str = "",
    model: str = "haiku",
    cwd: str = ".",
    timeout: int = 600,
    allow_read: bool = False,
) -> str:
    cmd = [CLAUDE_BIN, "-p", instruction, "--model", model]
    if os.environ.get("ANTHROPIC_API_KEY"):
        # --bare only authenticates via ANTHROPIC_API_KEY, not OAuth login.
        cmd.append("--bare")
    if allow_read:
        cmd += ["--allowedTools", "Read", "Grep", "Glob"]

    result = subprocess.run(
        cmd,
        input=context,
        text=True,
        capture_output=True,
        cwd=cwd,
        timeout=timeout,
    )

    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"claude failed: {message}")

    return result.stdout.strip()


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines)
    return text.strip()


def _extract_json_text(text: str) -> str:
    text = _strip_fences(text)
    match = re.search(r"[\[{].*[\]}]", text, re.DOTALL)
    return match.group(0) if match else text


def ask_json(instruction: str, context: str = "", model: str = "haiku", cwd: str = ".") -> Any:
    output = ask(instruction, context=context, model=model, cwd=cwd)
    try:
        return json.loads(_extract_json_text(output))
    except json.JSONDecodeError:
        retry_instruction = instruction + "\n\nReturn ONLY valid JSON, no prose, no markdown."
        output = ask(retry_instruction, context=context, model=model, cwd=cwd)
        return json.loads(_extract_json_text(output))
