# Preparar um repositório GitHub para um laboratório

[Leia este arquivo em inglês](github-repository.en.md)

Este procedimento prepara um repositório de teste com os arquivos de um laboratório, o workflow na raiz correta e uma branch padrão publicada. Não configura nem cria recursos OCI.

Use Bash em Linux ou WSL com Git e GitHub CLI instalados. Configure nome e e-mail do Git para os commits. Use a pasta do lab já copiada ou escolha uma pasta de destino nova. Pare se algum comando falhar; os blocos de publicação interrompem a execução na primeira falha. O repositório público do catálogo é somente a origem dos exemplos; use um repositório de teste próprio como destino.

## 1. Autenticar o GitHub CLI

```bash
git --version
gh --version
git config user.name
git config user.email
gh auth login --hostname github.com --git-protocol https --web --scopes repo,workflow
gh auth setup-git --hostname github.com
gh auth status
```

Se os comandos de nome/e-mail não retornarem valores, configure-os antes de criar o commit. Se já estiver autenticado na conta correta e o acesso Git funcionar, não é necessário repetir o login.

## 2. Selecionar o laboratório e o destino

Se ainda não possui uma cópia do catálogo nem uma pasta do laboratório:

```bash
git clone https://github.com/wuilber002/oci-github-actions-oidc.git oci-oidc-catalog
cd oci-oidc-catalog
```

Se o catálogo já existe localmente, entre na raiz dele. Se já possui uma pasta copiada do lab, use essa pasta diretamente, sem clonar novamente. Defina os parâmetros abaixo na pasta escolhida:

```bash
LAB=oauth
GITHUB_REPOSITORY=seu-usuario/oci-oauth-lab
GITHUB_BRANCH=main
if [[ -f scripts/copy-to-repo.sh && -f config/app.json ]]; then
  LAB_SOURCE_DIR="$(pwd -P)"
  LAB_TARGET_DIR="$LAB_SOURCE_DIR"
else
  LAB_SOURCE_DIR="$PWD/labs/$LAB"
  LAB_TARGET_DIR="$(dirname "$PWD")/oci-${LAB}-test"
fi

case "$LAB" in
  oauth) WORKFLOW=oci-oauth-integration.yml ;;
  upst) WORKFLOW=oci-upst-integration.yml ;;
  rpst) WORKFLOW=oci-wif-integration.yml ;;
  *) echo 'LAB precisa ser oauth, upst ou rpst.' >&2; exit 1 ;;
esac
```

`GITHUB_REPOSITORY` deve conter somente `dono/repositorio`, sem URL nem `.git`. Para testar outro laboratório, altere `LAB`, o nome do repositório e o diretório de destino. Use um repositório dedicado para cada lab: os arquivos de implantação têm os mesmos caminhos e não devem ser sobrepostos.

Escolha **uma** das opções a seguir. Não execute as duas para o mesmo destino.

## 3A. Criar um repositório novo

Use um nome remoto ainda não existente. Se já está na pasta copiada do lab, a etapa usa essa própria pasta. Se está na raiz do catálogo, cria o destino separado e copia somente os arquivos necessários.

Execute o bloco completo. Os parênteses executam os comandos em um subshell; `set -e` impede continuar para commit/publicação se a preparação falhar:

