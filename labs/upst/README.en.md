# Lab UPST: UPST and impersonation for Object Storage

[Read this file in Portuguese](README.md)

This lab uses GitHub's OIDC to take a UPST and list up to 10 objects from a private bucket with the service user identity. The workflow runs in a runner hosted on GitHub.

**The application's Client Secret is a persistent credential.** It is located in Actions Secrets; the received token is temporary. The temporary RSA key is generated in memory; the public key accompanies the exchange and the private key signs the OCI calls.

The flow uses impersonation of a service user according to [official Oracle documentation](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/json_web_token_exchange.htm). Deployment and cleanup are handled by a local OCI CLI session. The enforcement application is not assigned administrative role.

Confirm integration by running the positive test and rejection tests described in this guide. Completion requires verifying the token exchange and API call on the target domain. Mock tests from the repository are a supplementary check.

## Prerequisites

- Linux or WSL with Bash, Git, Python 3.10+, OCI CLI, GitHub CLI, `jq` and `sed`.
- Git with name/email configured and GitHub with permission to manage the test repository.
- Identity Domain administration to create application, service user, trust and group; permission to create policy in the bucket compartment.
- Identity Domain without another trust for the GitHub issuer. Run the labs sequentially with cleanup between them, or use different domains.
- Existing private compartment and bucket; known namespace, bucket region, and tenancy home region. No objects are created or changed in the bucket.

```bash
git --version
python3 --version
oci --version
gh --version
jq --version
oci identity-domains identity-propagation-trust create --help
```

The last command needs to offer `--impersonation-service-users` and `--claim-validations`. If they are missing, update the OCI CLI before continuing.

## 1. Copy the laboratory and fill in the parameters

If you started with the main README, it is already in the copied folder; do not repeat the copy. Otherwise, in the catalog root:

```bash
mkdir ../oci-upst-lab
cp -a labs/upst/. ../oci-upst-lab/
cd ../oci-upst-lab
```

In the root of the test copy, create the local file and fill in the parameters:

```bash
cp config/lab.env.example config/lab.env
nano config/lab.env
bash scripts/configure.sh check
```

Only fill in `config/lab.env`, which is ignored by Git. Do not insert secrets into this file or change the public example.

| Field | Value |
| --- | --- |
| `GITHUB_REPOSITORY` | Test `dono/repositorio`, no URL or `.git` |
| `GITHUB_BRANCH` | Default branch, for example `main` |
| `OCI_DOMAIN_URL` | Identity Domain HTTPS URL, no API paths |
| `OCI_ADMIN_PROFILE` | Profile OCI CLI dedicated to the laboratory |
| `OCI_ADMIN_AUTH` | `security_token` for local interactive session |
| `OCI_REGION` | Region for local and bucket login |
| `OCI_APP_NAME`, `OCI_TRUST_NAME` | Unique names; standards can be maintained |
| `OCI_SERVICE_USER` | Unique name for the lab service user |
| `OIDC_AUDIENCE` | Audience requested from GitHub and validated by trust |
| `OCI_IAM_REGION` | Home region of the tenancy, even if the bucket is in another region |
| `OCI_COMPARTMENT_OCID` | Compartment containing the bucket |
| `OCI_NAMESPACE`, `OCI_BUCKET` | Namespace and name of existing bucket |
| `OCI_GROUP_NAME`, `OCI_POLICY_NAME` | Unique names for resources created by the lab |

`check` only validates installed commands and local formats; does not access services or confirm permissions.

## 2. Authenticate CLIs

```bash
source <(sed 's/\r$//' config/lab.env)
gh auth login --hostname github.com --git-protocol https --web --scopes repo,workflow
gh auth setup-git --hostname github.com
gh auth status
oci session authenticate --region "$OCI_REGION" --profile-name "$OCI_ADMIN_PROFILE"
oci session validate --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH"
```

If you are already authenticated to the correct accounts, reuse the sessions. The OCI administrative session does not go to GitHub. Do not run the scripts with `bash -x`, `oci --debug`, or recording the full application API responses.

## 3. Prepare the test repository

Choose **one** option. Publish the files to the default branch; This allows you to trigger the workflow manually.

### Create a new repository

In the copied folder, after filling the local file:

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

The `dono/repositorio` format is supported by GitHub CLI. Creation uses HTTPS or SSH as per `gh` configuration.

### Use an already created repository

This option serves an empty remote or one with history. Use a new destination folder:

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

