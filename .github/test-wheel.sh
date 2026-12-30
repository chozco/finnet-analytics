#!/usr/bin/env bash
# Installs the wheel of dist/ in a clean environment of each Python, with the versions of uv.lock, and runs the tests.
# Usage: .github/test-wheel.sh
set -euo pipefail
uv export --quiet --locked --no-emit-project --output-file locked.txt
for version in 3.12 3.13 3.14 3.15; do
  echo "=== Python $version ==="
  rm -rf .venv-test
  uv venv .venv-test --python "$version"
  python=".venv-test/bin/python"
  [[ -x "$python" ]] || python=".venv-test/Scripts/python.exe"
  uv pip install --python .venv-test --only-binary :all: --require-hashes --requirement locked.txt
  uv pip install --python .venv-test --no-deps --only-binary :all: dist/*.whl
  "$python" -m pytest
  "$python" examples/frontier.py
done
