#!/usr/bin/env bash
# Remove somente um notebook deste laboratorio, pelo caminho exibido no run.
set -euo pipefail
set +x
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
[[ $# == 1 ]] || { echo 'Uso: bash scripts/delete-notebook.sh oidc-upst-lab-RUN_ID-ATTEMPT.ipynb' >&2; exit 1; }
[[ -f config/lab.env ]] || { echo 'config/lab.env ausente.' >&2; exit 1; }
source <(sed 's/\r$//' config/lab.env)
path=$1
[[ "$path" =~ ^oidc-upst-lab-[0-9]+-[0-9]+\.ipynb$ ]] || {
  echo 'Este helper remove apenas notebooks com o nome padrao gerado pelo lab.' >&2; exit 1;
}
uri="https://aidp.${OCI_REGION}.oci.oraclecloud.com/20260430/aiDataPlatforms/${OCI_AIDP_ID}/workspaces/${AIDP_WORKSPACE_KEY}/notebook/api/contents/${path}"
oci_admin() {
  env -u OCI_CLI_USER -u OCI_CLI_FINGERPRINT -u OCI_CLI_TENANCY \
      -u OCI_CLI_REGION -u OCI_CLI_KEY_FILE -u OCI_CLI_SECURITY_TOKEN_FILE \
      -u OCI_CLI_CONFIG_FILE -u OCI_CLI_PROFILE -u OCI_CLI_AUTH \
    oci --config-file "$HOME/.oci/config" --profile "$OCI_ADMIN_PROFILE" \
      --auth "$OCI_ADMIN_AUTH" --region "$OCI_REGION" "$@"
}
oci_admin raw-request --http-method GET --target-uri "$uri" >/dev/null
printf 'Notebook confirmado para exclusao: workspace=%s path=%s\n' "$AIDP_WORKSPACE_KEY" "$path"
oci_admin raw-request --http-method DELETE --target-uri "$uri" >/dev/null
echo 'Notebook removido.'
