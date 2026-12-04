# Prepare a GitHub repository for a lab

[Read this file in Portuguese](github-repository.md)

This procedure prepares a test repository with a lab's files, the workflow in the correct root, and a published default branch. Does not configure or create OCI resources.

Use Bash on Linux or WSL with Git and GitHub CLI installed. Configure Git name and email for commits. Use the already copied lab folder or choose a new destination folder. Stop if any command fails; publish blocks stop execution on the first failure. The public catalog repository is only the source of the examples; use your own test repository as a target.

## 1. Authenticate GitHub CLI

```bash
git --version
gh --version
git config user.name
git config user.email
gh auth login --hostname github.com --git-protocol https --web --scopes repo,workflow
gh auth setup-git --hostname github.com
gh auth status
```

If the name/email commands do not return values, configure them before creating the commit. If you are already logged in to the correct account and Git access works, you do not need to log in again.

## 2. Select the laboratory and destination

If you do not yet have a copy of the catalog or a lab folder:

```bash
git clone https://github.com/wuilber002/oci-github-actions-oidc.git oci-oidc-catalog
cd oci-oidc-catalog
```

If the catalog already exists locally, go to its root. If you already have a folder copied from the lab, use that folder directly, without cloning it again. Set the parameters below in the chosen folder:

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

`GITHUB_REPOSITORY` must contain only `dono/repositorio`, without URL or `.git`. To test another lab, change `LAB`, the repository name, and the target directory. Use a dedicated repository for each lab: deployment files have the same paths and should not overlap.

Choose **one** of the options below. Don't run both to the same destination.

## 3A. Create a new repository

Use a remote name that does not yet exist. If it is already in the folder copied from the lab, the step uses that folder itself. If it is at the root of the catalog, it creates the separate destination and copies only the necessary files.

Execute the complete block. Parentheses execute commands in a subshell; `set -e` prevents proceeding to commit/publish if staging fails:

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

The command creates the private repository and publishes the local commit. To make it public from creation, replace `--private` with `--public`. The workflow is manual and is not triggered by push. If the local commit was created but remote creation failed, check the cause and repeat only the necessary GitHub commands, without recreating the folder or history.

##3B. Use an already created repository

This option serves an empty remote or one with history. The clone must occupy a new folder, different from the origin. When the source is a ready-made copy, the destination is suffixed with `-clone`:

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

If there is history, the clone selects the existing default branch and it is preserved. The helper keeps the previous README and copies the lab guide as `OCI-WIF-LAB.md`. It does not copy `.git`, `.state` or `.generated`, it adds exclusion rules and stops before copying if any lab files already exist. There is no push with `--force`.

In case of file conflict, use a dedicated repository or perform manual integration after comparing the contents. If the branch requires review, publish via pull request and complete the merge before the OCI steps. Then update the clone and select the default branch locally.

### Recover a copy without hidden files

A copy made with `origem/*` typically leaves out `.github`, `.gitignore`, and `.gitattributes`. This prevents publishing the workflow and protecting local configuration files.

To copy a complete lab to a new folder, use `cp -a origem/. destino/`. If you already have the folder and want to recover only the three hidden items, indicate the catalog root in `CATALOG_DIR` and run in the incomplete folder:

```bash
CATALOG_DIR=/caminho/do/catalogo
cp -a "$CATALOG_DIR/labs/$LAB/.github" .
cp -a "$CATALOG_DIR/labs/$LAB/.gitignore" .
cp -a "$CATALOG_DIR/labs/$LAB/.gitattributes" .
ls -la
```

This recovery block is intended for a copy that does not already have these items. If local files with these names already exist, compare the contents before replacing them. It is not necessary to run `copy-to-repo.sh` with the same source and destination or rename `OCI-WIF-LAB.md` when the README is already in the folder itself.

## 4. Check the prepared repository

After completing one of the options above without errors, go to the root of the test repository and check the actually published branch:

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

Expected result:

- Remote `origin` corresponds to the test repository.
- The default branch matches the branch used in the publication.
- The query returns `.github/workflows/` followed by the name of the selected workflow.
- The workflow appears as `active` and access to GitHub Actions is enabled (`enabled: true`).
- `git status --short` does not show pending changes.

If the workflow doesn't appear immediately, wait for GitHub to register it and repeat the query. If Actions is disabled and your organization's policy allows the change:

```bash
gh api --method PUT "repos/$GITHUB_REPOSITORY/actions/permissions" -F enabled=true
```

Organization policies can restrict actions and prevent this change; In this case, ask the administrator for authorization. The workflow file already contains `id-token: write`. No OCI credentials need to be registered at this stage.

## 5. Continue lab setup

Open `README.md` in the new repository or `OCI-WIF-LAB.md` in the existing repository and continue through the OCI steps, in the same folder. In the OAuth lab, `scripts/prepare-env.sh` queries the repository and OCI data to generate `config/lab.env`; There is no need to manually copy or fill in an example file.

The repository being ready does not mean that the OCI integration is ready. Authentication success is verified after deployment, using the test described in the lab guide.

## Remove the test repository

First complete the OCI and GitHub cleanup described in the lab. Then, if the repository was dedicated to testing and does not need to be maintained:

```bash
printf 'Repositorio de TESTE que sera excluido: %s\n' "$GITHUB_REPOSITORY"
gh auth refresh --hostname github.com --scopes delete_repo
gh repo delete "$GITHUB_REPOSITORY"
```

The CLI asks for confirmation. Deleting removes remote files, history, and runs; the local folder remains. Do not delete the public catalog or a shared repository.

## References

- [Create repository with GitHub CLI](https://cli.github.com/manual/gh_repo_create)
- [Clone repository with GitHub CLI](https://cli.github.com/manual/gh_repo_clone)
- [Run workflows manually](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)
