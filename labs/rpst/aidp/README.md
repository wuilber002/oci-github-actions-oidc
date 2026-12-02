# Laboratório GitHub Actions → RPST → Oracle AI Data Platform

Este laboratório entrega um exemplo reproduzível de GitHub Actions para Oracle AI Data Platform (AIDP). O job obtém um JWT OIDC do GitHub, troca-o por um RPST temporário no OCI e usa a CLI oficial AIDP com autenticação security_token.

O Python gera uma chave privada RSA efêmera, obtém o RPST e prepara um profile OCI em RUNNER_TEMP. O token, a chave e o profile recebem permissão 0600, não são enviados aos logs, outputs ou artifacts, e deixam de existir junto com o runner.

## Arquivos do laboratório

| Arquivo | Função |
| --- | --- |
| `README.md` | Procedimento de configuração, teste e limpeza. |
| `.github/workflows/oci-aidp-rpst.yml` | Workflow acionado manualmente: obtém o RPST, instala a CLI AIDP, envia o notebook e confirma o arquivo. |
| `config/lab.env.example` | Modelo das variáveis locais do laboratório. Copie para `config/lab.env` e preencha com os dados do seu ambiente. |
| `config/app.json` | Modelo do aplicativo OAuth confidencial criado no Identity Domain. |
| `config/trust.json` | Modelo da Identity Propagation Trust que aceita o JWT do GitHub e define a identidade federada. |
| `scripts/configure.sh` | Verifica o ambiente, gera o plano e cria app, trust, policy e configurações do repositório GitHub. |
| `scripts/render.jq` | Monta a statement IAM limitada ao repositório, workflow, domínio e compartment configurados. |
| `scripts/exchange_rpst.py` | Solicita o JWT OIDC ao GitHub, gera o par RSA efêmero, troca o JWT por RPST e prepara o profile temporário para a CLI. |
| `notebooks/hello.ipynb` | Notebook mínimo enviado ao workspace para comprovar escrita e leitura no AIDP. Suas células não são executadas pelo workflow. |
| `docs/oidc-rpst-aidp.svg` | Ilustra as claims do JWT, sua propagação ao RPST, a policy IAM e o grant do workspace AIDP. |
| `requirements.txt` | Dependências Python instaladas no runner para a troca de token. |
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

- Repositório GitHub de teste, GitHub CLI, OCI CLI, jq, git e sha256sum no Linux/WSL.
- Perfil administrativo OCI autorizado a criar aplicativo, trust e policy ou atualizar uma policy compartilhada explicitamente informada.
- Instância AIDP existente no compartment. Este laboratório não cria instância, workspace ou dados.
- Subject OIDC padrão e imutável do GitHub.

## Configuração

    cp config/lab.env.example config/lab.env
    nano config/lab.env
    bash scripts/configure.sh check

Preencha OCI_AIDP_ID com o OCID da instância AIDP. Os exemplos usam sa-saopaulo-1.
Preencha `AIDP_WORKSPACE_KEY` com a chave de um workspace existente. Ela é o valor padrão do workflow e pode ser substituída ao disparar cada execução. O teste padrão envia `notebooks/hello.ipynb` para `/Workspace/Shared/oidc-rpst-lab-RUN_ID-ATTEMPT.ipynb` nesse workspace.

Se a tenancy já atingiu o limite de policies, informe em `OCI_EXISTING_POLICY_OCID` o OCID de uma policy existente no mesmo compartment do AIDP. O laboratório preserva as statements existentes, inclui somente a statement restrita ao seu repositório e a remove durante a limpeza. Não informe uma policy compartilhada sem autorização do respectivo proprietário.

Ative o subject OIDC imutável uma vez no repositório de teste:

    source <(sed 's/\r$//' config/lab.env)
    gh api --method PUT "repos/$GITHUB_REPOSITORY/actions/oidc/customization/sub" \
      --input - <<< '{"use_default":true,"use_immutable_subject":true}'

## Criar ou atualizar o repositório de teste

Para um repositório novo:

    source <(sed 's/\r$//' config/lab.env)
    git init --initial-branch "$GITHUB_BRANCH"
    git add README.md .gitignore .gitattributes .github config docs scripts notebooks requirements.txt
    git commit -m "Add AIDP RPST laboratory"
    gh repo create "$GITHUB_REPOSITORY" --private --source=. --remote=origin --push

Para um repositório existente, execute a partir deste lab:

    bash scripts/copy-to-repo.sh /caminho/para/o/clone

Continue na pasta de destino.

## Criar a integração

Autentique o OCI CLI com o profile administrativo indicado no arquivo local e execute:

    bash scripts/configure.sh plan
    cat .generated/trust.json
    cat .generated/policy.txt
    bash scripts/configure.sh apply

O apply cria aplicativo OAuth e Identity Propagation Trust. Por padrão, também cria uma policy limitada ao compartment AIDP e às claims do repositório e workflow. Se `OCI_EXISTING_POLICY_OCID` estiver preenchido, adiciona somente essa statement à policy informada, com controle de concorrência, sem substituir as statements existentes. Também cadastra as variáveis e o secret no repositório de teste.

## Executar

    source <(sed 's/\r$//' config/lab.env)
    gh workflow run oci-aidp-rpst.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH"
    gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-aidp-rpst.yml --limit 1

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

    bash scripts/cleanup.sh plan
    bash scripts/cleanup.sh apply

A limpeza remove apenas aplicativo, trust, variáveis/secrets e workflow criados pelo lab. Quando o lab cria uma policy dedicada, ela também é removida. Quando reutiliza uma policy existente, a limpeza remove somente a statement específica do lab e preserva a policy e suas demais statements. A instância AIDP, seus workspaces, dados, compartment, domínio e repositório são preservados. O notebook enviado fica no workspace até ser removido pelo operador; seu caminho aparece no log do job. Para excluí-lo, use esse caminho exato:

    aidp --auth security_token --profile "$OCI_ADMIN_PROFILE" --region "$OCI_REGION" \
      workspace-object delete "$OCI_AIDP_ID" "$AIDP_WORKSPACE_KEY" /Workspace/Shared/CAMINHO_DO_NOTEBOOK.ipynb

## Referências

- JWT para RPST: https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/token_exchange_grant_type_workload_id-federation.htm
- AIDP SDK e CLI: https://docs.oracle.com/en/cloud/paas/ai-data-platform/aiwap/sdkandcli.html
- CLI AIDP: https://github.com/oracle/aidataplatform-sdk/tree/main#cli
