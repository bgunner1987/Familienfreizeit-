#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT_DIR="$PWD"
FF_PYTHON="${FF_TEST_PYTHON:-$ROOT_DIR/.venv-check/bin/python}"
if [ ! -x "$FF_PYTHON" ]; then
  echo "Eigene Testumgebung fehlt. Siehe docs/TESTS.md; kein globales pip verwenden."
  exit 2
fi
"$FF_PYTHON" -m ruff check backend/ff_app custom_components deploy/*.py tests/*.py
PYTHONPATH="$ROOT_DIR/backend" "$FF_PYTHON" -m mypy --config-file pyproject.toml
PYTHONPATH="$ROOT_DIR/backend" "$FF_PYTHON" -m pytest tests --ignore=tests/native034 -q
(
  cd tests/native034
  PYTHONPATH="$PWD" "$FF_PYTHON" -m pytest --confcutdir=tests tests -q
  node --test tests/ui.test.cjs
)
FF_TEST_PYTHON="$FF_PYTHON" NODE_PATH="$ROOT_DIR/tests/frontend/node_modules${NODE_PATH:+:$NODE_PATH}" node tests/frontend_dom.cjs
"$FF_PYTHON" deploy/validate_package.py
