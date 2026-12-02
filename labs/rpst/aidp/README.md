# Laboratório GitHub Actions → RPST → Oracle AI Data Platform

Este laboratório entrega um exemplo reproduzível de GitHub Actions para Oracle AI Data Platform (AIDP). O job obtém um JWT OIDC do GitHub, troca-o por um RPST temporário no OCI e usa a CLI oficial AIDP com autenticação security_token.

O Python gera uma chave privada RSA efêmera, obtém o RPST e prepara um profile OCI em RUNNER_TEMP. O token, a chave e o profile recebem permissão 0600, não são enviados aos logs, outputs ou artifacts, e deixam de existir junto com o runner.

## Arquivos do laboratório

| Arquivo | Função |
| --- | --- |
| `README.md` | Procedimento de configuração, teste e limpeza. |
| `.github/workflows/oci-aidp-rpst.yml` | Workflow acionado manualmente: instala a CLI AIDP, obtém o RPST e usa `notebook update-content` e `notebook get-content` para enviar e conferir o arquivo. |
| `config/lab.env.example` | Modelo das variáveis locais do laboratório. Copie para `config/lab.env` e preencha com os dados do seu ambiente. |
| `config/app.json` | Modelo do aplicativo OAuth confidencial criado no Identity Domain. |
| `config/trust.json` | Modelo da Identity Propagation Trust que aceita o JWT do GitHub e define a identidade federada. |
| `scripts/configure.sh` | Verifica o ambiente, gera o plano e cria app, trust, policy e configurações do repositório GitHub. |
| `scripts/render.jq` | Monta a statement IAM limitada ao repositório, workflow, domínio e compartment configurados. |
| `scripts/exchange_rpst.py` | Solicita o JWT OIDC ao GitHub, gera o par RSA efêmero, troca o JWT por RPST e prepara o profile temporário para a CLI. |
| `notebooks/hello.ipynb` | Notebook mínimo enviado ao workspace para comprovar escrita e leitura no AIDP. Suas células não são executadas pelo workflow. |
| `docs/oidc-rpst-aidp.svg` | Ilustra as claims do JWT, sua propagação ao RPST, a policy IAM e o grant do workspace AIDP. |
| `scripts/cleanup.sh` | Planeja e remove app, trust, policy do lab e configuração do GitHub, conforme o estado local. O notebook é removido separadamente. |
| `scripts/copy-to-repo.sh` | Copia os arquivos necessários do laboratório para um repositório de teste já existente. |
| `.gitignore` | Impede o versionamento do arquivo de ambiente, estado, plano e credenciais locais. |
| `.gitattributes` | Padroniza as quebras de linha dos arquivos de texto. |

`config/lab.env`, `.generated/` e `.state/` são criados ou usados localmente e ficam fora do Git. O primeiro guarda valores do ambiente; os outros guardam o plano e os identificadores necessários para retomar ou limpar a configuração. Não publique esses arquivos.

## Do GitHub OIDC ao RPST

O desenho adapta ao AIDP as etapas **JWT recebido → claims propagadas ao RPST → policy IAM → permissão do workspace**. Os valores são exemplos; `configure.sh` gera as condições reais para o repositório informado.

![Fluxo GitHub OIDC, OCI RPST, policy IAM e permissão do workspace AIDP](docs/oidc-rpst-aidp.svg)

O job solicita o JWT ao GitHub. Para trocá-lo, usa o aplicativo OAuth configurado com `client_id` e `client_secret` e apresenta uma chave pública RSA. A chave privada fica no runner e assina as chamadas OCI após a emissão do RPST. A policy IAM e o grant `USER` no workspace são verificações distintas: uma policy válida, sozinha, não autoriza o envio do notebook ao workspace.

## Fluxo completo do laboratório

