#!/usr/bin/env bash
# Clone a small healthy repo (e.g. Black or Flask) and set up a venv with
# the repo and pytest installed, so eval/run_live.py can exercise the
# llmtest prioritization loop against it.
#
# Usage: eval/setup_repo.sh <repo_url> <dest_dir>
set -euo pipefail

if [ "$#" -ne 2 ]; then
    echo "Usage: $0 <repo_url> <dest_dir>" >&2
    exit 1
fi

REPO_URL="$1"
DEST_DIR="$2"

if [ -e "$DEST_DIR" ]; then
    echo "Destination '$DEST_DIR' already exists; remove it first." >&2
    exit 1
fi

# Full clone (no --depth) so run_live.py can walk recent history.
git clone "$REPO_URL" "$DEST_DIR"

PYTHON="$(command -v python3 || command -v python)"
"$PYTHON" -m venv "$DEST_DIR/.venv"

if [ -f "$DEST_DIR/.venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    source "$DEST_DIR/.venv/bin/activate"
else
    # shellcheck disable=SC1091
    source "$DEST_DIR/.venv/Scripts/activate"
fi

python -m pip install --upgrade pip
python -m pip install -e "$DEST_DIR"
python -m pip install pytest

count_collected() {
    (cd "$DEST_DIR" && pytest --collect-only -q 2>/dev/null | grep -c "::") || true
}

if ! (cd "$DEST_DIR" && pytest --collect-only -q) >/dev/null 2>&1; then
    echo "Initial test collection failed; trying dev extras..." >&2
    python -m pip install -e "$DEST_DIR[d]" >/dev/null 2>&1 \
        || python -m pip install -e "$DEST_DIR[dev]" >/dev/null 2>&1 \
        || true

    if ! (cd "$DEST_DIR" && pytest --collect-only -q) >/dev/null 2>&1; then
        echo "Test collection still failing after installing dev extras." >&2
    fi
fi

echo "Python: $(command -v python)"
echo "Collected tests: $(count_collected)"
