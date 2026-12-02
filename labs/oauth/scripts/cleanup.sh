#!/usr/bin/env bash
set +x
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
MODE=${1:-plan}
[[ "$MODE" == plan || "$MODE" == apply ]] || { echo 'Uso: bash scripts/cleanup.sh [plan|apply]' >&2; exit 1; }
if [[ ! -f .state/resources.json ]] || python3 -c 'import json,sys; sys.exit(not json.load(open(".state/resources.json")).get("cleanup_complete",False))'; then
  echo 'Nenhuma integracao pendente registrada nesta copia.'
else
  [[ -f config/lab.env ]] || { echo 'Restaure config/lab.env e o estado original antes de remover a integracao.' >&2; exit 1; }
  set -a
  source <(sed 's/\r$//' config/lab.env)
  set +a
  python3 scripts/manage.py "$MODE" cleanup
fi
if [[ "$MODE" == apply ]]; then
  python3 scripts/prepare_env.py cleanup
else
  python3 scripts/prepare_env.py cleanup --dry-run
fi
