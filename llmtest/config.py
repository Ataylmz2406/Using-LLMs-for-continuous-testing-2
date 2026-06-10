from dataclasses import dataclass, field, fields
from pathlib import Path
import tomllib


@dataclass
class Config:
    model: str = "haiku"
    num_tests: int = 3
    test_command: str = "pytest"
    test_dir: str = "tests"
    source_globs: list[str] = field(default_factory=lambda: ["**/*.py"])
    test_globs: list[str] = field(default_factory=lambda: ["tests/**/*.py"])


def load_config(repo_path: str = ".") -> Config:
    config_path = Path(repo_path) / ".llmtest.toml"

    if not config_path.is_file():
        return Config()

    with config_path.open("rb") as f:
        data = tomllib.load(f)

    valid_keys = {f.name for f in fields(Config)}
    overrides = {k: v for k, v in data.items() if k in valid_keys}

    return Config(**overrides)
