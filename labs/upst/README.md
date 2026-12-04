# Lab UPST: UPST e impersonação para Object Storage

[Leia este arquivo em inglês](README.en.md)

Este laboratório usa o OIDC do GitHub para obter um UPST e listar até 10 objetos de um bucket privado com a identidade do usuário de serviço. O workflow roda em um runner hospedado no GitHub.

**O Client Secret do aplicativo é uma credencial persistente.** Ele fica em Actions Secrets; o token recebido é temporário. A chave RSA temporária é gerada em memória; a chave pública acompanha a troca e a privada assina as chamadas OCI.

O fluxo utiliza impersonação de um service user conforme a [documentação oficial da Oracle](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/json_web_token_exchange.htm). A implantação e a limpeza são administradas por uma sessão OCI CLI local. O aplicativo de execução não recebe papel administrativo.

Confirme a integração executando o teste positivo e os testes de rejeição descritos neste guia. A conclusão exige verificar a troca de token e a chamada de API no domínio de destino. Os testes simulados do repositório são uma verificação complementar.

## Pré-requisitos

- Linux ou WSL com Bash, Git, Python 3.10+, OCI CLI, GitHub CLI, `jq` e `sed`.
- Git com nome/e-mail configurados e GitHub com permissão de administrar o repositório de teste.
- Administração do Identity Domain para criar aplicativo, usuário de serviço, trust e grupo; permissão de criar policy no compartment do bucket.
- Identity Domain sem outra trust para o emissor GitHub. Execute os labs sequencialmente com limpeza entre eles, ou use domínios diferentes.
- Compartment e bucket privado existentes; namespace, região do bucket e home region da tenancy conhecidos. Não são criados nem alterados objetos no bucket.

```bash
git --version
python3 --version
oci --version
gh --version
jq --version
oci identity-domains identity-propagation-trust create --help
```

O último comando precisa oferecer `--impersonation-service-users` e `--claim-validations`. Se faltarem, atualize o OCI CLI antes de continuar.

## 1. Copiar o laboratório e preencher os parâmetros

Se começou pelo README principal, já está na pasta copiada; não repita a cópia. Caso contrário, na raiz do catálogo:

```bash
mkdir ../oci-upst-lab
cp -a labs/upst/. ../oci-upst-lab/
cd ../oci-upst-lab
```

Na raiz da cópia de teste, crie o arquivo local e preencha os parâmetros:

```bash
cp config/lab.env.example config/lab.env
nano config/lab.env
bash scripts/configure.sh check
```

Preencha somente `config/lab.env`, que é ignorado pelo Git. Não insira segredos nesse arquivo nem altere o exemplo público.

| Campo | Valor |
| --- | --- |
| `GITHUB_REPOSITORY` | `dono/repositorio` de teste, sem URL nem `.git` |
| `GITHUB_BRANCH` | Branch padrão, por exemplo `main` |
| `OCI_DOMAIN_URL` | URL HTTPS do Identity Domain, sem caminhos de API |
| `OCI_ADMIN_PROFILE` | Profile OCI CLI dedicado ao laboratório |
| `OCI_ADMIN_AUTH` | `security_token` para a sessão interativa local |
| `OCI_REGION` | Região para o login local e do bucket |
| `OCI_APP_NAME`, `OCI_TRUST_NAME` | Nomes exclusivos; os padrões podem ser mantidos |
| `OCI_SERVICE_USER` | Nome exclusivo para o usuário de serviço do lab |
| `OIDC_AUDIENCE` | Audience pedida ao GitHub e validada pela trust |
| `OCI_IAM_REGION` | Home region da tenancy, mesmo que o bucket esteja em outra região |
| `OCI_COMPARTMENT_OCID` | Compartment que contém o bucket |
| `OCI_NAMESPACE`, `OCI_BUCKET` | Namespace e nome do bucket existente |
| `OCI_GROUP_NAME`, `OCI_POLICY_NAME` | Nomes exclusivos para os recursos criados pelo lab |

O `check` valida apenas comandos instalados e formatos locais; não acessa os serviços nem confirma permissões.

## 2. Autenticar os CLIs