```bash
(
  set -e
  for file in README.md README.en.md .gitignore .gitattributes \
      ".github/workflows/$WORKFLOW" config/app.json scripts/copy-to-repo.sh; do
    if [[ ! -f "$LAB_SOURCE_DIR/$file" ]]; then
      echo "Copia incompleta: falta $file. Copie incluindo arquivos ocultos; consulte a secao de recuperacao." >&2
      exit 1
    fi
  done

  if [[ "$LAB_SOURCE_DIR" != "$LAB_TARGET_DIR" ]]; then
    if [[ -e "$LAB_TARGET_DIR" ]]; then
      echo 'O destino ja existe. Escolha uma pasta nova ou use a propria pasta completa do lab.' >&2
      exit 1
    fi
    mkdir "$LAB_TARGET_DIR"
    git -C "$LAB_TARGET_DIR" init --initial-branch "$GITHUB_BRANCH"
    bash "$LAB_SOURCE_DIR/scripts/copy-to-repo.sh" "$LAB_TARGET_DIR"
    cd "$LAB_TARGET_DIR"
    mv OCI-WIF-LAB.md README.md
    mv OCI-WIF-LAB.en.md README.en.md
  else
    cd "$LAB_TARGET_DIR"
    GIT_ROOT=$(git rev-parse --show-toplevel 2>/dev/null || true)
    if [[ -n "$GIT_ROOT" && "$GIT_ROOT" != "$(pwd -P)" ]]; then
      echo 'A pasta esta dentro de outro repositorio. Comece pela raiz do catalogo ou copie o lab para fora dele.' >&2
      exit 1
    fi
    if [[ -z "$GIT_ROOT" ]]; then
      git init --initial-branch "$GITHUB_BRANCH"
    fi
    if ! git rev-parse --verify HEAD >/dev/null 2>&1; then
      git symbolic-ref HEAD "refs/heads/$GITHUB_BRANCH"
    fi
  fi

  if git remote get-url origin >/dev/null 2>&1; then
    echo 'origin ja esta configurado. Confira o remoto antes de criar outro repositorio.' >&2
    exit 1
  fi
  git check-ignore config/lab.env .generated/context.json .state/resources.json
  git add README.md README.en.md .gitignore .gitattributes .github config scripts requirements.txt
  git diff --cached --stat
  git commit -m "Add OCI OIDC laboratory"
  gh repo create "$GITHUB_REPOSITORY" --private --source=. --remote=origin --push
  gh repo edit "$GITHUB_REPOSITORY" --default-branch "$GITHUB_BRANCH"
)
```

O comando cria o repositório privado e publica o commit local. Para torná-lo público desde a criação, substitua `--private` por `--public`. O workflow é manual e não é disparado pelo push. Se o commit local foi criado mas a criação remota falhou, confira a causa e repita somente os comandos GitHub necessários, sem recriar a pasta ou o histórico.

## 3B. Usar um repositório já criado

Esta opção atende um remoto vazio ou com histórico. O clone deve ocupar uma pasta nova, diferente da origem. Quando a origem é uma cópia já preparada, o destino recebe o sufixo `-clone`:

```bash
if [[ "$LAB_SOURCE_DIR" == "$LAB_TARGET_DIR" ]]; then
  LAB_TARGET_DIR="${LAB_SOURCE_DIR}-clone"
fi
(
  set -e
  if [[ -e "$LAB_TARGET_DIR" ]]; then
    echo 'O destino do clone ja existe. Escolha uma pasta nova antes de continuar.' >&2
    exit 1
  fi
  gh repo clone "$GITHUB_REPOSITORY" "$LAB_TARGET_DIR"
  bash "$LAB_SOURCE_DIR/scripts/copy-to-repo.sh" "$LAB_TARGET_DIR"
  cd "$LAB_TARGET_DIR"
  if ! git rev-parse --verify HEAD >/dev/null 2>&1; then
    git symbolic-ref HEAD "refs/heads/$GITHUB_BRANCH"
  else
    GITHUB_BRANCH=$(git branch --show-current)
  fi
  git branch --show-current
  git check-ignore config/lab.env .generated/context.json .state/resources.json
  git status --short
  git add OCI-WIF-LAB.md OCI-WIF-LAB.en.md .gitignore .gitattributes .github config scripts requirements.txt
  git diff --cached --stat
  git commit -m "Add OCI OIDC laboratory"
  git push -u origin "$GITHUB_BRANCH"
)
```

Se houver histórico, o clone seleciona a branch padrão existente e ela é preservada. O helper mantém o README anterior e copia o guia do lab como `OCI-WIF-LAB.md`. Ele não copia `.git`, `.state` ou `.generated`, acrescenta as regras de exclusão e interrompe antes da cópia se algum arquivo do lab já existir. Não há push com `--force`.

Em caso de conflito de arquivos, use um repositório dedicado ou faça a integração manual após comparar os conteúdos. Se a branch exigir revisão, publique por pull request e conclua o merge antes das etapas OCI. Depois, atualize o clone e selecione a branch padrão localmente.

### Recuperar uma cópia sem arquivos ocultos