```mermaid
sequenceDiagram
    autonumber
    participant Admin as Operador (OCI/GitHub CLI)
    participant Job as GitHub Actions
    participant OIDC as GitHub OIDC
    participant Domain as OCI Identity Domain
    participant IAM as OCI IAM
    participant AIDP as Workspace AIDP

    Admin->>Domain: configure.sh cria app OAuth e trust do GitHub
    Admin->>IAM: configure.sh cria ou atualiza policy IAM restrita
    Admin->>Job: configure.sh cadastra variáveis e client_secret
    Admin->>AIDP: Concede RBAC no workspace à identidade federada (etapa separada)

    Job->>OIDC: Solicita JWT OIDC com audience configurada
    OIDC-->>Job: JWT assinado com claims do workflow
    Job->>Job: Gera par RSA efêmero e mantém chave privada no runner
    Job->>Domain: Envia JWT, chave pública, client_id/secret e pedido de RPST
    Domain->>OIDC: Consulta chaves públicas JWKS do GitHub
    Domain->>Domain: Valida JWT, claims, trust e aplicativo
    Domain-->>Job: Emite RPST vinculado à chave pública RSA

    Job->>IAM: CLI AIDP envia RPST e requisição assinada com a chave privada
    IAM->>IAM: Valida RPST, assinatura e policy da identidade federada
    IAM->>AIDP: Requisição autorizada no IAM
    AIDP->>AIDP: Confere permissão RBAC no workspace
    AIDP-->>Job: Cria o arquivo NOTEBOOK
    Job->>IAM: CLI assina nova chamada para consultar o arquivo
    IAM->>AIDP: Consulta autorizada
    AIDP-->>Job: Confirma que o notebook existe
    Job->>Job: Remove RPST, chave e profile temporários
```

A chave privada RSA não participa da solicitação do JWT ao GitHub nem é enviada ao OCI. O `client_secret` do aplicativo OAuth permanece no GitHub Actions como secret; a chave RSA é gerada novamente em cada job. O resultado deste laboratório é o arquivo confirmado no workspace, sem executar suas células.

## Pré-requisitos

- GitHub CLI, OCI CLI, jq, git e sha256sum no Linux/WSL, com autenticação nos CLIs.
- Um repositório GitHub de teste novo ou existente, separado do catálogo de laboratórios.
- Perfil administrativo OCI autorizado a criar aplicativo, trust e policy ou atualizar uma policy compartilhada explicitamente informada.
- Instância AIDP existente no compartment. Este laboratório não cria instância, workspace ou dados.
- Acesso administrativo ao RBAC da instância e do workspace AIDP para criar uma role e conceder `USER`.
- Subject OIDC padrão e imutável do GitHub.

## Obter uma cópia de trabalho do laboratório

Clone este catálogo e copie **somente** a pasta do lab AIDP RPST para uma pasta de trabalho. Execute os próximos comandos no Linux/WSL; `cp -a` também copia `.github/`, `.gitignore` e `.gitattributes`.

```bash
git clone https://github.com/wuilber002/oci-github-actions-oidc.git
cd oci-github-actions-oidc
mkdir ../oci-rpst-aidp-lab
cp -a labs/rpst/aidp/. ../oci-rpst-aidp-lab/
cd ../oci-rpst-aidp-lab
```

Esta pasta contém apenas o lab. Faça a configuração e os comandos seguintes **nela**, não na raiz do catálogo. Para um repositório GitHub novo, ela será a raiz do repositório de teste. Para um repositório já existente, você copiará os arquivos dela para um clone limpo no passo "Criar ou atualizar o repositório de teste".

## Configuração

    cp config/lab.env.example config/lab.env
    nano config/lab.env
    bash scripts/configure.sh check

Preencha OCI_AIDP_ID com o OCID da instância AIDP. Os exemplos usam sa-saopaulo-1.
Preencha `AIDP_WORKSPACE_KEY` com a chave de um workspace existente. Ela é o valor padrão do workflow e pode ser substituída ao disparar cada execução. O teste padrão envia `notebooks/hello.ipynb` para `/Workspace/Shared/oidc-rpst-lab-RUN_ID-ATTEMPT.ipynb` nesse workspace.

Se a tenancy já atingiu o limite de policies, informe em `OCI_EXISTING_POLICY_OCID` o OCID de uma policy existente no mesmo compartment do AIDP. O laboratório preserva as statements existentes, inclui somente a statement restrita ao seu repositório e a remove durante a limpeza. Não informe uma policy compartilhada sem autorização do respectivo proprietário.

## Publicar o lab no repositório de teste