```bash
source <(sed 's/\r$//' config/lab.env)
gh auth login --hostname github.com --git-protocol https --web --scopes repo,workflow
gh auth setup-git --hostname github.com
gh auth status
oci session authenticate --region "$OCI_REGION" --profile-name "$OCI_ADMIN_PROFILE"
oci session validate --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH"
```

Se já estiver autenticado nas contas corretas, reutilize as sessões. A sessão administrativa OCI não vai para o GitHub. Não execute os scripts com `bash -x`, `oci --debug` ou gravação das respostas completas da API de aplicativos.

## 3. Preparar o repositório de teste

Escolha **uma** opção. Publique os arquivos na branch padrão; isso permite disparar o workflow manualmente.

### Criar um repositório novo

Na pasta copiada, depois de preencher o arquivo local:

```bash
bash scripts/configure.sh check
source <(sed 's/\r$//' config/lab.env)
git init --initial-branch "$GITHUB_BRANCH"
git check-ignore config/lab.env
git add README.md README.en.md .gitignore .gitattributes .github config scripts requirements.txt
git diff --cached --stat
git commit -m "Add OCI token exchange laboratory"
gh repo create "$GITHUB_REPOSITORY" --private --source=. --remote=origin --push
```

O formato `dono/repositorio` é aceito pelo GitHub CLI. A criação usa HTTPS ou SSH conforme a configuração do `gh`.

### Usar um repositório já criado

Esta opção atende um remoto vazio ou com histórico. Use uma pasta de destino nova:

```bash
bash scripts/configure.sh check
source <(sed 's/\r$//' config/lab.env)
LAB_SOURCE_DIR="$PWD"
LAB_TARGET_DIR="$(dirname "$LAB_SOURCE_DIR")/oci-existing-lab"
gh repo clone "$GITHUB_REPOSITORY" "$LAB_TARGET_DIR"
bash "$LAB_SOURCE_DIR/scripts/copy-to-repo.sh" "$LAB_TARGET_DIR"
cd "$LAB_TARGET_DIR"
if ! git rev-parse --verify HEAD >/dev/null 2>&1; then
  git symbolic-ref HEAD "refs/heads/$GITHUB_BRANCH"
fi
git branch --show-current
nano config/lab.env
source <(sed 's/\r$//' config/lab.env)
git check-ignore config/lab.env
git status --short
git add OCI-WIF-LAB.md OCI-WIF-LAB.en.md .gitignore .gitattributes .github config scripts requirements.txt
git diff --cached --stat
git commit -m "Add OCI token exchange laboratory"
git push -u origin "$GITHUB_BRANCH"
```

Se houver histórico, ajuste `GITHUB_BRANCH` para a branch padrão selecionada pelo clone. O helper preserva o README existente e cria `OCI-WIF-LAB.md`; não copia `.git`, `.state` nem `.generated`. Interrompe antes de copiar se algum arquivo do lab já existe. Nesse caso, use um repositório dedicado ou integre manualmente. Revise todos os arquivos staged antes do commit; políticas de branch podem exigir pull request.

Continue **na raiz do repositório de teste**, onde estão os scripts e `config/lab.env`.

## 4. Revisar o plano e implantar

```bash
bash scripts/configure.sh plan
cat .generated/app.json
cat .generated/user.json
cat .generated/trust.json
cat .generated/group.json
cat .generated/policy.json
```

O plano consulta permissões e recursos e escreve somente arquivos locais. IDs marcados nos modelos são substituídos durante o `apply`. Não reutiliza nomes de recursos alheios nem altera trusts existentes.

```bash
bash scripts/configure.sh apply
cat .state/resources.json
```

O `apply` cria e registra, em ordem:

1. Aplicativo OAuth confidencial sem App Roles administrativas; ativa o aplicativo.
2. Usuário dedicado com `serviceUser=true`, sem senha nem API key.
3. Grupo dedicado contendo esse usuário; policy `inspect objects` restrita ao bucket.
4. Trust que autoriza o Client ID e mapeia o `sub` exato do GitHub para esse service user.
5. Variáveis com prefixo `UPST_` e secret `UPST_CLIENT_SECRET` no repositório de teste.

A trust valida audience, nome e ID do repositório, branch e caminho exato do workflow. A condição de impersonação também exige o `sub` da branch, sem wildcard. Não configure um GitHub Environment sem adaptar a trust: ele altera o formato do `sub`.

