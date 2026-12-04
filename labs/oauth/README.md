# Lab OAUTH: OAuth Access Token e impersonação

[Leia este arquivo em inglês](README.en.md)

Este laboratório usa o OIDC do GitHub para obter um OAuth Access Token e consultar o usuário de serviço por ID na API Users do Identity Domain. O workflow roda em um runner hospedado no GitHub.

**O Client Secret do aplicativo é uma credencial persistente.** Ele fica em Actions Secrets; o token recebido é temporário. Não há geração de chave RSA pelo runner neste fluxo.

O fluxo utiliza impersonação de um service user conforme a [documentação oficial da Oracle](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/token_exchange_grant_type_oauth.htm). A implantação e a limpeza são administradas por uma sessão OCI CLI local. O aplicativo de execução não recebe papel administrativo.

Confirme a integração executando o teste positivo e os testes de rejeição descritos neste guia. A conclusão exige verificar a troca de token e a chamada de API no domínio de destino. Os testes simulados do repositório são uma verificação complementar.

## Pré-requisitos

- Linux ou WSL com Bash, Git, Python 3.10+, OCI CLI, GitHub CLI, `jq` e `sed`.
- Git com nome/e-mail configurados e GitHub com permissão de administrar o repositório de teste.
- Administração do Identity Domain para criar aplicativo, usuário de serviço, trust e atribuição de AppRole.
- Identity Domain sem outra trust para o emissor GitHub. Execute os labs sequencialmente com limpeza entre eles, ou use domínios diferentes.
- Use um **Identity Domain dedicado ao laboratório**. O service user recebe `User Administrator` para a API Users. Esse papel permite administrar usuários e grupos; embora o teste só faça GET, a permissão não é somente leitura. O papel não concede, por si só, acesso a buckets ou a outros serviços OCI.

```bash
git --version
python3 --version
oci --version
gh --version
jq --version
oci identity-domains identity-propagation-trust create \
  --help | grep 'impersonation-service-users'
```

O último comando precisa oferecer `--impersonation-service-users`. Se faltarem, atualize o OCI CLI antes de continuar.

## 1. Preparar o repositório GitHub

