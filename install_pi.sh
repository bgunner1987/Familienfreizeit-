#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec python3 deploy/install_pi.py "$@"