Escolha **uma** das opções abaixo. Em `config/lab.env`, `GITHUB_REPOSITORY` deve conter `dono/nome` do repositório que receberá o lab, e `GITHUB_BRANCH` deve ser a branch onde o workflow será publicado. Não use o repositório público do catálogo como destino.

### Opção A: criar um repositório novo

Na pasta `oci-rpst-aidp-lab`, inicialize o Git, registre somente os arquivos do lab e crie o repositório no GitHub com o GitHub CLI. O `--push` envia o commit para a branch configurada.

```bash
source <(sed 's/\r$//' config/lab.env)
git init --initial-branch "$GITHUB_BRANCH"
git add README.md .gitignore .gitattributes .github config docs scripts notebooks
git commit -m "Add AIDP RPST laboratory"
gh repo create "$GITHUB_REPOSITORY" --private --source=. --remote=origin --push
```

Continue nesta mesma pasta para o `plan`, `apply`, testes e limpeza.

### Opção B: usar um repositório existente

Ainda na pasta `oci-rpst-aidp-lab`, clone o repositório de teste ao lado dela. `copy-to-repo.sh` copia somente os arquivos necessários para a raiz desse clone e preserva o README e o histórico que ele já tem. O destino precisa estar sem alterações locais e ainda não deve conter os arquivos do lab.

```bash
source <(sed 's/\r$//' config/lab.env)
gh repo clone "$GITHUB_REPOSITORY" ../oci-rpst-aidp-target
git -C ../oci-rpst-aidp-target switch "$GITHUB_BRANCH"
bash scripts/copy-to-repo.sh ../oci-rpst-aidp-target
cd ../oci-rpst-aidp-target
git add OCI-AIDP-RPST-LAB.md .gitignore .gitattributes .github config docs scripts notebooks
git commit -m "Add AIDP RPST laboratory"
git push origin "$GITHUB_BRANCH"
```

Continue **no clone de destino** para o `plan`, `apply`, testes e limpeza. Se o repositório já contém o lab, não execute a cópia novamente: compare os arquivos e preserve `config/lab.env`, `.generated/` e `.state/` da implantação existente.

Com o repositório já publicado, ative o subject OIDC imutável uma vez no GitHub:

    source <(sed 's/\r$//' config/lab.env)
    gh api --method PUT "repos/$GITHUB_REPOSITORY/actions/oidc/customization/sub" \
      --input - <<< '{"use_default":true,"use_immutable_subject":true}'

## Criar a integração

Na pasta do repositório de teste, use `OCI_ADMIN_PROFILE` de `config/lab.env` para criar uma sessão administrativa temporária. Mantenha `OCI_ADMIN_AUTH=security_token` no arquivo. O primeiro comando abre o login OCI no navegador (ou mostra o link para abri-lo); conclua a autenticação antes de prosseguir. A sessão e a chave local criada pelo CLI ficam em `~/.oci/`, não são enviadas ao GitHub.

```bash
source <(sed 's/\r$//' config/lab.env)
oci_local() {
  env -u OCI_CLI_USER -u OCI_CLI_FINGERPRINT -u OCI_CLI_TENANCY \
      -u OCI_CLI_REGION -u OCI_CLI_KEY_FILE -u OCI_CLI_SECURITY_TOKEN_FILE \
      -u OCI_CLI_CONFIG_FILE -u OCI_CLI_PROFILE -u OCI_CLI_AUTH \
    oci "$@"
}
oci_local session authenticate --profile-name "$OCI_ADMIN_PROFILE" --region "$OCI_REGION"
oci_local session validate --config-file "$HOME/.oci/config" \
  --profile "$OCI_ADMIN_PROFILE" --auth security_token
```

O `validate` deve mostrar até quando a sessão é válida. Se você já tem um profile com sessão ativa, pode apenas executar o `validate`. Se a sessão expirar durante o lab ou a limpeza, repita `session authenticate` com o mesmo profile. As variáveis `OCI_CLI_*` são retiradas apenas destes comandos para que outro login configurado no terminal não substitua o profile escolhido.

Com a sessão válida, planeje, revise os arquivos gerados e aplique:

    bash scripts/configure.sh plan
    cat .generated/trust.json
    cat .generated/policy.txt
    bash scripts/configure.sh apply

