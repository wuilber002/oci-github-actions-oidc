# Lab OAUTH: OAuth Access Token and impersonation

[Read this file in Portuguese](README.md)

This lab uses GitHub's OIDC to obtain an OAuth Access Token and query the service user by ID in the Identity Domain Users API. The workflow runs in a runner hosted on GitHub.

**The application's Client Secret is a persistent credential.** It is located in Actions Secrets; the received token is temporary. There is no RSA key generation by the runner in this flow.

The flow uses impersonation of a service user according to [official Oracle documentation](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/token_exchange_grant_type_oauth.htm). Deployment and cleanup are handled by a local OCI CLI session. The enforcement application is not assigned administrative role.

Confirm integration by running the positive test and rejection tests described in this guide. Completion requires verifying the token exchange and API call on the target domain. Mock tests from the repository are a supplementary check.

## Prerequisites

- Linux or WSL with Bash, Git, Python 3.10+, OCI CLI, GitHub CLI, `jq` and `sed`.
- Git with name/email configured and GitHub with permission to manage the test repository.
- Identity Domain administration to create application, service user, trust and AppRole assignment.
- Identity Domain without another trust for the GitHub issuer. Run the labs sequentially with cleanup between them, or use different domains.
- Use a **Identity Domain dedicated to the laboratory**. The service user receives `User Administrator` for the Users API. This role allows you to manage users and groups; although the test only does GET, the permission is not read-only. The role does not, by itself, grant access to buckets or other OCI services.

```bash
git --version
python3 --version
oci --version
gh --version
jq --version
oci identity-domains identity-propagation-trust create \
  --help | grep 'impersonation-service-users'
```

The last command needs to offer `--impersonation-service-users`. If they are missing, update the OCI CLI before continuing.

## 1. Prepare the GitHub repository

Follow the [common GitHub repository procedure](../../docs/github-repository.en.md), using `LAB=oauth`. It covers new or existing repositories, copying files, publishing to the default branch and checking the workflow.

If you have already completed this procedure, continue below. Run the commands **in the root of the test repository**, where `scripts/` and `config/` are located, and not inside the catalog folder. A folder without `.git` can also generate the parameters with the `--repository` option, described below.

## 2. Consult the OCI and generate the local configuration

Choose one of the authentication options below and then continue generating the parameters.

### Option A: Reuse endpoint authentication

Use OCI CLI authentication already available on the same endpoint. Variables need to be **exported** so that scripts can inherit them. If the command below works, there is no need to log in again:

```bash
oci iam region-subscription list --all --output table
```

The preparer respects the native CLI selection (`OCI_CLI_AUTH`, `OCI_CLI_PROFILE`, `OCI_CLI_CONFIG_FILE` and exported credentials). To discover non-secret parameters, use `OCI_CLI_TENANCY` and `OCI_CLI_REGION` before the profile values. Does not require a configuration file when this data is available in the environment.