Siga o [procedimento comum de preparação do GitHub](https://github.com/wuilber002/oci-github-actions-oidc/blob/main/docs/github-repository.md), usando `LAB=oauth`. Ele cobre repositório novo ou existente, cópia dos arquivos, publicação na branch padrão e conferência do workflow.

Se já concluiu esse procedimento, continue abaixo. Execute os comandos **na raiz do repositório de teste**, onde estão `scripts/` e `config/`, e não dentro da pasta do catálogo. Uma pasta sem `.git` também pode gerar os parâmetros com a opção `--repository`, descrita abaixo.

## 2. Consultar o OCI e gerar a configuração local

Escolha uma das opções de autenticação abaixo e depois continue na geração dos parâmetros.

### Opção A: reutilizar a autenticação do terminal

Use a autenticação OCI CLI já disponível no mesmo terminal. As variáveis precisam estar **exportadas** para que os scripts possam herdá-las. Se o comando abaixo funciona, não é necessário refazer o login:

```bash
oci iam region-subscription list --all --output table
```

O preparador respeita a seleção nativa do CLI (`OCI_CLI_AUTH`, `OCI_CLI_PROFILE`, `OCI_CLI_CONFIG_FILE` e credenciais exportadas). Para descobrir os parâmetros não secretos, usa `OCI_CLI_TENANCY` e `OCI_CLI_REGION` antes dos valores do profile. Não exige arquivo de configuração quando esses dados estão disponíveis no ambiente.

Somente variáveis reconhecidas pelo OCI CLI são herdadas dessa forma. Uma configuração construída dentro de um programa SDK não configura o CLI automaticamente. [Variáveis e precedência oficiais do OCI CLI](https://docs.oracle.com/en-us/iaas/Content/API/SDKDocs/clienvironmentvariables.htm)

### Opção B: autenticar com uma sessão dedicada

Se ainda não possui autenticação, crie uma sessão dedicada:

```bash
OCI_ADMIN_PROFILE=OAUTH_LAB_ADMIN
OCI_LOGIN_REGION=sa-saopaulo-1
oci session authenticate --region "$OCI_LOGIN_REGION" --profile-name "$OCI_ADMIN_PROFILE"
oci session validate --profile "$OCI_ADMIN_PROFILE" --auth security_token
export OCI_CLI_PROFILE="$OCI_ADMIN_PROFILE"
export OCI_CLI_AUTH=security_token
```

Substitua a região pela correspondente à tenancy. A identidade autenticada precisa consultar a tenancy e administrar o Identity Domain selecionado. Sessões, chaves e tokens administrativos permanecem no terminal local.

### Gerar os parâmetros com a autenticação selecionada

As próximas etapas são iguais para as duas opções de autenticação. Se a pasta local já possui Git e `origin`, gere o plano com o comando abaixo. Para uma pasta extraída de ZIP, use a alternativa com `--repository` logo a seguir:

```bash
bash scripts/prepare-env.sh plan
cat .generated/environment-plan.json
```

Se a pasta foi extraída de um ZIP ou ainda não possui `.git`, informe o repositório remoto explicitamente. Ele precisa existir no GitHub; a pasta local não precisa ser um checkout:

```bash
GITHUB_REPOSITORY=seu-usuario/oci-oauth-lab
bash scripts/prepare-env.sh plan --repository "$GITHUB_REPOSITORY"
bash scripts/prepare-env.sh apply --repository "$GITHUB_REPOSITORY"
```

Use o mesmo `--repository` nas consultas e na geração. Se precisar selecionar domínio, acrescente também `--domain-id`. A criação e a publicação do repositório continuam descritas no guia comum; o workflow só pode ser executado após publicar seus arquivos na branch padrão.

Sem `--repository`, o comando descobre o destino pelo remoto `origin`. Em ambos os modos, consulta sua branch padrão e seu ID numérico, obtém a tenancy/região do ambiente ou do profile OCI e localiza a home region e o Identity Domain. Nomes exclusivos de aplicativo, trust e service user são derivados do ID do repositório. Não solicita nem imprime Client Secret, tokens ou chaves.

Se existir exatamente um domínio ativo na raiz da tenancy, ele é selecionado. Se houver vários ou o domínio estiver em outro compartment, informe seu OCID explicitamente no plano e na aplicação:

```bash
OCI_DOMAIN_ID=SUBSTITUA_PELO_OCID_DO_DOMINIO
bash scripts/prepare-env.sh plan --domain-id "$OCI_DOMAIN_ID"
```

Depois de revisar o domínio selecionado, use o comando correspondente para gerar `config/lab.env`:

```bash
# Seleção automática de um único domínio ativo:
bash scripts/prepare-env.sh apply
```

Ou, se selecionou um domínio explicitamente:

```bash
bash scripts/prepare-env.sh apply --domain-id "$OCI_DOMAIN_ID"
```

Confira o arquivo gerado e carregue os parâmetros locais:

```bash
cat config/lab.env
source <(sed 's/\r$//' config/lab.env)
bash scripts/configure.sh check
```

| Parâmetro | Origem |
| --- | --- |
| `GITHUB_REPOSITORY`, `GITHUB_BRANCH` | Repositório remoto e branch padrão consultados no GitHub |
| `OCI_DOMAIN_URL` | Domínio OCI selecionado na consulta |
| `OCI_ADMIN_PROFILE`, `OCI_ADMIN_AUTH` | `inherit` preserva a seleção do CLI no terminal; somente opções explícitas são fixadas |
| `OCI_REGION` | Região consultada no ambiente ou profile |
| `OCI_APP_NAME`, `OCI_TRUST_NAME`, `OCI_SERVICE_USER` | Nomes derivados do ID numérico do repositório |
| `OIDC_AUDIENCE` | Audience exclusiva derivada do mesmo identificador |
| `OCI_SCOPE` | `urn:opc:idm:__myscopes__`, usado para o teste da API Users |

`prepare-env.sh` consulta os serviços e gera somente arquivos locais. O Identity Domain é preexistente e não é criado nem removido pelo lab. Aplicativo, service user, grant e trust são criados na próxima etapa e registrados para limpeza. Este laboratório não precisa de bucket nem compartment dedicado.

Não é necessário copiar `lab.env.example`: ele é apenas uma referência de campos. Para atualizar um `lab.env` já existente antes da implantação, repita o comando de preparação com `--refresh`. Para escolher outro prefixo de nomes, use `--name prefixo-exclusivo` no plano e na aplicação. Alterações são bloqueadas se houver estado de integração nessa cópia; conclua a limpeza e use uma cópia limpa para outro ambiente.

As variáveis de credenciais não são copiadas para `lab.env`, `.generated` ou `.state`; devem continuar exportadas para preparar, implantar e limpar. Para sobrescrever opções pontualmente, use `--profile NOME`, `--auth METODO` ou `--config-file /caminho/oci-config`. Somente essas escolhas explícitas são registradas como parâmetros locais. Se a tenancy ou região não puderem ser identificadas, informe `--tenancy-id OCID` ou `--region sa-saopaulo-1`. Não execute os scripts com `bash -x` ou `oci --debug` e não publique arquivos locais de configuração ou estado.

## 3. Revisar o plano e implantar

```bash
bash scripts/configure.sh plan
cat .generated/app.json
cat .generated/user.json
cat .generated/trust.json
cat .generated/grant.json
```

O plano consulta permissões e recursos e escreve somente arquivos locais. IDs marcados nos modelos são substituídos durante o `apply`. Não reutiliza nomes de recursos alheios nem altera trusts existentes.

```bash
bash scripts/configure.sh apply
cat .state/resources.json
```

O `apply` cria e registra, em ordem:

1. Aplicativo OAuth confidencial sem App Roles administrativas; ativa o aplicativo.
2. Usuário dedicado com `serviceUser=true`, sem senha nem API key.
3. Grant de `User Administrator` ao service user. A permissão fica no usuário, não no app.
4. Trust que autoriza o Client ID e mapeia o `sub` exato do GitHub para esse service user.
5. Variáveis com prefixo `OAUTH_` e secret `OAUTH_CLIENT_SECRET` no repositório de teste.

A trust OAuth usa `clientClaimName=aud` e `clientClaimValues` para restringir a audience. A regra de impersonação exige o `sub` exato do repositório e da branch, sem wildcard. Durante a configuração, o script consulta o prefixo padrão de subject do GitHub e suporta tanto o formato clássico quanto o formato imutável, que inclui os IDs do dono e do repositório. O lab interrompe se o repositório usar uma personalização de subject. Este lab não usa `claimValidations` do fluxo RPST e não exige, no servidor, o caminho do workflow. Restrinja quem pode modificar ou executar workflows na branch autorizada. Não configure um GitHub Environment sem adaptar a trust: ele altera o formato do `sub`.

O Client Secret passa da resposta OCI, em memória, para o stdin de `gh secret set`. Não é gravado em `.generated`, `.state`, argumentos de comando ou logs. Os demais parâmetros são Actions Variables. Nomes `OAUTH_` já existentes no GitHub fazem o primeiro cadastro parar, para não sobrescrever uma configuração anterior.

Se uma etapa falhar, corrija a causa e repita `apply`. O estado evita recriar recursos já registrados. Não apague `.state` para tentar novamente. Existe uma janela entre a criação remota e a gravação local do ID; se o processo morrer exatamente nela, procure o recurso pelo nome e reconcilie manualmente antes de continuar. Não há rollback automático.

Todos os passos de implantação usam `oci` e `gh`. Os JSONs em `.generated/` permitem revisar o conteúdo enviado. A criação do usuário usa `oci raw-request` com o corpo REST SCIM de `.generated/user.json`, conforme a documentação; o ID retornado é salvo antes de continuar. O script exige `serviceUser=true` antes de atribuir privilégios e verifica o status HTTP, pois `raw-request` pode terminar com código zero mesmo em respostas HTTP de erro. Os comandos correspondentes a cada recurso estão em `scripts/manage.py`; as funções `domain()` e `oci()` acrescentam endpoint, profile e autenticação local. Para reproduzir uma operação isolada, consulte seu `--help` e use `--request-body file://.generated/user.json` no `raw-request` para o usuário e `--from-json file://...` nos demais comandos; não repita criações fora do controle de estado.

## 4. Validar a execução positiva

```bash
source <(sed 's/\r$//' config/lab.env)
gh variable list --repo "$GITHUB_REPOSITORY"
gh secret list --repo "$GITHUB_REPOSITORY"
gh workflow run oci-oauth-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=positive
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-oauth-integration.yml --limit 5
```

Copie o ID da execução desejada; aguarde a conclusão e consulte apenas o resultado:

```bash
RUN_ID=SUBSTITUA_PELO_ID_DA_EXECUCAO
gh run watch "$RUN_ID" --repo "$GITHUB_REPOSITORY" --exit-status
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log |
  sed -nE 's/^.*(OIDC do GitHub obtido\.|Troca JWT por .* concluida\.|Identity Domain validado: .*|Usuario de servico .*|Acesso OCI validado: .*|Objetos nesta pagina: [0-9]+)$/\1/p'
```

Resultado esperado:

```text
OIDC do GitHub obtido.
Troca JWT por OAuth Access Token concluida.
Identity Domain validado: GetUser retornou HTTP 200.
Usuario de servico consultado: ID corresponde ao lab.
```

O sucesso exige o workflow terminar com código zero **e** a mensagem da API retornar HTTP 200. Uma saída filtrada vazia não é sucesso. No UPST, zero objetos também é sucesso; o número depende do bucket. O runner não imprime nomes de objetos, dados do usuário, chaves nem tokens fora dos comandos de mascaramento do GitHub.

Em caso de falha:

```bash
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log-failed
```

Em uma falha de regra de impersonação, o log apresenta `GitHub OIDC sub`. Esse claim não é o JWT e permite comparar o contexto efetivo da execução com a regra registrada na trust.

## 5. Testar rejeições

Execute somente **depois de obter sucesso no teste positivo**, para evitar confundir uma falha de configuração com aplicação correta das restrições.

```bash
gh workflow run oci-oauth-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=wrong-audience
gh workflow run oci-oauth-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=bad-secret
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-oauth-integration.yml --limit 5
```

Para cada execução, use o ID correspondente em `gh run watch --exit-status` e veja o resultado:

```bash
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log |
  sed -nE 's/^.*(Teste negativo aprovado: .*)$/\1/p'
```

Cada teste deve terminar verde com `Teste negativo aprovado: Troca de token rejeitado com HTTP ...`. O runner só considera aprovadas rejeições 400, 401 ou 403 da troca; falhas de rede/5xx falham o job. Se a troca indevida for aceita, o job falha. Esses testes não alteram o secret armazenado nem a trust; a audience ou o segredo são substituídos somente em memória nessa execução.

O bloqueio de branch/repositório no Python protege a execução normal, mas não substitui um teste das regras no servidor. As condições da trust são o controle OCI efetivo. Para comprovar rejeição de outra origem, é necessário executar um workflow dessa origem com um JWT verdadeiro, sem desabilitar as condições na trust.

## 6. Remover toda a integração criada pelo lab

Na mesma pasta de implantação, com `config/lab.env`, `.generated/` e `.state/` preservados:

```bash
source <(sed 's/\r$//' config/lab.env)
bash scripts/cleanup.sh plan
bash scripts/cleanup.sh apply
cat .state/resources.json
```

A limpeza confere contexto, nomes e IDs registrados. Desabilita o workflow, desativa o app, remove o grant de AppRole, a trust, o service user, o aplicativo OAuth e todas as variáveis/secrets registradas pelo lab. Não exclui recursos preexistentes. Ao concluir, também remove `config/lab.env` se o arquivo foi gerado por `prepare-env.sh` e permanece sem alterações. Se o arquivo foi editado, ele é preservado para revisão e remoção manual. O registro fica em `.state/env-preparation.json`.

Se falhar, corrija a causa e repita `cleanup.sh apply`: os passos concluídos ficam no estado e não são repetidos. O campo `cleanup_complete` deve ser `true` ao concluir. Depois, `configure.sh apply` bloqueia reutilizar o estado; use uma cópia limpa para novo teste.

Confirme também o GitHub:

```bash
gh workflow list --repo "$GITHUB_REPOSITORY" --all
gh variable list --repo "$GITHUB_REPOSITORY"
gh secret list --repo "$GITHUB_REPOSITORY"
```

O workflow fica desabilitado e não devem restar nomes com prefixo `OAUTH_`. Os IDs excluídos continuam registrados para auditoria; não são credenciais. Tokens já emitidos expiram naturalmente; remover permissões é sujeito à propagação IAM. Não remova o Identity Domain para limpar somente esta integração.

### Excluir também o repositório de teste

Opcional, depois da limpeza. Isso exclui arquivos, histórico e execuções remotos. A cópia local permanece. Confira que a variável aponta para o repo de teste, não para o catálogo público:

```bash
printf 'Repositorio de TESTE que sera excluido: %s\n' "$GITHUB_REPOSITORY"
gh auth refresh --hostname github.com --scopes delete_repo
gh repo delete "$GITHUB_REPOSITORY"
```

O GitHub CLI pede confirmação. Em repositório compartilhado, remova apenas os arquivos do lab por commit/revisão e mantenha o repositório.

### Encerrar a sessão local

Se reutilizou uma autenticação preexistente, preserve seus profiles e credenciais. Execute o bloco abaixo somente se criou a sessão dedicada deste guia, depois de concluir todas as consultas e exclusões:

```bash
OCI_SESSION_PROFILE=OAUTH_LAB_ADMIN
if [[ -n "${OCI_CLI_CONFIG_FILE:-}" ]]; then
  oci --config-file "$OCI_CLI_CONFIG_FILE" session terminate --profile "$OCI_SESSION_PROFILE"
else
  oci session terminate --profile "$OCI_SESSION_PROFILE"
fi
```

Encerre somente o profile dedicado criado para o lab: o comando remove os arquivos dessa sessão. O arquivo de parâmetros gerado já é removido pela limpeza se não foi alterado. Os arquivos ignorados de estado permanecem como registro local. Para apagar também o estado/contexto, depois de conferir a limpeza e guardar o registro necessário:

```bash
# Execute somente na raiz da copia de teste e depois do cleanup concluido.
python3 -c 'import json,shutil; s=json.load(open(".state/resources.json")); assert s.get("cleanup_complete") is True; [shutil.rmtree(p) for p in (".state", ".generated")]'
```

## Diagnóstico

Em falhas OCI, o script apresenta os campos estruturados disponíveis: status HTTP, código, mensagem sanitizada e Request ID. Cabeçalhos, credenciais e respostas brutas não são exibidos. Preserve o estado e use esses campos para distinguir validação de atributos, autenticação e autorização antes de repetir `apply`.

| Sintoma | Correção |
| --- | --- |
| Campo inválido/vazio | Revise a consulta de `prepare-env.sh plan` e gere o arquivo antes da implantação; use `--refresh` somente se ainda não houver estado de integração |
| Mais de um domínio ativo | Informe `--domain-id` no plano e na aplicação, usando o OCID do domínio de teste |
| Profile não encontrado ou sessão expirada | Crie/renove a sessão com o profile informado em `--profile` |
| Outra trust GitHub no domínio | Limpe a integração anterior ou use um domínio dedicado; não sobrescreva trust existente |
| Nome já existe | Use nomes exclusivos; não apague um recurso de outra integração |
| CLI falha na administração | Renove a sessão local e confira permissões no Identity Domain |
| Troca 400/401/403 | Confira secret, app ativo, `oauthClients`, issuer, audience, sub, branch e workflow; preserve o estado |
| OAuth troca funciona mas Users retorna 403 | Confira o grant do service user, scope e propagação das permissões |
| Workflow não aparece | Publique `.github/workflows/` na raiz e na branch padrão do repo de teste |
| Exclusão falha por recurso removido manualmente | Reconcile o ID e o checkpoint no estado com a auditoria antes de retomar; o script não ignora erros remotos automaticamente |

Não publique `config/lab.env`, `.state`, `.generated`, chaves ou tokens. Para manter o lab reproduzível, preserve caminhos do workflow e do script; eles fazem parte da configuração de confiança.
