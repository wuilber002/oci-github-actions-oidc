#!/usr/bin/env bash
set +x
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
exec python3 scripts/prepare_env.py "$@"
