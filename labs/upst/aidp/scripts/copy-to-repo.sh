#!/usr/bin/env bash
# Copiar somente o lab para a raiz de um clone existente, sem alterar o historico.
set -euo pipefail
SOURCE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
[[ $# == 1 && -d "$1" ]] || { echo 'Uso: bash scripts/copy-to-repo.sh /caminho/do/clone-existente' >&2; exit 1; }
TARGET=$(cd -- "$1" && pwd -P)
[[ "$SOURCE" != "$TARGET" ]] || { echo 'A origem e o destino devem ser pastas diferentes.' >&2; exit 1; }
GIT_ROOT=$(git -C "$TARGET" rev-parse --show-toplevel)
[[ "$(cd -- "$GIT_ROOT" && pwd -P)" == "$TARGET" ]] || { echo 'O destino deve ser a raiz do repositorio Git.' >&2; exit 1; }
[[ -z "$(git -C "$TARGET" status --porcelain)" ]] || { echo 'O clone de destino tem alteracoes locais. Revise-as antes de copiar o lab.' >&2; exit 1; }
FILES=(
  .github/workflows/oci-aidp-upst.yml
  config/app.json config/trust.json config/lab.env.example config/lab.json
  scripts/configure.sh scripts/cleanup.sh scripts/copy-to-repo.sh
  scripts/manage.py scripts/validate.py scripts/delete-notebook.sh
  requirements.txt notebooks/hello.ipynb
)
DESTINATIONS=("${FILES[@]}" OCI-AIDP-UPST-LAB.md OCI-AIDP-UPST-LAB.en.md)
for parent in .github .github/workflows config scripts notebooks; do
  [[ ! -L "$TARGET/$parent" ]] || { echo "Destino com link simbolico: $parent. Revise manualmente." >&2; exit 1; }
  [[ ! -e "$TARGET/$parent" || -d "$TARGET/$parent" ]] || { echo "Destino nao e um diretorio: $parent" >&2; exit 1; }
done
for name in "${DESTINATIONS[@]}"; do
  [[ ! -e "$TARGET/$name" && ! -L "$TARGET/$name" ]] || { echo "Arquivo ja existe: $name. Nenhum arquivo foi copiado; use um repo dedicado ou compare e integre manualmente." >&2; exit 1; }
done
for name in .gitignore .gitattributes; do
  [[ ! -L "$TARGET/$name" && ( ! -e "$TARGET/$name" || -f "$TARGET/$name" ) ]] || { echo "Revise $name no destino." >&2; exit 1; }
done
mkdir -p "$TARGET/.github/workflows" "$TARGET/config" "$TARGET/scripts" "$TARGET/notebooks"
for name in "${FILES[@]}"; do
  cp -- "$SOURCE/$name" "$TARGET/$name"
done
sed 's#](README.en.md)#](OCI-AIDP-UPST-LAB.en.md)#g' "$SOURCE/README.md" > "$TARGET/OCI-AIDP-UPST-LAB.md"
sed 's#](README.md)#](OCI-AIDP-UPST-LAB.md)#g' "$SOURCE/README.en.md" > "$TARGET/OCI-AIDP-UPST-LAB.en.md"
printf '\n# OCI WIF laboratory\n' >> "$TARGET/.gitignore"
cat -- "$SOURCE/.gitignore" >> "$TARGET/.gitignore"
printf '\n# OCI WIF laboratory\n' >> "$TARGET/.gitattributes"
for name in "${DESTINATIONS[@]}"; do
  printf '%s text eol=lf\n' "$name" >> "$TARGET/.gitattributes"
done
echo 'Lab copiado. README, historico e arquivos anteriores preservados.'
echo 'Revise o diff, confira GITHUB_BRANCH em config/lab.env e continue na pasta de destino.'