Only variables recognized by the OCI CLI are inherited this way. A configuration built within an SDK program does not automatically configure the CLI. [Official OCI CLI Variables and Precedence](https://docs.oracle.com/en-us/iaas/Content/API/SDKDocs/clienvironmentvariables.htm)

### Option B: Authenticate with a dedicated session

If you don't have authentication yet, create a dedicated session:

```bash
OCI_ADMIN_PROFILE=OAUTH_LAB_ADMIN
OCI_LOGIN_REGION=sa-saopaulo-1
oci session authenticate --region "$OCI_LOGIN_REGION" --profile-name "$OCI_ADMIN_PROFILE"
oci session validate --profile "$OCI_ADMIN_PROFILE" --auth security_token
export OCI_CLI_PROFILE="$OCI_ADMIN_PROFILE"
export OCI_CLI_AUTH=security_token
```

Replace the region with the one corresponding to the tenancy. The authenticated identity needs to query the tenancy and administer the selected Identity Domain. Sessions, keys, and administrative tokens remain on the local endpoint.

### Generate parameters with selected authentication

The next steps are the same for both authentication options. If the local folder already has Git and `origin`, generate the plan with the command below. For a folder extracted from ZIP, use the alternative with `--repository` below:

```bash
bash scripts/prepare-env.sh plan
cat .generated/environment-plan.json
```

If the folder was extracted from a ZIP or does not already have `.git`, enter the remote repository explicitly. It needs to exist on GitHub; the local folder does not need to be a checkout:

```bash
GITHUB_REPOSITORY=seu-usuario/oci-oauth-lab
bash scripts/prepare-env.sh plan --repository "$GITHUB_REPOSITORY"
bash scripts/prepare-env.sh apply --repository "$GITHUB_REPOSITORY"
```

Use the same `--repository` in queries and generation. If you need to select a domain, also add `--domain-id`. Repository creation and publication are still described in the common guide; the workflow can only be executed after publishing your files to the default branch.

Without `--repository`, the command discovers the destination from the remote `origin`. In both modes, it queries your default branch and numeric ID, gets the tenancy/region from the environment or OCI profile, and finds the home region and Identity Domain. Unique application, trust, and service user names are derived from the repository ID. Does not request or print Client Secret, tokens or keys.

If there is exactly one active domain in the root of the tenancy, it is selected. If there are several or the domain is in another compartment, inform its OCID explicitly in the plan and in the application:

```bash
OCI_DOMAIN_ID=SUBSTITUA_PELO_OCID_DO_DOMINIO
bash scripts/prepare-env.sh plan --domain-id "$OCI_DOMAIN_ID"
```

After reviewing the selected domain, use the corresponding command to generate `config/lab.env`:

```bash
# Automatic selection of a single active domain:
bash scripts/prepare-env.sh apply
```

Or, if you explicitly selected a domain:

```bash
bash scripts/prepare-env.sh apply --domain-id "$OCI_DOMAIN_ID"
```

Check the generated file and load the local parameters:

```bash
cat config/lab.env
source <(sed 's/\r$//' config/lab.env)
bash scripts/configure.sh check
```

| Parameter | Origin |
| --- | --- |
| `GITHUB_REPOSITORY`, `GITHUB_BRANCH` | Remote repository and default branch queried on GitHub |
| `OCI_DOMAIN_URL` | OCI domain selected in query |
| `OCI_ADMIN_PROFILE`, `OCI_ADMIN_AUTH` | `inherit` preserves CLI selection on terminal; only explicit options are fixed |
| `OCI_REGION` | Region consulted in the environment or profile |
| `OCI_APP_NAME`, `OCI_TRUST_NAME`, `OCI_SERVICE_USER` | Names derived from the numeric repository ID |
| `OIDC_AUDIENCE` | Unique audience derived from the same identifier |
| `OCI_SCOPE` | `urn:opc:idm:__myscopes__`, used for testing the Users API |

`prepare-env.sh` queries services and generates local files only. The Identity Domain is pre-existing and is neither created nor removed by the lab. Application, service user, grant and trust are created in the next step and registered for cleanup. This laboratory does not need a dedicated bucket or compartment.

It is not necessary to copy `lab.env.example`: it is just a field reference. To update an existing `lab.env` before deployment, repeat the prepare command with `--refresh`. To choose another name prefix, use `--name prefixo-exclusivo` in the plan and application. Changes are blocked if there is integration state in that copy; complete the cleanup and use a clean copy for another environment.

Credential variables are not copied to `lab.env`, `.generated`, or `.state`; must remain exported to prepare, deploy and clean. To overwrite options on a one-off basis, use `--profile NOME`, `--auth METODO` or `--config-file /caminho/oci-config`. Only these explicit choices are recorded as local parameters. If the tenancy or region cannot be identified, enter `--tenancy-id OCID` or `--region sa-saopaulo-1`. Do not run scripts with `bash -x` or `oci --debug`, and do not publish local configuration or state files.

## 3. Review the plan and implement

```bash
bash scripts/configure.sh plan
cat .generated/app.json
cat .generated/user.json
cat .generated/trust.json
cat .generated/grant.json
```

The plan queries permissions and resources and writes only local files. IDs marked in models are replaced during `apply`. It does not reuse the names of other people's resources or alter existing trusts.

```bash
bash scripts/configure.sh apply
cat .state/resources.json
```

The `apply` creates and records, in order:

1. Confidential OAuth App without Administrative App Roles; activates the application.
2. Dedicated user with `serviceUser=true`, without password or API key.
3. Grant of `User Administrator` to service user. The permission resides with the user, not the app.
4. Trust that authorizes the Client ID and maps the exact `sub` from GitHub to this service user.
5. Variables with prefix `OAUTH_` and secret `OAUTH_CLIENT_SECRET` in the test repository.

The OAuth trust uses `clientClaimName=aud` and `clientClaimValues` to restrict the audience. The impersonation rule requires the exact `sub` of the repository and branch, without a wildcard. During configuration, the script consults the standard GitHub subject prefix and supports both the classic format and the immutable format, which includes the owner and repository IDs. The lab breaks if the repository uses a subject customization. This lab does not use `claimValidations` from the RPST flow and does not require the workflow path on the server. Restrict who can modify or run workflows on the authorized branch. Do not configure a GitHub Environment without adapting the trust: it changes the format of `sub`.

The Client Secret passes from the OCI response, in memory, to the stdin of `gh secret set`. It is not written to `.generated`, `.state`, command arguments, or logs. The remaining parameters are Actions Variables. `OAUTH_` names already existing on GitHub cause the first registration to stop, so as not to overwrite a previous configuration.

If a step fails, correct the cause and retry `apply`. The state avoids recreating already registered resources. Do not delete `.state` to try again. There is a window between remote creation and local recording of the ID; If the process dies exactly there, search for the resource by name and manually reconcile before continuing. There is no automatic rollback.

All deployment steps use `oci` and `gh`. The JSONs in `.generated/` allow you to review submitted content. User creation uses `oci raw-request` with the REST SCIM body of `.generated/user.json`, as per the documentation; the returned ID is saved before continuing. The script requires `serviceUser=true` before assigning privileges and checks the HTTP status, as `raw-request` may end up with a zero code even on error HTTP responses. The commands corresponding to each resource are in `scripts/manage.py`; the `domain()` and `oci()` functions add endpoint, profile and local authentication. To reproduce an isolated operation, consult your `--help` and use `--request-body file://.generated/user.json` in `raw-request` for the user and `--from-json file://...` in the other commands; do not repeat creations outside of state control.

## 4. Validate positive execution

```bash
source <(sed 's/\r$//' config/lab.env)
gh variable list --repo "$GITHUB_REPOSITORY"
gh secret list --repo "$GITHUB_REPOSITORY"
gh workflow run oci-oauth-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=positive
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-oauth-integration.yml --limit 5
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
Troca JWT por OAuth Access Token concluida.
Identity Domain validado: GetUser retornou HTTP 200.
Usuario de servico consultado: ID corresponde ao lab.
```

Success requires the workflow to end with code zero **and** the API message to return HTTP 200. An empty filtered output is not success. In UPST, zero objects is also success; the number depends on the bucket. The runner does not print object names, user data, keys, or tokens outside of GitHub masking commands.

In case of failure:

```bash
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log-failed
```

On an impersonation rule failure, the log reads `GitHub OIDC sub`. This claim is not the JWT and allows comparing the effective execution context with the rule registered in the trust.

## 5. Test rejections

Run only **after successful positive testing**, to avoid confusing a configuration failure with correct application of restrictions.

```bash
gh workflow run oci-oauth-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=wrong-audience
gh workflow run oci-oauth-integration.yml --repo "$GITHUB_REPOSITORY" \
  --ref "$GITHUB_BRANCH" -f test_case=bad-secret
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-oauth-integration.yml --limit 5
```

For each run, use the corresponding ID in `gh run watch --exit-status` and see the result:

```bash
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log |
  sed -nE 's/^.*(Teste negativo aprovado: .*)$/\1/p'
```

Each test must end green with `Teste negativo aprovado: Troca de token rejeitado com HTTP ...`. The runner only considers 400, 401 or 403 rejections of the exchange approved; network failures/5xx fail the job. If the improper exchange is accepted, the job fails. These tests do not change the stored secret or trust; the audience or secret are only replaced in memory on this run.

Branch/repository locking in Python protects normal execution, but is not a substitute for testing the rules on the server. The conditions of the trust are effective OCI control. To prove rejection from another source, it is necessary to execute a workflow from that source with a true JWT, without disabling the conditions in the trust.

## 6. Remove all integration created by the lab

In the same deployment folder, with `config/lab.env`, `.generated/` and `.state/` preserved:

```bash
source <(sed 's/\r$//' config/lab.env)
bash scripts/cleanup.sh plan
bash scripts/cleanup.sh apply
cat .state/resources.json
```

Cleaning checks context, registered names and IDs. Disables the workflow, deactivates the app, removes the AppRole grant, the trust, the service user, the OAuth application and all variables/secrets registered by the lab. Does not delete pre-existing resources. When finished, it also removes `config/lab.env` if the file was generated by `prepare-env.sh` and remains unchanged. If the file has been edited, it is preserved for manual review and removal. The record is in `.state/env-preparation.json`.

If it fails, correct the cause and repeat `cleanup.sh apply`: completed steps remain in status and are not repeated. The `cleanup_complete` field should be `true` when complete. Afterwards, `configure.sh apply` blocks reuse state; use a clean copy for retesting.

Also confirm GitHub:

```bash
gh workflow list --repo "$GITHUB_REPOSITORY" --all
gh variable list --repo "$GITHUB_REPOSITORY"
gh secret list --repo "$GITHUB_REPOSITORY"
```

The workflow is disabled and there should be no names with the prefix `OAUTH_` left. Deleted IDs remain logged for auditing; they are not credentials. Tokens already issued expire naturally; removing permissions is subject to IAM propagation. Do not remove the Identity Domain to clean up this integration only.

### Also delete the test repository

Optional, after cleaning. This deletes remote files, history, and runs. The local copy remains. Check that the variable points to the test repo, not the public catalog:

```bash
printf 'Repositorio de TESTE que sera excluido: %s\n' "$GITHUB_REPOSITORY"
gh auth refresh --hostname github.com --scopes delete_repo
gh repo delete "$GITHUB_REPOSITORY"
```

The GitHub CLI asks for confirmation. In shared repository, only remove lab files per commit/revision and keep the repository.

### End local session

If you reused a pre-existing authentication, preserve your profiles and credentials. Only run the block below if you created the dedicated section of this guide, after completing all queries and deletions:

```bash
OCI_SESSION_PROFILE=OAUTH_LAB_ADMIN
if [[ -n "${OCI_CLI_CONFIG_FILE:-}" ]]; then
  oci --config-file "$OCI_CLI_CONFIG_FILE" session terminate --profile "$OCI_SESSION_PROFILE"
else
  oci session terminate --profile "$OCI_SESSION_PROFILE"
fi
```

Close only the dedicated profile created for the lab: the command removes the files from that session. The generated parameter file is already removed by cleanup if it has not been changed. State ignored files remain as local record. To also delete the state/context, after checking the cleaning and saving the necessary record:

```bash
# Run only at the root of the test copy and after the cleanup is complete.
python3 -c 'import json,shutil; s=json.load(open(".state/resources.json")); assert s.get("cleanup_complete") is True; [shutil.rmtree(p) for p in (".state", ".generated")]'
```

## Diagnosis

In OCI failures, the script presents the available structured fields: HTTP status, code, sanitized message and Request ID. Headers, credentials, and raw responses are not displayed. Preserve the state and use these fields to distinguish attribute validation, authentication, and authorization before retrying `apply`.

| Symptom | Correction |
| --- | --- |
| Invalid/empty field | Review the `prepare-env.sh plan` query and generate the file before deployment; use `--refresh` only if there is no integration state yet |
| More than one active domain | Enter `--domain-id` in the plan and application, using the OCID of the test domain |
| Profile not found or session expired | Create/renew the session with the profile entered in `--profile` |
| Another GitHub trust on the domain | Clean up previous integration or use a dedicated domain; do not overwrite existing trust |
| Name already exists | Use unique names; don't delete a resource from another integration |
| CLI administration fails | Renew local session and check permissions on Identity Domain |
| Exchange 400/401/403 | Check secret, active app, `oauthClients`, issuer, audience, sub, branch and workflow; preserve the state |
| OAuth exchange works but Users returns 403 | Check the service user grant, scope and propagation of permissions |
| Workflow does not appear | Publish `.github/workflows/` to the root and default branch of the test repo |
| Deletion failed due to manually removed resource | Reconcile the ID and checkpoint in state with the audit before resuming; script does not automatically ignore remote errors |

Do not publish `config/lab.env`, `.state`, `.generated`, keys or tokens. To keep the lab reproducible, preserve workflow and script paths; they are part of the trust configuration.