O Client Secret passa da resposta OCI, em memória, para o stdin de `gh secret set`. Não é gravado em `.generated`, `.state`, argumentos de comando ou logs. Os demais parâmetros são Actions Variables. Nomes `UPST_` já existentes no GitHub fazem o primeiro cadastro parar, para não sobrescrever uma configuração anterior.

Se uma etapa falhar, corrija a causa e repita `apply`. O estado evita recriar recursos já registrados. Não apague `.state` para tentar novamente. Existe uma janela entre a criação remota e a gravação local do ID; se o processo morrer exatamente nela, procure o recurso pelo nome e reconcilie manualmente antes de continuar. Não há rollback automático.

Todos os passos de implantação usam `oci` e `gh`. Os JSONs em `.generated/` permitem revisar o conteúdo enviado. Os comandos correspondentes a cada recurso estão em `scripts/manage.py`; as funções `domain()` e `oci()` acrescentam endpoint, profile e autenticação local. Para reproduzir uma operação isolada, consulte seu `--help` e use o JSON gerado com `--from-json file://...`; não repita criações fora do controle de estado.

## 5. Validar a execução positiva

```bash
source <(sed 's/\r$//' config/lab.env)
gh variable list --repo "$GITHUB_REPOSITORY"
gh secret list --repo "$GITHUB_REPOSITORY"
gh workflow run oci-upst-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=positive
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-upst-integration.yml --limit 5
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
Troca JWT por UPST concluida.
Usuario de servico representado: OCID corresponde ao lab.
Acesso OCI validado: ListObjects retornou HTTP 200
Objetos nesta pagina: 0
```

O sucesso exige o workflow terminar com código zero **e** a mensagem da API retornar HTTP 200. Uma saída filtrada vazia não é sucesso. No UPST, zero objetos também é sucesso; o número depende do bucket. O runner não imprime nomes de objetos, dados do usuário, chaves nem tokens fora dos comandos de mascaramento do GitHub.

Em caso de falha:

```bash
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log-failed
```

## 6. Testar rejeições

Execute somente **depois de obter sucesso no teste positivo**, para evitar confundir uma falha de configuração com aplicação correta das restrições.

```bash
gh workflow run oci-upst-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=wrong-audience
gh workflow run oci-upst-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=bad-secret
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-upst-integration.yml --limit 5
```

Para cada execução, use o ID correspondente em `gh run watch --exit-status` e veja o resultado:

```bash
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log |
  sed -nE 's/^.*(Teste negativo aprovado: .*)$/\1/p'
```

Cada teste deve terminar verde com `Teste negativo aprovado: Troca de token rejeitado com HTTP ...`. O runner só considera aprovadas rejeições 400, 401 ou 403 da troca; falhas de rede/5xx falham o job. Se a troca indevida for aceita, o job falha. Esses testes não alteram o secret armazenado nem a trust; a audience ou o segredo são substituídos somente em memória nessa execução.

O bloqueio de branch/repositório no Python protege a execução normal, mas não substitui um teste das regras no servidor. As condições da trust são o controle OCI efetivo. Para comprovar rejeição de outra origem, é necessário executar um workflow dessa origem com um JWT verdadeiro, sem desabilitar as condições na trust.

## 7. Remover toda a integração criada pelo lab

Na mesma pasta de implantação, com `config/lab.env`, `.generated/` e `.state/` preservados:

```bash
bash scripts/cleanup.sh plan
bash scripts/cleanup.sh apply
cat .state/resources.json
```

A limpeza confere contexto, nomes e IDs registrados. Desabilita o workflow, desativa o app, remove a policy e o grupo dedicado, a trust, o service user, o aplicativo OAuth e todas as variáveis/secrets registradas pelo lab. A associação ao grupo é removida junto com o grupo. Não exclui recursos preexistentes.

Se falhar, corrija a causa e repita `cleanup.sh apply`: os passos concluídos ficam no estado e não são repetidos. O campo `cleanup_complete` deve ser `true` ao concluir. Depois, `configure.sh apply` bloqueia reutilizar o estado; use uma cópia limpa para novo teste.

