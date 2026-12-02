#!/usr/bin/env bash
# Descobrir o principal no Audit e administrar somente a role deste lab no AIDP.
set +x
set -euo pipefail
umask 077

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
MODE=${1:-}
RUN_ID=${2:-}
case "$MODE" in
  plan|apply) [[ $# == 2 && "$RUN_ID" =~ ^[0-9]+$ ]] || { echo 'Uso: bash scripts/workspace-access.sh [plan|apply] RUN_ID' >&2; exit 1; } ;;
  cleanup-plan|cleanup-apply) [[ $# == 1 ]] || { echo 'Uso: bash scripts/workspace-access.sh [cleanup-plan|cleanup-apply]' >&2; exit 1; } ;;
  delete-notebook)
    [[ $# == 2 && "$RUN_ID" =~ ^[A-Za-z0-9_./-]+\.ipynb$ && "$RUN_ID" != /* &&
       "$RUN_ID" != *..* && "$RUN_ID" != *//* ]] ||
      { echo 'Uso: bash scripts/workspace-access.sh delete-notebook Shared/nome.ipynb' >&2; exit 1; } ;;
  *) echo 'Uso: bash scripts/workspace-access.sh [plan|apply] RUN_ID | [cleanup-plan|cleanup-apply] | delete-notebook CAMINHO' >&2; exit 1 ;;
esac
fail() { printf 'ERRO: %s\n' "$*" >&2; exit 1; }
for tool in oci gh jq sed sha256sum; do
  command -v "$tool" >/dev/null || fail "Instale $tool antes de continuar."
done
[[ -f config/lab.env && -f .generated/context.json && -f .state/resources.json ]] ||
  fail 'Use a pasta original do apply, com config/lab.env, .generated e .state preservados.'
source <(sed 's/\r$//' config/lab.env)
for name in GITHUB_REPOSITORY GITHUB_BRANCH OCI_REGION OCI_COMPARTMENT_OCID OCI_AIDP_ID AIDP_WORKSPACE_KEY OCI_ADMIN_PROFILE OCI_ADMIN_AUTH; do
  [[ -n "${!name:-}" ]] || fail "Preencha $name em config/lab.env."
done
[[ "$AIDP_WORKSPACE_KEY" =~ ^[A-Za-z0-9_-]+$ ]] || fail 'AIDP_WORKSPACE_KEY invalida.'
[[ "$OCI_AIDP_ID" == ocid1.* && "$OCI_COMPARTMENT_OCID" == ocid1.compartment.* ]] || fail 'OCIDs do AIDP ou compartment invalidos.'
CONTEXT_SHA256=$(jq -Sc . .generated/context.json | sha256sum | cut -d ' ' -f 1)
jq -e --arg hash "$CONTEXT_SHA256" '.context_sha256 == $hash and .cleanup_complete != true' .state/resources.json >/dev/null ||
  fail 'O estado da integracao nao corresponde ao contexto ou ja foi limpo.'
jq -e --arg repo "$GITHUB_REPOSITORY" --arg branch "$GITHUB_BRANCH" \
  --arg region "$OCI_REGION" --arg compartment "$OCI_COMPARTMENT_OCID" --arg aidp "$OCI_AIDP_ID" \
  '.repository == $repo and .branch == $branch and .region == $region and .compartment_ocid == $compartment and .aidp_id == $aidp' \
  .generated/context.json >/dev/null || fail 'lab.env aponta para outro repositorio, branch, regiao, compartment ou AIDP.'

oci_admin() {
  env -u OCI_CLI_USER -u OCI_CLI_FINGERPRINT -u OCI_CLI_TENANCY \
      -u OCI_CLI_REGION -u OCI_CLI_KEY_FILE -u OCI_CLI_SECURITY_TOKEN_FILE \
      -u OCI_CLI_CONFIG_FILE -u OCI_CLI_PROFILE -u OCI_CLI_AUTH \
    oci --config-file "$HOME/.oci/config" --profile "$OCI_ADMIN_PROFILE" \
        --auth "$OCI_ADMIN_AUTH" --region "$OCI_REGION" --output json "$@"
}
STATE=.state/aidp-workspace-access.json
ROLE_RESPONSE=.state/aidp-role.json
AIDP_BASE="https://aidp.${OCI_REGION}.oci.oraclecloud.com/20260430/aiDataPlatforms/${OCI_AIDP_ID}"
RESPONSE=.generated/aidp-workspace-response.json
http_ok() { jq -e '(.status | tostring | test("^20[0-9]"))' "$1" >/dev/null; }
aidp_call() {
  local stage=$1
  shift
  if ! oci_admin raw-request "$@" > "$RESPONSE"; then
    fail "$stage falhou. Preserve .state e confira o erro da OCI CLI."
  fi
  http_ok "$RESPONSE" || fail "$stage retornou HTTP diferente de 2xx. Confira $RESPONSE; preserve .state."
}
mark() {
  jq --arg key "$1" '.[$key] = true' "$STATE" > .state/aidp-workspace-access.tmp
  mv -- .state/aidp-workspace-access.tmp "$STATE"
}

if [[ "$MODE" == delete-notebook ]]; then
  aidp_call 'Exclusao do notebook' --http-method DELETE \
    --target-uri "$AIDP_BASE/workspaces/$AIDP_WORKSPACE_KEY/notebook/api/contents/$RUN_ID"
  printf 'Notebook removido: %s\n' "$RUN_ID"
  exit 0
fi

if [[ "$MODE" == plan || "$MODE" == apply ]]; then
  if ! gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" \
      --json createdAt,updatedAt,event,headBranch,status,workflowName > .generated/aidp-run.json; then
    fail "Nao foi possivel consultar o run $RUN_ID no GitHub."
  fi
  jq -e --arg branch "$GITHUB_BRANCH" \
    '.event == "workflow_dispatch" and .headBranch == $branch and .status == "completed" and
     .workflowName == "OCI RPST for AIDP" and (.createdAt | type == "string") and (.updatedAt | type == "string")' \
    .generated/aidp-run.json >/dev/null || fail 'O run deve estar concluido e pertencer ao workflow AIDP na branch configurada.'
  START=$(jq -r .createdAt .generated/aidp-run.json)
  END=$(jq -r .updatedAt .generated/aidp-run.json)
  if ! oci_admin audit event list --compartment-id "$OCI_COMPARTMENT_OCID" \
      --start-time "$START" --end-time "$END" --all > .generated/aidp-audit.json; then
    fail 'Consulta Audit falhou. Confira o profile administrativo e repita o mesmo comando.'
  fi
  PRINCIPAL=$(jq -r --arg aidp "$OCI_AIDP_ID" '
    [.data[] | select(.data."event-name" == "ListAiDataPlatformWorkspaces")
     | select(.data.response.status == "200")
     | select((.data.request.path // "") | contains($aidp))
     | .data.identity."principal-id"] | unique
    | if length == 1 then .[0] else "" end' .generated/aidp-audit.json) ||
    fail 'Nao foi possivel ler os eventos Audit. Confira .generated/aidp-audit.json.'
  [[ "$PRINCIPAL" == ocid1.identityfederateddomainapp.* ]] ||
    fail 'Audit sem um principal federado unico nesta execucao. Aguarde e repita o plan; nao conceda acesso ainda.'
  printf 'Principal federado: %s\n' "$PRINCIPAL"
  printf 'AIDP: %s | Workspace: %s | Run: %s\n' "$OCI_AIDP_ID" "$AIDP_WORKSPACE_KEY" "$RUN_ID"
  if [[ "$MODE" == plan ]]; then
    echo 'Plan concluido. Nenhuma role ou permissao foi criada.'
    echo "Para conceder USER: bash scripts/workspace-access.sh apply $RUN_ID"
    exit 0
  fi

  if [[ -f "$STATE" ]]; then
    jq -e --arg hash "$CONTEXT_SHA256" --arg principal "$PRINCIPAL" \
      --arg workspace "$AIDP_WORKSPACE_KEY" \
      '.context_sha256 == $hash and .principal == $principal and .workspace_key == $workspace and .role_deleted != true' \
      "$STATE" >/dev/null || fail 'O estado da role pertence a outra configuracao. Revise .state antes de continuar.'
  else
    [[ ! -e "$ROLE_RESPONSE" ]] || fail 'Existe uma role anterior em .state/aidp-role.json. Limpe-a antes de criar outra.'
    ROLE_NAME="github_rpst_aidp_$(date -u +%Y%m%d_%H%M%S)_${RUN_ID}"
    jq -n --arg name "$ROLE_NAME" \
      '{displayName:$name,description:"Role temporaria do laboratorio RPST AIDP"}' > .generated/aidp-role-create.json
    echo 'Criando role exclusiva do laboratorio...'
    aidp_call 'Criacao da role' --http-method POST --target-uri "$AIDP_BASE/roles" \
      --request-headers '{"Content-Type":"application/json"}' \
      --request-body file://.generated/aidp-role-create.json
    cp -- "$RESPONSE" "$ROLE_RESPONSE"
    ROLE_KEY=$(jq -er '.data.key' "$RESPONSE") || fail 'A resposta da role nao contem key. Confira .generated/aidp-workspace-response.json.'
    jq -n --arg hash "$CONTEXT_SHA256" --arg repo "$GITHUB_REPOSITORY" \
      --arg aidp "$OCI_AIDP_ID" --arg workspace "$AIDP_WORKSPACE_KEY" \
      --arg run "$RUN_ID" --arg principal "$PRINCIPAL" --arg role "$ROLE_KEY" --arg name "$ROLE_NAME" \
      '{context_sha256:$hash,repository:$repo,aidp_id:$aidp,workspace_key:$workspace,run_id:$run,
        principal:$principal,role_key:$role,role_name:$name,member_added:false,grant_added:false,
        grant_revoked:false,member_removed:false,role_deleted:false}' > "$STATE"
  fi
  ROLE_KEY=$(jq -er '.role_key' "$STATE")
  ROLE_NAME=$(jq -er '.role_name' "$STATE")
  [[ "$ROLE_KEY" =~ ^[A-Za-z0-9_-]+$ && "$ROLE_NAME" == github_rpst_aidp_* ]] ||
    fail 'A role no estado local e invalida.'
  jq -e --arg key "$ROLE_KEY" '.data.key == $key' "$ROLE_RESPONSE" >/dev/null ||
    fail 'A role no estado local nao corresponde a .state/aidp-role.json.'
  if ! jq -e '.member_added == true' "$STATE" >/dev/null; then
    jq -n --arg principal "$PRINCIPAL" \
      '{assignees:[{type:"USER",target:$principal}]}' > .generated/aidp-role-member.json
    echo 'Adicionando o principal federado como membro USER da role...'
    aidp_call 'Membro da role' --http-method POST \
      --target-uri "$AIDP_BASE/roles/$ROLE_KEY/actions/addMember" \
      --request-headers '{"Content-Type":"application/json"}' \
      --request-body file://.generated/aidp-role-member.json
    mark member_added
  fi
  if ! jq -e '.grant_added == true' "$STATE" >/dev/null; then
    jq -n --arg role "$ROLE_KEY" \
      '{assignWorkspacePermissionDetails:{assignees:{type:"ROLE",targets:[$role]},permissions:["USER"]}}' \
      > .generated/aidp-workspace-grant.json
    echo 'Concedendo USER a role somente no workspace configurado...'
    aidp_call 'Grant do workspace' --http-method POST \
      --target-uri "$AIDP_BASE/workspaces/$AIDP_WORKSPACE_KEY/actions/managePermission" \
      --request-headers '{"Content-Type":"application/json"}' \
      --request-body file://.generated/aidp-workspace-grant.json
    mark grant_added
  fi
  echo 'Grant concluido. Dispare novamente o workflow para confirmar o envio do notebook.'
  exit 0
fi

if [[ ! -f "$STATE" && -f "$ROLE_RESPONSE" && -f .generated/aidp-role-member.json ]]; then
  # Adotar somente um grant antigo que a API confirme neste mesmo workspace.
  LEGACY_KEY=$(jq -er '.data.key' "$ROLE_RESPONSE")
  LEGACY_NAME=$(jq -er '.data.displayName' "$ROLE_RESPONSE")
  LEGACY_PRINCIPAL=$(jq -er '.assignees[0].target' .generated/aidp-role-member.json)
  [[ "$LEGACY_KEY" =~ ^[A-Za-z0-9_-]+$ && "$LEGACY_NAME" == github_rpst_aidp_* &&
     "$LEGACY_PRINCIPAL" == ocid1.identityfederateddomainapp.* ]] ||
    fail 'O estado anterior nao descreve uma role exclusiva valida deste lab.'
  oci_admin raw-request --http-method GET --target-uri "$AIDP_BASE/roles/$LEGACY_KEY" > "$RESPONSE" ||
    fail 'Nao foi possivel conferir a role antiga no AIDP.'
  jq -e --arg key "$LEGACY_KEY" --arg name "$LEGACY_NAME" --arg principal "$LEGACY_PRINCIPAL" \
    '(.status | tostring | test("^20[0-9]")) and .data.key == $key and .data.displayName == $name and
     any(.data.assignees[]?; .type == "USER" and .target == $principal)' "$RESPONSE" >/dev/null ||
    fail 'A role antiga ou seu membro nao correspondem ao estado local. Nenhuma limpeza sera feita.'
  oci_admin raw-request --http-method GET \
    --target-uri "$AIDP_BASE/workspaces/$AIDP_WORKSPACE_KEY/permissions" > "$RESPONSE" ||
    fail 'Nao foi possivel conferir a permissao do workspace.'
  jq -e --arg role "$LEGACY_KEY" \
    '(.status | tostring | test("^20[0-9]")) and
     any(.data.items[]?; .granteeType == "ROLE" and .grantee == $role and
         (.granteePermissions | index("USER") != null))' "$RESPONSE" >/dev/null ||
    fail 'A role antiga nao tem USER no workspace configurado. Nenhuma limpeza sera feita.'
  if [[ "$MODE" == cleanup-apply ]]; then
    jq -n --arg hash "$CONTEXT_SHA256" --arg repo "$GITHUB_REPOSITORY" \
      --arg aidp "$OCI_AIDP_ID" --arg workspace "$AIDP_WORKSPACE_KEY" \
      --arg principal "$LEGACY_PRINCIPAL" --arg role "$LEGACY_KEY" --arg name "$LEGACY_NAME" \
      '{context_sha256:$hash,repository:$repo,aidp_id:$aidp,workspace_key:$workspace,run_id:"legacy",
        principal:$principal,role_key:$role,role_name:$name,member_added:true,grant_added:true,
        grant_revoked:false,member_removed:false,role_deleted:false}' > "$STATE"
    echo 'Role antiga validada na API e registrada para limpeza controlada.'
  else
    printf 'Role antiga validada: %s (%s). cleanup-apply registrara o estado e a removera.\n' \
      "$LEGACY_NAME" "$LEGACY_KEY"
    exit 0
  fi
fi
[[ -f "$STATE" && -f "$ROLE_RESPONSE" ]] || fail 'Estado da role nao encontrado; nenhuma limpeza sera feita.'
jq -e --arg hash "$CONTEXT_SHA256" --arg repo "$GITHUB_REPOSITORY" \
  --arg aidp "$OCI_AIDP_ID" --arg workspace "$AIDP_WORKSPACE_KEY" \
  '.context_sha256 == $hash and .repository == $repo and .aidp_id == $aidp and .workspace_key == $workspace' \
  "$STATE" >/dev/null || fail 'O estado da role nao pertence a este ambiente.'
ROLE_KEY=$(jq -er '.role_key' "$STATE")
ROLE_NAME=$(jq -er '.role_name' "$STATE")
PRINCIPAL=$(jq -er '.principal' "$STATE")
[[ "$ROLE_NAME" == github_rpst_aidp_* && "$ROLE_KEY" =~ ^[A-Za-z0-9_-]+$ && \
   "$PRINCIPAL" == ocid1.identityfederateddomainapp.* ]] || fail 'Role ou principal invalidos no estado local.'
jq -e --arg key "$ROLE_KEY" '.data.key == $key' "$ROLE_RESPONSE" >/dev/null ||
  fail 'A role no estado local nao corresponde a .state/aidp-role.json.'
printf 'Limpeza da role %s (%s), principal %s, workspace %s\n' \
  "$ROLE_NAME" "$ROLE_KEY" "$PRINCIPAL" "$AIDP_WORKSPACE_KEY"
if [[ "$MODE" == cleanup-plan ]]; then
  echo 'Nenhum recurso foi removido.'
  echo 'Para revogar o acesso: bash scripts/workspace-access.sh cleanup-apply'
  exit 0
fi

if ! jq -e '.role_deleted == true' "$STATE" >/dev/null; then
  oci_admin raw-request --http-method GET --target-uri "$AIDP_BASE/roles/$ROLE_KEY" > "$RESPONSE" ||
    fail 'Nao foi possivel conferir a role no AIDP. Nenhuma limpeza foi iniciada.'
  jq -e --arg key "$ROLE_KEY" --arg name "$ROLE_NAME" \
    '(.status | tostring | test("^20[0-9]")) and .data.key == $key and
     (.data.displayName // .data.name // .data."display-name") == $name' \
    "$RESPONSE" >/dev/null || fail 'A role remota nao corresponde ao estado. Nenhuma limpeza foi iniciada.'
fi
if jq -e '.grant_added == true and .grant_revoked != true' "$STATE" >/dev/null; then
  jq -n --arg role "$ROLE_KEY" \
    '{revokeWorkspacePermissionDetails:{assignees:{type:"ROLE",targets:[$role]},permissions:["USER"]}}' \
    > .generated/aidp-workspace-revoke.json
  echo 'Revogando USER da role no workspace...'
  aidp_call 'Revogacao do workspace' --http-method POST \
    --target-uri "$AIDP_BASE/workspaces/$AIDP_WORKSPACE_KEY/actions/managePermission" \
    --request-headers '{"Content-Type":"application/json"}' \
    --request-body file://.generated/aidp-workspace-revoke.json
  mark grant_revoked
fi
if jq -e '.member_added == true and .member_removed != true' "$STATE" >/dev/null; then
  jq -n --arg principal "$PRINCIPAL" \
    '{assignees:[{type:"USER",target:$principal}]}' > .generated/aidp-role-member.json
  echo 'Removendo o principal da role...'
  aidp_call 'Remocao do membro' --http-method POST \
    --target-uri "$AIDP_BASE/roles/$ROLE_KEY/actions/removeMember" \
    --request-headers '{"Content-Type":"application/json"}' \
    --request-body file://.generated/aidp-role-member.json
  mark member_removed
fi
if ! jq -e '.role_deleted == true' "$STATE" >/dev/null; then
  echo 'Excluindo a role exclusiva do laboratorio...'
  aidp_call 'Exclusao da role' --http-method DELETE --target-uri "$AIDP_BASE/roles/$ROLE_KEY"
  mark role_deleted
fi
echo 'Role e grant removidos. Preserve .state ate concluir scripts/cleanup.sh apply.'