If there is history, set `GITHUB_BRANCH` to the default branch selected by the clone. The helper preserves the existing README and creates `OCI-WIF-LAB.md`; does not copy `.git`, `.state` or `.generated`. Stops before copying if any lab file already exists. In this case, use a dedicated repository or integrate manually. Review all staged files before committing; branch policies may require pull requests.

Continue **to the root of the test repository**, where the scripts and `config/lab.env` are.

## 4. Review the plan and implement

```bash
bash scripts/configure.sh plan
cat .generated/app.json
cat .generated/user.json
cat .generated/trust.json
cat .generated/group.json
cat .generated/policy.json
```

The plan queries permissions and resources and writes only local files. IDs marked in models are replaced during `apply`. It does not reuse the names of other people's resources or alter existing trusts.

```bash
bash scripts/configure.sh apply
cat .state/resources.json
```

The `apply` creates and records, in order:

1. Confidential OAuth App without Administrative App Roles; activates the application.
2. Dedicated user with `serviceUser=true`, without password or API key.
3. Dedicated group containing that user; policy `inspect objects` restricted to the bucket.
4. Trust that authorizes the Client ID and maps the exact `sub` from GitHub to this service user.
5. Variables with prefix `UPST_` and secret `UPST_CLIENT_SECRET` in the test repository.

The trust validates audience, repository name and ID, branch and exact workflow path. The impersonation condition also requires the `sub` of the branch, without a wildcard. Do not configure a GitHub Environment without adapting the trust: it changes the format of `sub`.

The Client Secret passes from the OCI response, in memory, to the stdin of `gh secret set`. It is not written to `.generated`, `.state`, command arguments, or logs. The remaining parameters are Actions Variables. `UPST_` names already existing on GitHub cause the first registration to stop, so as not to overwrite a previous configuration.

If a step fails, correct the cause and retry `apply`. The state avoids recreating already registered resources. Do not delete `.state` to try again. There is a window between remote creation and local recording of the ID; If the process dies exactly there, search for the resource by name and manually reconcile before continuing. There is no automatic rollback.

All deployment steps use `oci` and `gh`. The JSONs in `.generated/` allow you to review submitted content. The commands corresponding to each resource are in `scripts/manage.py`; the `domain()` and `oci()` functions add endpoint, profile and local authentication. To reproduce an isolated operation, query your `--help` and use the JSON generated with `--from-json file://...`; do not repeat creations outside of state control.

## 5. Validate positive execution

```bash
source <(sed 's/\r$//' config/lab.env)
gh variable list --repo "$GITHUB_REPOSITORY"
gh secret list --repo "$GITHUB_REPOSITORY"
gh workflow run oci-upst-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=positive
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-upst-integration.yml --limit 5
```

Copy the ID of the desired execution; wait for it to complete and just see the result:

```bash
RUN_ID=SUBSTITUA_PELO_ID_DA_EXECUCAO
gh run watch "$RUN_ID" --repo "$GITHUB_REPOSITORY" --exit-status
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log |
  sed -nE 's/^.*(OIDC do GitHub obtido\.|Troca JWT por .* concluida\.|Identity Domain validado: .*|Usuario de servico .*|Acesso OCI validado: .*|Objetos nesta pagina: [0-9]+)$/\1/p'
```

Expected result:

```text
OIDC do GitHub obtido.
Troca JWT por UPST concluida.
Usuario de servico representado: OCID corresponde ao lab.
Acesso OCI validado: ListObjects retornou HTTP 200
Objetos nesta pagina: 0
```

Success requires the workflow to end with code zero **and** the API message to return HTTP 200. An empty filtered output is not success. In UPST, zero objects is also success; the number depends on the bucket. The runner does not print object names, user data, keys, or tokens outside of GitHub masking commands.

In case of failure:

```bash
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log-failed
```

## 6. Test rejections

Run only **after successful positive testing**, to avoid confusing a configuration failure with correct application of restrictions.

```bash
gh workflow run oci-upst-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=wrong-audience
gh workflow run oci-upst-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=bad-secret
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-upst-integration.yml --limit 5
```

For each run, use the corresponding ID in `gh run watch --exit-status` and see the result:

```bash
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log |
  sed -nE 's/^.*(Teste negativo aprovado: .*)$/\1/p'
```

Each test must end green with `Teste negativo aprovado: Troca de token rejeitado com HTTP ...`. The runner only considers 400, 401 or 403 rejections of the exchange approved; network failures/5xx fail the job. If the improper exchange is accepted, the job fails. These tests do not change the stored secret or trust; the audience or secret are only replaced in memory on this run.

