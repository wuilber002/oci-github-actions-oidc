# Laboratório GitHub OIDC → OCI UPST → AIDP

[Leia este arquivo em inglês](README.en.md)

Este laboratório executa um GitHub Actions workflow em um runner hospedado pelo GitHub. O job solicita um JWT OIDC, troca-o por um **User Principal Session Token (UPST)** que representa um usuário de serviço do Identity Domain e envia um notebook `.ipynb` para um workspace do Oracle AI Data Platform (AIDP). A chave RSA usada para vincular o UPST e assinar chamadas OCI existe só na memória do processo.

O aplicativo OAuth usa `client_id` e **`client_secret` persistente**; o segredo fica em GitHub Actions Secrets. O usuário de serviço também é persistente até a limpeza. O objetivo é demonstrar o acesso ao AIDP com uma identidade que pode receber permissões `USER` no workspace, não eliminar toda credencial permanente.

## Pré-requisitos

- Bash em Linux/WSL, Python 3.10+, Git, `jq`, `rg`, OCI CLI e GitHub CLI (`gh`).
- Repositório GitHub de teste administrado por você.
- Perfil OCI CLI administrativo com acesso ao Identity Domain, IAM e permissão de administrador no workspace AIDP.
- Instância AIDP e workspace já existentes; o laboratório não os cria.
- Permissão para criar uma policy IAM no compartment do AIDP ou autorização para acrescentar uma statement a uma policy existente **no mesmo compartment**.
- Uma Identity Propagation Trust para `https://token.actions.githubusercontent.com` **não pode coexistir no mesmo domínio** com outra trust do laboratório; execute os labs em sequência ou use outro domínio.

## 1. Preparar uma cópia do laboratório

Na raiz deste catálogo, copie apenas a pasta do lab para uma pasta nova:

```bash
mkdir ../oci-aidp-upst-lab
cp -a labs/upst/aidp/. ../oci-aidp-upst-lab/
cd ../oci-aidp-upst-lab
cp config/lab.env.example config/lab.env
nano config/lab.env
bash scripts/configure.sh check
```

Preencha `GITHUB_REPOSITORY` no formato `dono/repositorio`, `OCI_DOMAIN_URL`, `OCI_COMPARTMENT_OCID`, `OCI_AIDP_ID`, `AIDP_WORKSPACE_KEY`, região e home region da tenancy. Use nomes exclusivos para app, trust, usuário, grupo e policy. `config/lab.env` é ignorado pelo Git; não coloque senha, secret, token ou chave nele.

Se não puder criar outra policy, informe `OCI_EXISTING_POLICY_OCID` com uma policy existente no mesmo compartment do AIDP. O `apply` preserva as statements atuais e acrescenta somente a do lab; o cleanup remove apenas essa statement. Use esta opção somente com autorização para alterar a policy compartilhada.

O exemplo usa `sa-saopaulo-1`. Se o AIDP estiver em outra região, altere `OCI_REGION` e confira a home region em `OCI_IAM_REGION`:

```bash
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" \
  iam region-subscription list --region "$OCI_REGION" --all
```

Autentique o `gh` e o OCI CLI com as contas corretas. Se você usa uma sessão interativa OCI CLI, pode reutilizar um profile já validado. O script de configuração remove apenas as variáveis `OCI_CLI_*` conflitantes do subprocesso administrativo; não altera sua sessão.

```bash
source <(sed 's/\r$//' config/lab.env)
gh auth status
oci session validate --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH"
```

## 2. Preparar o repositório de teste

Se ainda não criou o repositório, publique a cópia do lab:

```bash
git init --initial-branch "$GITHUB_BRANCH"
git check-ignore config/lab.env
git add README.md README.en.md .gitignore .gitattributes .github config scripts notebooks requirements.txt
git commit -m "Add AIDP UPST laboratory"
gh repo create "$GITHUB_REPOSITORY" --private --source=. --remote=origin --push
```

Se o repositório já existe, use uma cópia limpa dele:

```bash
LAB_SOURCE_DIR="$PWD"
gh repo clone "$GITHUB_REPOSITORY" ../oci-aidp-upst-existing
bash "$LAB_SOURCE_DIR/scripts/copy-to-repo.sh" ../oci-aidp-upst-existing
cd ../oci-aidp-upst-existing
cp config/lab.env.example config/lab.env
nano config/lab.env
source <(sed 's/\r$//' config/lab.env)
if ! git rev-parse --verify HEAD >/dev/null 2>&1; then
  git symbolic-ref HEAD "refs/heads/$GITHUB_BRANCH"
fi
git add .github config scripts notebooks requirements.txt .gitignore .gitattributes OCI-AIDP-UPST-LAB.md OCI-AIDP-UPST-LAB.en.md
git diff --cached --stat
git commit -m "Add AIDP UPST laboratory"
git push -u origin "$GITHUB_BRANCH"
```

O helper não substitui arquivos existentes. Em um repositório com README próprio, o procedimento do lab é copiado como `OCI-AIDP-UPST-LAB.md`. Mantenha os arquivos de workflow e scripts na raiz do repositório de teste. Confirme o `GITHUB_BRANCH` após o clone.

Ative o subject OIDC padrão com IDs imutáveis **no repositório de teste**, agora que ele existe:

```bash
source <(sed 's/\r$//' config/lab.env)
gh api --method PUT "repos/$GITHUB_REPOSITORY/actions/oidc/customization/sub" \
  --input - <<< '{"use_default":true,"use_immutable_subject":true}'
```

## 3. Revisar e implantar

```bash
bash scripts/configure.sh plan
cat .generated/app.json .generated/user.json .generated/trust.json
cat .generated/group.json .generated/policy.json
bash scripts/configure.sh apply
```

