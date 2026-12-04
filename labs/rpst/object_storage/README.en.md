# Configure GitHub Actions lab with OCI

[Read this file in Portuguese](README.md)

This script configures your own repository to access OCI Object Storage via GitHub Actions. The workflow exchanges GitHub's OIDC token for a 20-minute RPST and lists up to 10 objects from a private bucket.

The flow uses `client_id` and `client_secret` from an OAuth application. The secret is in GitHub Actions Secrets. A temporary RSA key is generated in memory per run, and the workflow application is not assigned an administrative role. [Flow documented by Oracle](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/token_exchange_grant_type_workload_id-federation.htm)

Start **in the copied lab folder**. In the prepare the repository step, choose between creating a new one or using an existing one. From there, run the commands in the root of the target repository. The `.github/workflows/` folder needs to be in this root for GitHub to recognize the workflow.

See the [authentication flows in the main README](../../../README.en.md#authentication-flows).

## Prerequisites

- Bash on Linux or WSL; Git, OCI CLI (`oci`), GitHub CLI (`gh`), `jq`, `sed`, and `sha256sum` installed.
- Git configured with name and email to create commits.
- GitHub account with permission to create and manage a repository.
- OCI account with administrative permission in the Identity Domain and to create policies in the chosen compartment.
- A compartment and a private bucket existing in the chosen region.

```bash
git --version
oci --version
gh --version
jq --version
```

The OCI CLI needs to offer the `--claim-validations` and `--claim-propagations` options in the command below:

```bash
oci identity-domains identity-propagation-trust create --help
```

## Fill in local configuration

```bash
cp config/lab.env.example config/lab.env
nano config/lab.env
```

Replace the examples in these fields:

| Field | What to report |
| --- | --- |
| `GITHUB_REPOSITORY` | Your user or organization and the target repository, new or existing, such as `seu-usuario/oci-wif-lab`; no URL. |
| `GITHUB_BRANCH` | Default branch of the target repository; normally `main`. |
| `OCI_REGION` | Region where the bucket is. |
| `OCI_COMPARTMENT_OCID` | OCID of the compartment containing the bucket. |
| `OCI_DOMAIN_URL` | Identity Domain HTTPS URL, such as `https://idcs-example.identity.oraclecloud.com`. |
| `OCI_NAMESPACE` | Tenancy Object Storage namespace. |
| `OCI_BUCKET` | Name of the existing private bucket. |

The app, trust and policy names can be maintained. The script discovers the tenancy, IAM home region, domain OCID, repository ID, and GitHub immutable OIDC subject prefix. The trust uses the exact `sub` with owner and repository IDs. Repositories with classic or custom subject are stopped before creating resources. If the domain is in another compartment, enter `OCI_DOMAIN_COMPARTMENT_OCID`; it is also possible to enter `OCI_DOMAIN_OCID` directly.

Keep actual data only in `config/lab.env`. Do not populate or publish `lab.env.example` with environment data. The script accepts files with Linux or Windows line breaks and blocks dummy values.

## Configure immutable OIDC subject

This lab requires GitHub's standard OIDC subject with immutable IDs. It does not accept the classic name-only format nor a custom subject. Run once on the target repository:

``{{T}bash
gh api --method PUT "repos/$GITHUB_REPOSITORY/actions/oidc/customization/sub" \
--input - <<< '{"use_default":true,"use_immutable_subject":true}'
``{{T}

Confirm before continuing:

``{{T}bash
gh api "repos/$GITHUB_REPOSITORY/actions/oidc/customization/sub"
``{{T}

The result should contain `"use_default": true`, `"use_immutable_subject": true` and a `sub_claim_prefix` similar to `repo:owner@123/repository@456`. This configuration is available on GitHub.com; GitHub Enterprise Server does not offer immutable subjects.

Validate formats before authenticating or creating resources:

```bash
bash scripts/configure.sh check
```

`check` checks installed commands and local fields without accessing OCI or GitHub. It does not confirm the existence of resources or permissions; these checks are done by `plan`, after the repository exists.

## Authenticate CLIs

```bash
source <(sed 's/\r$//' config/lab.env)

# HTTPS allows you to use gh login for git push as well.
gh auth login --hostname github.com --git-protocol https --web --scopes repo,workflow
gh auth setup-git --hostname github.com
gh auth status

oci session authenticate --region "$OCI_REGION" --profile-name "$OCI_ADMIN_PROFILE"
oci session validate --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH"
```

Complete the requested logins. The OCI administrative session is local and is not pushed to GitHub. If the CLIs are already authenticated to the correct accounts, there is no need to redo logins. [OCI CLI Sessions](https://docs.oracle.com/en-us/iaas/tools/oci-cli/latest/oci_cli_docs/cmdref/session/authenticate.html)

To query OCI data, use your tenancy OCID, available in the `tenancy` field of the profile created in `~/.oci/config`:

```bash
OCI_TENANCY_OCID=SUBSTITUA_PELO_OCID_DA_TENANCY
IAM_REGION=$(oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" \
  --region "$OCI_REGION" iam region-subscription list \
  --query 'data[?"is-home-region" == `true`]."region-name" | [0]' --raw-output)
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$IAM_REGION" \
  iam domain list --compartment-id "$OCI_TENANCY_OCID" --all \
  --query 'data[].{name:"display-name",ocid:id,url:url}'
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$OCI_REGION" \
  os ns get --query data --raw-output
```

## Prepare the lab repository

Choose **just one** of the options below. The repository entered in `GITHUB_REPOSITORY` will be the destination for the lab's variables, secret and workflow.

### Create a new repository

Use a name that does not already exist in `GITHUB_REPOSITORY`. In the copied lab folder:

```bash
bash scripts/configure.sh check
source <(sed 's/\r$//' config/lab.env)
git init --initial-branch "$GITHUB_BRANCH"
git check-ignore config/lab.env
git add README.md README.en.md .gitignore .gitattributes .github config scripts requirements.txt
git diff --cached --stat
git commit -m "Add OCI WIF laboratory"
gh repo create "$GITHUB_REPOSITORY" --private --source=. --remote=origin --push
```

The lab repository is created as private; change `--private` to `--public` if you want to publish it. The copy contains only the files necessary for the lab. The workflow is manual and is not executed by push. [Create repositories with gh](https://cli.github.com/manual/gh_repo_create)

Use `GITHUB_REPOSITORY=seu-usuario/oci-wif-lab`, without `https://` and without `.git`. This format is supported by `gh repo create`, `gh repo clone`, and the `--repo` options of the other commands in this guide. The transport protocol is defined separately by `gh` login/configuration.

### Use an already created repository

This option is for an empty remote repository or one with commits. Instead of creating another history and trying to join it to the remote one, clone the target and copy the lab files to that clone:

```bash
# Run it in the copied lab folder, with lab.env filled in.
bash scripts/configure.sh check
source <(sed 's/\r$//' config/lab.env)
LAB_SOURCE_DIR="$PWD"
LAB_TARGET_DIR="$(dirname "$LAB_SOURCE_DIR")/oci-wif-existing"

gh repo clone "$GITHUB_REPOSITORY" "$LAB_TARGET_DIR"
bash "$LAB_SOURCE_DIR/scripts/copy-to-repo.sh" "$LAB_TARGET_DIR"
cd "$LAB_TARGET_DIR"

# If the remote is empty, set the name of the first branch.
if ! git rev-parse --verify HEAD >/dev/null 2>&1; then
  git symbolic-ref HEAD "refs/heads/$GITHUB_BRANCH"
fi
git branch --show-current
nano config/lab.env
source <(sed 's/\r$//' config/lab.env)
```

Use a new destination directory for the clone. If the repository already contains commits, the clone selects its default branch; set `GITHUB_BRANCH` in the local file to the name shown by `git branch --show-current`. Keep the workflow in the default branch to allow manual execution.

The script preserves the existing README and copies the guide as `OCI-WIF-LAB.md`. It adds the lab rules to `.gitignore` and specific LF rules to the files copied into `.gitattributes`. Does not copy `.git`, `.state`, or `.generated`. If a lab file already exists on the destination, such as `requirements.txt`, the script stops before copying; compare and integrate manually or use a dedicated lab repository.

After checking the copy and branch:

```bash
git check-ignore config/lab.env
git status --short
git add OCI-WIF-LAB.md OCI-WIF-LAB.en.md .gitignore .gitattributes \
  .github/workflows/oci-wif-integration.yml \
  config/app.json config/trust.json config/lab.env.example \
  scripts/configure.sh scripts/cleanup.sh scripts/copy-to-repo.sh \
  scripts/render.jq scripts/validate_oci.py requirements.txt
git diff --cached --stat
git commit -m "Add OCI WIF laboratory"
git push -u origin "$GITHUB_BRANCH"
```

It is not necessary to run `gh repo create` for this option. Remote history is preserved and push does not use `--force`. If the branch requires pull request review, follow that flow and complete adding the workflow to the standard branch before testing. [Clone with gh](https://cli.github.com/manual/gh_repo_clone), [manual workflow execution](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)

Continue the next steps **in the destination folder**, where `lab.env` and the files you just published are located.

## Review and configure integration

```bash
bash scripts/configure.sh plan
cat .generated/app.json
cat .generated/trust.json
cat .generated/policy.txt
```

`plan` queries OCI and GitHub and generates local files. Does not create resources or configure secrets. The marker in `oauthClients` will be replaced by the Client ID in `apply`.

The trust requires exact audience, exact immutable `sub`, repository, repository ID, and exact workflow path. `sub` includes the branch and immutable owner and repository IDs. The policy only allows listing objects from the informed bucket, conditioned on the domain and propagated claims. The policy is created in the IAM home region, which may differ from the bucket region.

After reviewing:

```bash
bash scripts/configure.sh apply
```

`apply` repeats the checks and uses the current `lab.env`. He:

1. Create and activate an OAuth application with grant `client_credentials`, without App Roles.
2. Create the Identity Propagation Trust for GitHub.
3. Create the policy restricted to the bucket.
4. Register the parameters as variables and `OCI_CLIENT_SECRET` as secret in the destination repository.

Variables and secrets with the same names are updated. The script does not create a VM, does not change objects in the bucket and does not start the workflow. The secret is returned from the API to a private temporary file and is removed when finished; do not run with `bash -x` or `oci --debug`. [Create application via CLI](https://docs.oracle.com/en-us/iaas/tools/oci-cli/latest/oci_cli_docs/cmdref/identity-domains/app/create.html), [register secrets with gh](https://cli.github.com/manual/gh_secret_set)

```bash
cat .state/resources.json
gh variable list --repo "$GITHUB_REPOSITORY"
gh secret list --repo "$GITHUB_REPOSITORY"
```

The IDs are in `.state/resources.json`. If a step fails, correct the cause and retry `apply` to resume. Preserve state: The script does not automatically rollback or reconcile manual changes. Use another copy for another environment. If there is already a trust for the GitHub issuer in that domain, the script stops to avoid changing an existing integration.

## Run the test on GitHub

```bash
gh workflow run oci-wif-integration.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH"
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-wif-integration.yml --limit 5
```

Copy the ID of the desired run:

```bash
RUN_ID=SUBSTITUA_PELO_ID_DA_EXECUCAO
gh run watch "$RUN_ID" --repo "$GITHUB_REPOSITORY" --exit-status
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log |
  sed -nE 's/^.*(Troca JWT por RPST concluida\.|Acesso OCI validado: ListObjects retornou HTTP [0-9]+|Objetos nesta pagina: [0-9]+)$/\1/p'
```

The above command only shows the three result messages, without the step and time prefixes. Expected result:

```text
Troca JWT por RPST concluida.
Acesso OCI validado: ListObjects retornou HTTP 200
Objetos nesta pagina: 0
```

The quantity depends on the bucket; zero objects is also success. The workflow uses `ubuntu-24.04` and does not publish keys or tokens as artifacts.

The filter only shows produced messages; a failure may leave the output incomplete or empty. Confirm success by `gh run watch --exit-status` above. To investigate a failure, only show the logs for the steps that failed:

```bash
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log-failed
```

## Resolve common faults

| Failure | Action |
| --- | --- |
| `GITHUB_REPOSITORY` invalid | Edit `config/lab.env`: use `GITHUB_REPOSITORY=seu-usuario/oci-wif-lab`, without `https://github.com/`, `git@github.com:`, `.git`, spaces or trailing slash. Repeat the same command `plan` or `apply`. |
| Dummy value or empty field | The message lists the fields that need to be completed in `config/lab.env`. Edit only the local file, without changing the public example. |
| `OCI_DOMAIN_URL` invalid | Use the Identity Domain HTTPS URL, with optional `443` port, no API paths, and no OCI Console address. |
| OCI session expired | Repeat `oci session authenticate` with the same profile. |
| Access denied on plan | Check the gh account and OCI administrator permissions on the domain and compartment. |
| Domain not found | Enter `OCI_DOMAIN_OCID` or `OCI_DOMAIN_COMPARTMENT_OCID`. |
| Existing name or trust | Review the existing resource; the script does not automatically replace it. |
| Secret not returned | Check the domain's permission and API; the script stops before registering an invalid value. |
| Exchange for RPST returns 400 or 401 | Check Client ID/Secret, active app and trust, audience, branch and workflow path. |
| ListObjects returns 403 or 404 | Check policy, domain, bucket and namespace; wait for the IAM to propagate and repeat the test. |
| Workflow not found | Confirm that the push published `.github/workflows/oci-wif-integration.yml` to the target repository's default branch. |

Keep the workflow path and name: they are part of the trust. Local blocking of a different branch does not prove the application of IAM rules.

## Remove and clean the laboratory

Run the cleanup in the same folder used by `apply`, with `config/lab.env`, `.state/`, and `.generated/` preserved. The script checks the context and resource names before removing registered IDs. Renew the OCI session if it has expired.

### Review what will be removed

```bash
bash scripts/cleanup.sh plan
```

The plan shows the target GitHub account, domain, and involved IDs, without excluding resources. Also review `.generated/cleanup-plan.json`.

### Remove OCI and GitHub integration

```bash
bash scripts/cleanup.sh apply
```

The command performs cleanup in this order:

1. Disables the laboratory workflow, if it is published.
2. Disables the OAuth application to block further token exchanges.
3. Deletes the IAM policy created by the lab.
4. Deletes the Identity Propagation Trust created by the lab.
5. Deletes the OAuth application.
6. Remove the secret `OCI_CLIENT_SECRET` and the nine variables registered by the procedure on GitHub.

The variables removed are `OCI_CLIENT_ID`, `OCI_REGION`, `OCI_DOMAIN_URL`, `OCI_NAMESPACE`, `OCI_BUCKET`, `EXPECTED_REPOSITORY`, `EXPECTED_BRANCH`, `OIDC_AUDIENCE` and `OCI_RES_TYPE`. The script removes these names even if they existed before the lab; previous values ​​are not restored. It only clears the variables and secret when the state records the start of the GitHub configuration.

The bucket, its objects, the compartment, the Identity Domain, and the GitHub repository remain. RPSTs already issued expire naturally; deleting the policy removes the authorization granted by it after IAM propagation. Other policies that may exist continue to be evaluated normally.

The OCI delete commands used by the script are [app delete](https://docs.oracle.com/en-us/iaas/tools/oci-cli/latest/oci_cli_docs/cmdref/identity-domains/app/delete.html), [identity propagation trust delete](https://docs.oracle.com/en-us/iaas/tools/oci-cli/latest/oci_cli_docs/cmdref/identity-domains/identity-propagation-trust/delete.html), and `iam policy delete`.

If a step fails, correct the cause and retry `cleanup.sh apply`. Progress stays at `.state/cleanup.json` to resume pending steps. After cleaning, the status is marked as complete: use another clean copy for a new lab.

### Also delete the test repository

Optional: Run only for your own repository created during the lab, after you complete the integration cleanup. This deletes the remote repository, including its files, history, and runs; the local copy remains.

```bash
source <(sed 's/\r$//' config/lab.env)
printf 'Repositorio de TESTE que sera excluido: %s\n' "$GITHUB_REPOSITORY"
gh auth refresh --hostname github.com --scopes delete_repo
gh repo delete "$GITHUB_REPOSITORY"
```

The CLI asks you to confirm the deletion. Do not use the public procedure repository as the target for this operation. [Delete a repository with gh](https://cli.github.com/manual/gh_repo_delete)

### Exclude bucket and compartment dedicated to testing

The procedure uses existing OCI resources and does not automatically delete them. Only run the commands below if the bucket and compartment have been reserved exclusively for this lab and will no longer be used.

First, query the bucket and its objects:

```bash
source <(sed 's/\r$//' config/lab.env)
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$OCI_REGION" \
  os bucket get --namespace-name "$OCI_NAMESPACE" --bucket-name "$OCI_BUCKET"
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$OCI_REGION" \
  os object list --namespace-name "$OCI_NAMESPACE" --bucket-name "$OCI_BUCKET" --all
```

To delete the empty bucket:

```bash
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$OCI_REGION" \
  os bucket delete --namespace-name "$OCI_NAMESPACE" --bucket-name "$OCI_BUCKET"
```

The above command does not use `--empty`: if there is content or other dependencies, the deletion fails instead of automatically removing them. [Bucket delete behavior](https://docs.oracle.com/en-us/iaas/tools/oci-cli/latest/oci_cli_docs/cmdref/os/bucket/delete.html)

After confirming that the compartment contains no other resources or subcompartments, delete it:

```bash
IAM_REGION=$(jq -r '.iam_region' .generated/context.json)
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" --region "$IAM_REGION" \
  iam compartment delete --compartment-id "$OCI_COMPARTMENT_OCID"
```

You do not need to delete the Identity Domain to remove this lab.

### End local session and restore sample

When finishing all operations using the OCI CLI:

```bash
oci session terminate --profile "$OCI_ADMIN_PROFILE"
cp config/lab.env.example config/lab.env
```

The first command removes the OCI session profile and its referenced key files; Use it only for the dedicated administrative profile created in this script. The second restores the dummy values ​​from the local file. State files are kept for reference and are not published by Git. [Log OCI CLI session](https://docs.oracle.com/en-us/iaas/tools/oci-cli/latest/oci_cli_docs/cmdref/session/terminate.html)