O apply cria aplicativo OAuth e Identity Propagation Trust. Por padrão, também cria uma policy limitada ao compartment AIDP e às claims do repositório e workflow. Se `OCI_EXISTING_POLICY_OCID` estiver preenchido, adiciona somente essa statement à policy informada, com controle de concorrência, sem substituir as statements existentes. Também cadastra as variáveis e o secret no repositório de teste.

Se estiver repetindo o lab no mesmo repositório, o `cleanup.sh` anterior deixou o workflow desabilitado. Habilite-o após o `apply`:

    source <(sed 's/\r$//' config/lab.env)
    gh workflow enable oci-aidp-rpst.yml --repo "$GITHUB_REPOSITORY"

## Autorizar a identidade federada no workspace

O `apply` configura a troca OIDC → RPST e a policy IAM. O AIDP exige também uma permissão no workspace. Como o OCID da identidade federada é observado depois da primeira chamada, faça uma execução inicial, identifique esse OCID no Audit e conceda `USER` a uma role exclusiva do laboratório. **Não reutilize o OCID de um teste anterior:** ao recriar a integração, confirme a identidade emitida nesta execução.

Na pasta do repositório de teste, defina a função que usa o profile administrativo local, isolando as variáveis `OCI_CLI_*` que possam estar ativas no terminal:

```bash
source <(sed 's/\r$//' config/lab.env)
oci_admin() {
  env -u OCI_CLI_USER -u OCI_CLI_FINGERPRINT -u OCI_CLI_TENANCY \
      -u OCI_CLI_REGION -u OCI_CLI_KEY_FILE -u OCI_CLI_SECURITY_TOKEN_FILE \
      -u OCI_CLI_CONFIG_FILE -u OCI_CLI_PROFILE -u OCI_CLI_AUTH \
    oci --config-file "$HOME/.oci/config" --profile "$OCI_ADMIN_PROFILE" \
        --auth "$OCI_ADMIN_AUTH" --region "$OCI_REGION" "$@"
}
```

**Passo 1 — disparar e identificar a execução.** O `gh workflow run` devolve o link da execução recém-criada. Extraia o ID desse link, sem consultar a lista de execuções, que pode demorar a mostrar a nova execução. Esse é o **ID da execução (run)**, não o ID do job `validate-aidp`.

```bash
if DISPATCH_OUTPUT=$(gh workflow run oci-aidp-rpst.yml \
     --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" 2>&1); then
  printf '%s\n' "$DISPATCH_OUTPUT"
  RUN_ID=$(printf '%s\n' "$DISPATCH_OUTPUT" | \
    sed -nE 's#.*https://github.com/[^[:space:]]+/actions/runs/([0-9]+).*#\1#p' | head -n 1)
  if [[ "$RUN_ID" =~ ^[0-9]+$ ]]; then
    printf 'ID da nova execucao: %s\n' "$RUN_ID"
  else
    printf 'Nao foi possivel extrair o ID. Copie o numero no fim do link acima.\n' >&2
  fi
else
  printf 'Nao foi possivel disparar o workflow: %s\n' "$DISPATCH_OUTPUT" >&2
fi
```

**Passo 2 — acompanhar a execução.** Use o `RUN_ID` exibido no passo 1. Se abriu outro terminal, informe esse número novamente. Sem o grant, o envio do notebook pode terminar em `403 NotAllowed`; nessa etapa, isso serve para obter o principal observado pelo AIDP. Confirme no log que a troca por RPST e a listagem de workspaces ocorreram antes do `403`.

```bash
if [[ "$RUN_ID" =~ ^[0-9]+$ ]]; then
  if gh run watch "$RUN_ID" --repo "$GITHUB_REPOSITORY" --exit-status; then
    printf 'Execucao concluida com sucesso.\n'
  else
    printf 'Execucao falhou. Confira o log do run %s.\n' "$RUN_ID" >&2
  fi
else
  printf 'Defina RUN_ID com o numero da execucao recem-criada.\n' >&2
fi
```

Consulte os eventos Audit no intervalo da execução. O filtro exige a instância AIDP, o evento de listagem bem-sucedida e um único OCID federado. Se o evento ainda não apareceu, aguarde alguns minutos e repita a consulta; se houver mais de um OCID, não conceda acesso antes de identificar a execução correta.