`plan` faz consultas e gera arquivos locais para revisão. `apply` cria o aplicativo OAuth, o usuário de serviço e o grupo; desativa para esse usuário o login no Console e a emissão de API keys, auth tokens, customer secret keys, credenciais de banco de dados, OAuth2 e SMTP; cria uma policy IAM `use ai-data-platforms` no compartment do AIDP ou acrescenta a statement equivalente à policy informada; cria a trust que liga o subject imutável do GitHub ao usuário; concede `USER` ao **OCID do usuário** no workspace; e cadastra variáveis `AIDP_UPST_*` e o secret `AIDP_UPST_CLIENT_SECRET` no repositório de teste. O script registra IDs em `.state/resources.json` para retomar uma falha e limpar depois. Preserve `.state` e `.generated`.

O usuário é criado no Identity Domain com `serviceUser=true`, não como uma conta pessoal comum. A policy IAM concede ao grupo do lab o verbo `use` para **todos os AIDP no compartment indicado**; a permissão `USER` do AIDP é concedida apenas ao workspace configurado. Para isolar também o alcance da policy IAM, use um compartment dedicado ao lab. O aplicativo OAuth continua tendo um `client_secret` persistente no GitHub Actions Secrets.

O operador precisa ter permissão para atualizar o RBAC do workspace. Se o grant falhar, consulte o passo informado no erro, ajuste a permissão administrativa e repita `apply` sem apagar o estado.

## 4. Validar no GitHub

```bash
source <(sed 's/\r$//' config/lab.env)
gh workflow run oci-aidp-upst.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH"
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-aidp-upst.yml --limit 5
RUN_ID=COLE_O_ID_DA_EXECUCAO
gh run watch "$RUN_ID" --repo "$GITHUB_REPOSITORY" --exit-status
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log |
  rg 'OIDC do GitHub obtido|Troca JWT por UPST concluida|Usuario de servico representado|ListAiDataPlatformWorkspaces retornou|Notebook confirmado'
```

Resultado esperado: subject OIDC imutável confirmado; UPST emitido para o OCID do usuário de serviço; listagem AIDP com HTTP 200; notebook confirmado no workspace. O AIDP valida a requisição OCI assinada com o UPST e a chave privada efêmera. O notebook de exemplo é enviado para a **raiz** do workspace, onde a permissão `USER` documenta criação de arquivos. O upload permanece no AIDP até a limpeza manual dos dados do teste.

Para outro notebook versionado ou outro workspace autorizado:

```bash
gh workflow run oci-aidp-upst.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" \
  -f workspace_key=CHAVE_DO_WORKSPACE \
  -f notebook_file=notebooks/outro.ipynb \
  -f destination_path=outro.ipynb
```

O `apply` concede `USER` somente ao workspace de `config/lab.env`. Para testar outro workspace, um administrador deve conceder a mesma permissão ao usuário de serviço nesse workspace e depois revogá-la. Um destino em subpasta também pode exigir permissão adicional na pasta.

Para examinar uma falha sem imprimir tokens:

```bash
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log-failed
```

## 5. Testar rejeições

Depois do teste positivo, execute duas rejeições esperadas:

```bash
gh workflow run oci-aidp-upst.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" \
  -f test_case=wrong-audience
gh workflow run oci-aidp-upst.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" \
  -f test_case=bad-secret
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-aidp-upst.yml --limit 5
```

Para cada run, execute `gh run watch ID --repo "$GITHUB_REPOSITORY" --exit-status`. Cada um deve terminar verde com `Teste negativo aprovado: Troca de token rejeitado com HTTP ...`. Esses testes não alteram o secret nem a trust armazenados.

## 6. Limpar

Primeiro remova os notebooks criados pelo teste. O nome padrão aparece no log (`Notebook confirmado...`) e é exclusivo do run. Para cada nome padrão, com o mesmo perfil administrativo e `config/lab.env` usados no `apply`:

```bash
bash scripts/delete-notebook.sh oidc-upst-lab-RUN_ID-ATTEMPT.ipynb
```

O helper confere o notebook antes de excluí-lo e aceita apenas o formato de nome padrão do lab. Para destinos personalizados ou outro workspace, use a interface AIDP ou a [API de exclusão de notebook](https://docs.oracle.com/en/cloud/paas/ai-data-platform/aiwap/op-aidataplatforms-aidataplatformid-workspaces-workspacekey-notebook-api-contents-contentpath-delete.html) e confira o alvo antes de excluir.

Depois, **na mesma pasta local onde o `apply` foi executado**:

```bash
bash scripts/cleanup.sh plan
bash scripts/cleanup.sh apply
cat .state/resources.json
```

A limpeza desabilita o workflow, revoga a permissão `USER` do usuário de serviço no workspace, desativa o app e exclui a policy dedicada, a trust, o grupo, o usuário e o app criados pelo lab. Quando uma policy compartilhada foi usada, remove somente a statement do lab e preserva a policy. Também remove as variáveis e o secret `AIDP_UPST_*` do repositório. A instância AIDP, o workspace, o Identity Domain, o compartment e o repositório GitHub são preservados. Se o cleanup falhar, corrija a causa e repita `apply` do cleanup com o estado intacto.

Opcionalmente, exclua o repositório GitHub de teste depois de confirmar que ele não contém outros projetos. O lab não o exclui automaticamente.

## Referências

- [Troca de JWT por UPST e impersonação](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/json_web_token_exchange.htm)
- [Modelo de permissões do AIDP](https://docs.oracle.com/en/cloud/paas/ai-data-platform/aidug/permissions-model.html)
- [API para permissões do workspace](https://docs.oracle.com/en/cloud/paas/ai-data-platform/aiwap/op-aidataplatforms-aidataplatformid-workspaces-workspacekey-actions-managepermission-post.html)