Confirme também o GitHub:

```bash
gh workflow list --repo "$GITHUB_REPOSITORY" --all
gh variable list --repo "$GITHUB_REPOSITORY"
gh secret list --repo "$GITHUB_REPOSITORY"
```

O workflow fica desabilitado e não devem restar nomes com prefixo `UPST_`. Os IDs excluídos continuam registrados para auditoria; não são credenciais. Tokens já emitidos expiram naturalmente; remover permissões é sujeito à propagação IAM. Não remova o Identity Domain para limpar somente esta integração.

### Excluir também o repositório de teste

Opcional, depois da limpeza. Isso exclui arquivos, histórico e execuções remotos. A cópia local permanece. Confira que a variável aponta para o repo de teste, não para o catálogo público:

```bash
printf 'Repositorio de TESTE que sera excluido: %s\n' "$GITHUB_REPOSITORY"
gh auth refresh --hostname github.com --scopes delete_repo
gh repo delete "$GITHUB_REPOSITORY"
```

O GitHub CLI pede confirmação. Em repositório compartilhado, remova apenas os arquivos do lab por commit/revisão e mantenha o repositório.

### Excluir bucket e compartment exclusivos do teste

O lab não cria esses recursos. Se foram criados separadamente só para o teste, confirme que não há objetos, versões retidas ou outros recursos antes de excluir:

```bash
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$OCI_REGION" \
  os object list --namespace-name "$OCI_NAMESPACE" --bucket-name "$OCI_BUCKET" --all
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$OCI_REGION" \
  os bucket delete --namespace-name "$OCI_NAMESPACE" --bucket-name "$OCI_BUCKET"
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$OCI_IAM_REGION" \
  iam compartment delete --compartment-id "$OCI_COMPARTMENT_OCID"
```

Não há `--empty`: bucket com conteúdo ou dependências não é esvaziado automaticamente. Exclua o compartment somente se for dedicado e não contiver outros recursos/subcompartments.

### Encerrar sessão e restaurar exemplos locais

Depois de todas as consultas e exclusões:

```bash
oci session terminate --profile "$OCI_ADMIN_PROFILE"
cp config/lab.env.example config/lab.env
```

Encerre somente o profile dedicado criado para o lab: o comando remove os arquivos dessa sessão. Os arquivos ignorados de estado permanecem como registro local. Para apagar também o estado/contexto, depois de conferir a limpeza e guardar o registro necessário:

```bash
# Execute somente na raiz da copia de teste e depois do cleanup concluido.
python3 -c 'import json,shutil; s=json.load(open(".state/resources.json")); assert s.get("cleanup_complete") is True; [shutil.rmtree(p) for p in (".state", ".generated")]'
```

## Diagnóstico

| Sintoma | Correção |
| --- | --- |
| Campo inválido/vazio | Edite o campo identificado em `config/lab.env` e repita `check` |
| Outra trust GitHub no domínio | Limpe a integração anterior ou use um domínio dedicado; não sobrescreva trust existente |
| Nome já existe | Use nomes exclusivos; não apague um recurso de outra integração |
| CLI falha na administração | Renove a sessão local e confira permissões no Identity Domain; para UPST confira também a home region e IAM |
| Troca 400/401/403 | Confira secret, app ativo, `oauthClients`, issuer, audience, sub, branch e workflow; preserve o estado |
| OAuth troca funciona mas Users retorna 403 | Confira o grant do service user, scope e propagação; role do app e role do usuário são coisas diferentes |
| UPST retorna principal diferente | Confira a regra de impersonação e o OCID do service user; o runner não aceita outro subject |
| UPST ListObjects retorna 403/404 | Confira grupo, policy, compartment, bucket e namespace; aguarde propagação IAM |
| Workflow não aparece | Publique `.github/workflows/` na raiz e na branch padrão do repo de teste |
| Exclusão falha por recurso removido manualmente | Reconcile o ID e o checkpoint no estado com a auditoria antes de retomar; o script não ignora erros remotos automaticamente |

Não publique `config/lab.env`, `.state`, `.generated`, chaves ou tokens. Para manter o lab reproduzível, preserve caminhos do workflow e do script; eles fazem parte da configuração de confiança.