Branch/repository locking in Python protects normal execution, but is not a substitute for testing the rules on the server. The conditions of the trust are effective OCI control. To prove rejection from another source, it is necessary to execute a workflow from that source with a true JWT, without disabling the conditions in the trust.

## 7. Remove all integration created by the lab

In the same deployment folder, with `config/lab.env`, `.generated/` and `.state/` preserved:

```bash
bash scripts/cleanup.sh plan
bash scripts/cleanup.sh apply
cat .state/resources.json
```

Cleaning checks context, registered names and IDs. Disables the workflow, deactivates the app, removes the policy and dedicated group, the trust, the service user, the OAuth application and all variables/secrets registered by the lab. Group membership is removed along with the group. Does not delete pre-existing resources.

If it fails, correct the cause and repeat `cleanup.sh apply`: completed steps remain in status and are not repeated. The `cleanup_complete` field should be `true` when complete. Afterwards, `configure.sh apply` blocks reuse state; use a clean copy for retesting.

Also confirm GitHub:

```bash
gh workflow list --repo "$GITHUB_REPOSITORY" --all
gh variable list --repo "$GITHUB_REPOSITORY"
gh secret list --repo "$GITHUB_REPOSITORY"
```

The workflow is disabled and there should be no names with the prefix `UPST_` left. Deleted IDs remain logged for auditing; they are not credentials. Tokens already issued expire naturally; removing permissions is subject to IAM propagation. Do not remove the Identity Domain to clean up this integration only.

### Also delete the test repository

Optional, after cleaning. This deletes remote files, history, and runs. The local copy remains. Check that the variable points to the test repo, not the public catalog:

```bash
printf 'Repositorio de TESTE que sera excluido: %s\n' "$GITHUB_REPOSITORY"
gh auth refresh --hostname github.com --scopes delete_repo
gh repo delete "$GITHUB_REPOSITORY"
```

The GitHub CLI asks for confirmation. In shared repository, only remove lab files per commit/revision and keep the repository.

### Exclude exclusive bucket and compartment from test

The lab does not create these resources. If they were created separately just for testing, confirm that there are no objects, retained versions, or other resources before deleting:

```bash
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$OCI_REGION" \
  os object list --namespace-name "$OCI_NAMESPACE" --bucket-name "$OCI_BUCKET" --all
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$OCI_REGION" \
  os bucket delete --namespace-name "$OCI_NAMESPACE" --bucket-name "$OCI_BUCKET"
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$OCI_IAM_REGION" \
  iam compartment delete --compartment-id "$OCI_COMPARTMENT_OCID"
```

No `--empty`: Bucket with content or dependencies is not automatically emptied. Delete the compartment only if it is dedicated and does not contain other resources/subcompartments.

### Log out and restore local samples

After all queries and deletions:

```bash
oci session terminate --profile "$OCI_ADMIN_PROFILE"
cp config/lab.env.example config/lab.env
```

Close only the dedicated profile created for the lab: the command removes the files from that session. State ignored files remain as local record. To also delete the state/context, after checking the cleaning and saving the necessary record:

```bash
# Run only at the root of the test copy and after the cleanup is complete.
python3 -c 'import json,shutil; s=json.load(open(".state/resources.json")); assert s.get("cleanup_complete") is True; [shutil.rmtree(p) for p in (".state", ".generated")]'
```

## Diagnosis

| Symptom | Correction |
| --- | --- |
| Invalid/empty field | Edit the field identified in `config/lab.env` and repeat `check` |
| Another GitHub trust on the domain | Clean up previous integration or use a dedicated domain; do not overwrite existing trust |
| Name already exists | Use unique names; don't delete a resource from another integration |
| CLI administration fails | Renew the local session and check permissions on the Identity Domain; for UPST also check the home region and IAM |
| Exchange 400/401/403 | Check secret, active app, `oauthClients`, issuer, audience, sub, branch and workflow; preserve the state |
| OAuth exchange works but Users returns 403 | Check the service user grant, scope and propagation; app role and user role are different things |
| UPST returns different main | Check the impersonation rule and the service user's OCID; the runner does not accept another subject |
| UPST ListObjects returns 403/404 | Check group, policy, compartment, bucket and namespace; wait for IAM propagation |
| Workflow does not appear | Publish `.github/workflows/` to the root and default branch of the test repo |
| Deletion failed due to manually removed resource | Reconcile the ID and checkpoint in state with the audit before resuming; script does not automatically ignore remote errors |

Do not publish `config/lab.env`, `.state`, `.generated`, keys or tokens. To keep the lab reproducible, preserve workflow and script paths; they are part of the trust configuration.