Uma cópia feita com `origem/*` normalmente deixa de fora `.github`, `.gitignore` e `.gitattributes`. Isso impede publicar o workflow e proteger os arquivos locais de configuração.

Para copiar um lab completo para uma pasta nova, use `cp -a origem/. destino/`. Se já possui a pasta e quer recuperar somente os três itens ocultos, indique a raiz do catálogo em `CATALOG_DIR` e execute na pasta incompleta:

```bash
CATALOG_DIR=/caminho/do/catalogo
cp -a "$CATALOG_DIR/labs/$LAB/.github" .
cp -a "$CATALOG_DIR/labs/$LAB/.gitignore" .
cp -a "$CATALOG_DIR/labs/$LAB/.gitattributes" .
ls -la
```

Esse bloco de recuperação é destinado a uma cópia que ainda não possui esses itens. Se já existem arquivos locais com esses nomes, compare os conteúdos antes de substituí-los. Não é necessário executar `copy-to-repo.sh` com origem e destino iguais nem renomear `OCI-WIF-LAB.md` quando o README já está na própria pasta.

## 4. Conferir o repositório preparado

Depois de concluir sem erros uma das opções acima, entre na raiz do repositório de teste e confira a branch realmente publicada:

```bash
cd "$LAB_TARGET_DIR"
GITHUB_BRANCH=$(git branch --show-current)
git status --short
git remote -v
gh repo view "$GITHUB_REPOSITORY" --json nameWithOwner,visibility,defaultBranchRef
gh api --method GET "repos/$GITHUB_REPOSITORY/contents/.github/workflows/$WORKFLOW" \
  -f ref="$GITHUB_BRANCH" --jq .path
gh workflow list --repo "$GITHUB_REPOSITORY" --all --json name,path,state
gh api "repos/$GITHUB_REPOSITORY/actions/permissions" --jq '{enabled,allowed_actions}'
```

Resultado esperado:

- O remoto `origin` corresponde ao repositório de teste.
- A branch padrão coincide com a branch usada na publicação.
- A consulta retorna `.github/workflows/` seguido do nome do workflow selecionado.
- O workflow aparece como `active` e o acesso a GitHub Actions está habilitado (`enabled: true`).
- `git status --short` não mostra alterações pendentes.

Se o workflow não aparecer imediatamente, aguarde o registro pelo GitHub e repita a consulta. Se Actions estiver desabilitado e a política da organização permitir a alteração:

```bash
gh api --method PUT "repos/$GITHUB_REPOSITORY/actions/permissions" -F enabled=true
```

Políticas da organização podem restringir ações e impedir essa alteração; nesse caso, solicite a habilitação ao administrador. O arquivo de workflow já contém `id-token: write`. Nenhuma credencial OCI precisa ser cadastrada nesta etapa.

## 5. Continuar a configuração do laboratório

Abra `README.md` no repositório novo ou `OCI-WIF-LAB.md` no repositório existente e continue pelas etapas OCI, na mesma pasta. No lab OAuth, `scripts/prepare-env.sh` consulta os dados do repositório e do OCI para gerar `config/lab.env`; não é necessário copiar ou preencher manualmente um arquivo de exemplo.

O repositório estar preparado não significa que a integração OCI esteja pronta. O sucesso da autenticação é verificado depois da implantação, pelo teste descrito no guia do lab.

## Remover o repositório de teste

Primeiro conclua a limpeza OCI e GitHub descrita no laboratório. Depois, se o repositório foi dedicado ao teste e não precisa ser mantido:

```bash
printf 'Repositorio de TESTE que sera excluido: %s\n' "$GITHUB_REPOSITORY"
gh auth refresh --hostname github.com --scopes delete_repo
gh repo delete "$GITHUB_REPOSITORY"
```

O CLI pede confirmação. A exclusão remove arquivos, histórico e execuções remotos; a pasta local permanece. Não exclua o catálogo público nem um repositório compartilhado.

## Referências

- [Criar repositório com GitHub CLI](https://cli.github.com/manual/gh_repo_create)
- [Clonar repositório com GitHub CLI](https://cli.github.com/manual/gh_repo_clone)
- [Executar workflows manualmente](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)