```bash
if START=$(gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --json createdAt --jq .createdAt) &&
   END=$(gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --json updatedAt --jq .updatedAt); then
  if oci_admin audit event list --compartment-id "$OCI_COMPARTMENT_OCID" \
       --start-time "$START" --end-time "$END" --all > .generated/aidp-audit.json; then
    if FEDERATED_PRINCIPAL_OCID=$(jq -r --arg aidp "$OCI_AIDP_ID" '
      [.data[] | select(.data."event-name" == "ListAiDataPlatformWorkspaces")
       | select(.data.response.status == "200")
       | select((.data.request.path // "") | contains($aidp))
       | .data.identity."principal-id"] | unique
      | if length == 1 then .[0] else "" end
    ' .generated/aidp-audit.json); then
      if [[ "$FEDERATED_PRINCIPAL_OCID" == ocid1.identityfederateddomainapp.* ]]; then
        printf 'Principal federado: %s\n' "$FEDERATED_PRINCIPAL_OCID"
      else
        printf 'Audit sem um principal federado unico para esta execucao. Aguarde e consulte novamente.\n' >&2
      fi
    else
      printf 'Nao foi possivel ler os eventos Audit; confira .generated/aidp-audit.json.\n' >&2
    fi
  else
    printf 'A consulta Audit falhou; confira a sessao e as permissoes OCI.\n' >&2
  fi
else
  printf 'Nao foi possivel consultar os horarios da execucao; confira RUN_ID e o acesso ao GitHub.\n' >&2
fi
```

Somente continue quando o OCID federado aparecer na mensagem `Principal federado`. Crie uma role exclusiva, associe o principal como membro do tipo `USER` e conceda `USER` à role no workspace. Guarde `.state/aidp-role.json` para a limpeza. Execute cada comando uma única vez e confirme o status HTTP antes de continuar.

```bash
umask 077
AIDP_BASE="https://aidp.${OCI_REGION}.oci.oraclecloud.com/20260430/aiDataPlatforms/${OCI_AIDP_ID}"
ROLE_NAME="github_rpst_aidp_$(date -u +%Y%m%d_%H%M%S)"
jq -n --arg name "$ROLE_NAME" \
  '{displayName:$name,description:"Role temporaria do laboratorio RPST AIDP"}' \
  > .generated/aidp-role-create.json
oci_admin raw-request --http-method POST --target-uri "$AIDP_BASE/roles" \
  --request-headers '{"Content-Type":"application/json"}' \
  --request-body file://.generated/aidp-role-create.json > .state/aidp-role.json
jq -e '.status | startswith("200")' .state/aidp-role.json >/dev/null
ROLE_KEY=$(jq -er '.data.key' .state/aidp-role.json)

jq -n --arg principal "$FEDERATED_PRINCIPAL_OCID" \
  '{assignees:[{type:"USER",target:$principal}]}' > .generated/aidp-role-member.json
oci_admin raw-request --http-method POST \
  --target-uri "$AIDP_BASE/roles/$ROLE_KEY/actions/addMember" \
  --request-headers '{"Content-Type":"application/json"}' \
  --request-body file://.generated/aidp-role-member.json \
  | jq -e '.status | startswith("200")' >/dev/null

jq -n --arg role "$ROLE_KEY" \
  '{assignWorkspacePermissionDetails:{assignees:{type:"ROLE",targets:[$role]},permissions:["USER"]}}' \
  > .generated/aidp-workspace-grant.json
oci_admin raw-request --http-method POST \
  --target-uri "$AIDP_BASE/workspaces/$AIDP_WORKSPACE_KEY/actions/managePermission" \
  --request-headers '{"Content-Type":"application/json"}' \
  --request-body file://.generated/aidp-workspace-grant.json \
  | jq -e '.status | startswith("200")' >/dev/null
```

