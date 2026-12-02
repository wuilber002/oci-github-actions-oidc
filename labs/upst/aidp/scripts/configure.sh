#!/usr/bin/env bash
set +x
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
[[ -f config/lab.env ]] || { echo 'Crie config/lab.env: cp config/lab.env.example config/lab.env; depois edite os valores.' >&2; exit 1; }
command -v python3 >/dev/null || { echo 'Instale python3 dentro do Linux/WSL.' >&2; exit 1; }
set -a
source <(sed 's/\r$//' config/lab.env)
set +a
exec python3 scripts/manage.py "${1:-plan}" configure