O `USER` do workspace permite criar arquivos na pasta Shared. O grant vale somente para `AIDP_WORKSPACE_KEY`; para testar outro workspace, conceda a permissão nele também. A role e o grant são recursos do AIDP e precisam ser removidos separadamente da configuração OCI. [API de roles](https://docs.oracle.com/en/cloud/paas/ai-data-platform/aiwap/api-role.html) e [permissões do workspace](https://docs.oracle.com/en/cloud/paas/ai-data-platform/aiwap/op-aidataplatforms-aidataplatformid-workspaces-workspacekey-actions-managepermission-post.html).

## Executar novamente e validar

Repita os dois passos acima: dispare o workflow, extraia o ID do link devolvido pelo próprio comando e acompanhe essa execução. Agora ela deve terminar com sucesso.

```bash
source <(sed 's/\r$//' config/lab.env)
if DISPATCH_OUTPUT=$(gh workflow run oci-aidp-rpst.yml \
     --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" 2>&1); then
  printf '%s\n' "$DISPATCH_OUTPUT"
  RUN_ID=$(printf '%s\n' "$DISPATCH_OUTPUT" | \
    sed -nE 's#.*https://github.com/[^[:space:]]+/actions/runs/([0-9]+).*#\1#p' | head -n 1)
  if [[ "$RUN_ID" =~ ^[0-9]+$ ]]; then
    printf 'ID da nova execucao: %s\n' "$RUN_ID"
  else
    printf 'Nao foi possivel extrair o ID. Copie o numero no fim do link acima.\n' >&2
  fi
else
  printf 'Nao foi possivel disparar o workflow: %s\n' "$DISPATCH_OUTPUT" >&2
fi
```

Use o `RUN_ID` desta **nova** execução:

```bash
if [[ "$RUN_ID" =~ ^[0-9]+$ ]]; then
  if gh run watch "$RUN_ID" --repo "$GITHUB_REPOSITORY" --exit-status; then
    printf 'Execucao concluida com sucesso.\n'
  else
    printf 'Execucao falhou. Confira o log do run %s.\n' "$RUN_ID" >&2
  fi
else
  printf 'Defina RUN_ID com o numero da execucao recem-criada.\n' >&2
fi
```

Para reutilizar o mesmo workflow em outro workspace ou com outro notebook versionado no repositório:

    gh workflow run oci-aidp-rpst.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" \
      -f workspace_key=CHAVE_DO_WORKSPACE \
      -f notebook_file=notebooks/outro.ipynb \
      -f destination_path=Shared/outro.ipynb

`workspace_key` vazio usa a variável `AIDP_WORKSPACE_KEY`; `notebook_file` vazio usa `notebooks/hello.ipynb`; `destination_path` vazio gera um nome único para cada tentativa. Um destino explícito pode substituir um notebook existente com o mesmo caminho: escolha um nome novo para o teste. O arquivo de origem deve ser um `.ipynb` válido dentro do repositório. Os parâmetros de autenticação e escopo OCI continuam configurados no laboratório e nas variáveis do repositório.

O workflow:

1. troca OIDC por RPST;
2. publica somente caminhos seguros para token, chave e profile temporários;
3. instala uma release fixada da CLI oficial AIDP;
4. envia um notebook mínimo como objeto `NOTEBOOK` e confirma sua existência com a CLI AIDP, usando o mesmo RPST.

O sucesso do workflow comprova que a identidade federada conseguiu gravar e consultar o arquivo no workspace AIDP. Executar as células do notebook é uma operação separada e não faz parte deste laboratório.

A variável AIDP_CLI_RELEASE_TAG permite selecionar uma release; o padrão é v1.0.0. Confira checksums, assinatura ou proveniência dos artefatos oficiais antes de adotar outra release em produção.

Se a chamada retornar 403, o RPST foi emitido, mas a identidade federada ainda não recebeu autorização suficiente no IAM ou no RBAC da instância AIDP.

## Reutilizar a autenticação

O step de troca expõe somente estes outputs: oci_config_file, oci_config_profile, oci_security_token_file, oci_private_key_file, oci_region e oci_aidp_id. Passe OCI_CONFIG_FILE para outro step e use o profile RPST. Nunca imprima ou envie o conteúdo dos arquivos temporários.

O RPST é válido por 20 minutos. Gere outro em cada job ou se a execução exceder esse período.

## Limpar

Use a mesma pasta do `apply`, com `.state/` e `.generated/` preservados. Reexecute a definição de `oci_admin` da seção anterior se abriu outro terminal. Remova cada notebook criado no teste pelo caminho exato exibido no log; repita o comando para cada execução. O exemplo abaixo aceita somente o nome gerado pelo workflow padrão:

```bash
source <(sed 's/\r$//' config/lab.env)
AIDP_BASE="https://aidp.${OCI_REGION}.oci.oraclecloud.com/20260430/aiDataPlatforms/${OCI_AIDP_ID}"
NOTEBOOK_PATH='Shared/oidc-rpst-lab-RUN_ID-ATTEMPT.ipynb'
if [[ "$NOTEBOOK_PATH" =~ ^Shared/oidc-rpst-lab-[0-9]+-[0-9]+\.ipynb$ ]]; then
  if oci_admin raw-request --http-method DELETE \
       --target-uri "$AIDP_BASE/workspaces/$AIDP_WORKSPACE_KEY/notebook/api/contents/$NOTEBOOK_PATH" \
       | jq -e '(.status | startswith("200") or startswith("204"))' >/dev/null; then
    printf 'Notebook removido: %s\n' "$NOTEBOOK_PATH"
  else
    printf 'Falha ao remover o notebook; confira o caminho e a permissao.\n' >&2
  fi
else
  printf 'Substitua RUN_ID e ATTEMPT pelo nome exato do notebook. Nenhuma remocao foi solicitada.\n' >&2
fi
```

Se criou a role e o grant por este roteiro, revogue somente o `USER` dessa role, remova o membro e exclua a role. Confira a `ROLE_KEY` no estado local antes de executar. Não use uma role compartilhada.

```bash
source <(sed 's/\r$//' config/lab.env)
AIDP_BASE="https://aidp.${OCI_REGION}.oci.oraclecloud.com/20260430/aiDataPlatforms/${OCI_AIDP_ID}"
ROLE_KEY=$(jq -er '.data.key' .state/aidp-role.json)
FEDERATED_PRINCIPAL_OCID=$(jq -er '.assignees[0].target' .generated/aidp-role-member.json)
printf 'Remover role %s do principal %s\n' "$ROLE_KEY" "$FEDERATED_PRINCIPAL_OCID"
jq -n --arg role "$ROLE_KEY" \
  '{revokeWorkspacePermissionDetails:{assignees:{type:"ROLE",targets:[$role]},permissions:["USER"]}}' \
  > .generated/aidp-workspace-revoke.json
oci_admin raw-request --http-method POST \
  --target-uri "$AIDP_BASE/workspaces/$AIDP_WORKSPACE_KEY/actions/managePermission" \
  --request-headers '{"Content-Type":"application/json"}' \
  --request-body file://.generated/aidp-workspace-revoke.json \
  | jq -e '.status | startswith("200")' >/dev/null

oci_admin raw-request --http-method POST \
  --target-uri "$AIDP_BASE/roles/$ROLE_KEY/actions/removeMember" \
  --request-headers '{"Content-Type":"application/json"}' \
  --request-body file://.generated/aidp-role-member.json \
  | jq -e '.status | startswith("200")' >/dev/null
oci_admin raw-request --http-method DELETE --target-uri "$AIDP_BASE/roles/$ROLE_KEY" \
  | jq -e '(.status | startswith("200") or startswith("204"))' >/dev/null
```

Por fim, remova a integração OCI e as variáveis/secrets do GitHub:

```bash
bash scripts/cleanup.sh plan
bash scripts/cleanup.sh apply
```

Quando o lab cria uma policy dedicada, a limpeza a remove. Quando reutiliza uma policy existente, remove somente a statement do lab. A instância AIDP, o workspace, o cluster, o compartment, o domínio e o repositório são preservados. Se alguma chamada falhar, consulte o recurso antes de repetir a etapa; não apague `.state/` para tentar novamente.

## Referências

- Sessão temporária no OCI CLI: https://docs.oracle.com/en-us/iaas/Content/API/SDKDocs/clitoken.htm
- JWT para RPST: https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/token_exchange_grant_type_workload_id-federation.htm
- AIDP SDK e CLI: https://docs.oracle.com/en/cloud/paas/ai-data-platform/aiwap/sdkandcli.html
- CLI AIDP: https://github.com/oracle/aidataplatform-sdk/tree/main#cli
