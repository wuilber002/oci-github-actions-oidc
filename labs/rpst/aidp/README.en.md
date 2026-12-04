# Lab GitHub Actions → RPST → Oracle AI Data Platform

[Read this file in Portuguese](README.md)

This lab delivers a reproducible example of GitHub Actions for Oracle AI Data Platform (AIDP). The job gets an OIDC JWT from GitHub, exchanges it for a temporary RPST in OCI, and uses the official AIDP CLI with security_token authentication.

Python generates an ephemeral RSA private key, obtains the RPST, and prepares an OCI profile in RUNNER_TEMP. The token, key and profile receive permission 0600, are not sent to logs, outputs or artifacts, and cease to exist together with the runner.

## Lab files

| File | Purpose |
| --- | --- |
| `README.md` | Setup, testing and cleaning procedure. |
| `.github/workflows/oci-aidp-rpst.yml` | Manually triggered workflow: installs AIDP CLI, gets RPST, allows identity discovery without upload, and uses `notebook update-content` and `notebook get-content` in full test. |
| `config/lab.env.example` | Model of local laboratory variables. Copy to `config/lab.env` and fill in your environment's data. |
| `config/app.json` | Confidential OAuth application template created in Identity Domain. |
| `config/trust.json` | Identity Propagation Trust template that accepts the GitHub JWT and defines the federated identity. |
| `scripts/configure.sh` | Checks the environment, generates the plan and creates app, trust, policy and GitHub repository settings. |
| `scripts/render.jq` | Assembles the IAM statement limited to the configured repository, workflow, domain and compartment. |
| `scripts/exchange_rpst.py` | Requests the JWT OIDC from GitHub, generates the ephemeral RSA pair, exchanges the JWT for RPST and prepares the temporary profile for the CLI. |
| `scripts/workspace-access.sh` | Finds the federated principal in Audit, creates the role and grant `USER` in the workspace, and then removes them, using OCI CLI and GitHub CLI. |
| `notebooks/hello.ipynb` | Minimum notebook sent to the workspace to prove writing and reading in AIDP. Your cells are not executed by the workflow. |
| `docs/oidc-rpst-aidp.en.svg` | Illustrates JWT claims, their propagation to the RPST, the IAM policy, and the AIDP workspace grant. |
| `scripts/cleanup.sh` | Plan and remove app, trust, lab policy, and GitHub configuration, depending on local status. The notebook is removed separately. |
| `scripts/copy-to-repo.sh` | Copies the necessary files from the lab to an existing test repository. |
| `.gitignore` | Prevents versioning of the environment, state, plan and local credentials file. |
| `.gitattributes` | Standardizes line breaks in text files. |

`config/lab.env`, `.generated/`, and `.state/` are created or used locally and outside of Git. The first holds environmental values; the others keep the plan and identifiers needed to resume or clear the configuration. Do not publish these files.

## From GitHub OIDC to RPST

The design adapts the steps **JWT received → claims propagated to RPST → IAM policy → workspace permission** to AIDP. The values ​​are examples; `configure.sh` generates the actual conditions for the informed repository.

![GitHub OIDC flow, OCI RPST, IAM policy and AIDP workspace permission](docs/oidc-rpst-aidp.en.svg)

The job requests the JWT from GitHub. To exchange it, use the OAuth application configured with `client_id` and `client_secret` and present an RSA public key. The private key stays in the runner and signs OCI calls after the RPST is issued. The IAM policy and the `USER` grant in the workspace are different checks: a valid policy alone does not authorize the notebook to be sent to the workspace.

## Complete lab flow

```mermaid
sequenceDiagram
    autonumber
    participant Admin as Operator (OCI/GitHub CLI)
    participant Job as GitHub Actions
    participant OIDC as GitHub OIDC
    participant Domain as OCI Identity Domain
    participant IAM as OCI IAM
    participant AIDP as AIDP workspace

    Admin->>Domain: configure.sh creates OAuth app and GitHub trust
    Admin->>IAM: configure.sh creates or updates a scoped IAM policy
    Admin->>Job: configure.sh sets variables and client_secret
    Admin->>AIDP: Grants workspace RBAC to federated identity (separate step)

    Job->>OIDC: Requests OIDC JWT for configured audience
    OIDC-->>Job: Signed JWT with workflow claims
    Job->>Job: Generates ephemeral RSA pair and keeps private key on runner
    Job->>Domain: Sends JWT, public key, client_id/secret and RPST request
    Domain->>OIDC: Retrieves GitHub JWKS public keys
    Domain->>Domain: Validates JWT, claims, trust and application
    Domain-->>Job: Issues RPST bound to RSA public key

    Job->>IAM: AIDP CLI sends RPST and request signed with private key
    IAM->>IAM: Validates RPST, signature and federated identity policy
    IAM->>AIDP: Forwards IAM-authorized request
    AIDP->>AIDP: Checks workspace RBAC permission
    AIDP-->>Job: Creates NOTEBOOK file
    Job->>IAM: CLI signs another request to read the file
    IAM->>AIDP: Forwards authorized read
    AIDP-->>Job: Confirms notebook exists
    Job->>Job: Removes temporary RPST, key and profile
```

The RSA private key does not participate in the JWT request to GitHub nor is it sent to OCI. The OAuth application's `client_secret` remains in GitHub Actions as secret; the RSA key is generated again in each job. The result of this lab is the file committed to the workspace, without running its cells.

## Prerequisites

- GitHub CLI, OCI CLI, jq, git and sha256sum on Linux/WSL, with authentication on CLIs.
- A new or existing test GitHub repository, separate from the lab catalog.
- OCI administrative profile authorized to create application, trust and policy or update an explicitly informed shared policy.
- Existing AIDP instance in the compartment. This lab does not create an instance, workspace, or data.
- Administrative access to the RBAC of the AIDP instance and workspace to create a role and grant `USER`.
- GitHub's default and immutable OIDC subject.

## Get a working copy from the lab

Clone this catalog and copy **only** the AIDP RPST lab folder to a workbook. Run the next commands on Linux/WSL; `cp -a` also copies `.github/`, `.gitignore` and `.gitattributes`.

```bash
git clone https://github.com/wuilber002/oci-github-actions-oidc.git
cd oci-github-actions-oidc
mkdir ../oci-rpst-aidp-lab
cp -a labs/rpst/aidp/. ../oci-rpst-aidp-lab/
cd ../oci-rpst-aidp-lab
```

This folder contains only the lab. Do the configuration and following commands **there**, not in the catalog root. For a new GitHub repository, this will be the root of the test repository. For an existing repository, you will copy its files to a clean clone in the "Create or update test repository" step.

## Settings

cp config/lab.env.example config/lab.env
nano config/lab.env
bash scripts/configure.sh check

Fill in OCI_AIDP_ID with the OCID of the AIDP instance. The examples use sa-saopaulo-1.
Fill in `AIDP_WORKSPACE_KEY` with the key of an existing workspace. It is the default value of the workflow and can be overridden when triggering each execution. The test pattern sends `notebooks/hello.ipynb` to `/Workspace/Shared/oidc-rpst-lab-RUN_ID-ATTEMPT.ipynb` in this workspace.

If the tenancy has already reached the policy limit, enter in `OCI_EXISTING_POLICY_OCID` the OCID of an existing policy in the same AIDP compartment. The lab preserves existing statements, includes only the statement restricted to its repository, and removes it during cleanup. Do not provide a shared policy without authorization from the respective owner.

## Publish the lab to the test repository

Choose **one** of the options below. In `config/lab.env`, `GITHUB_REPOSITORY` must contain `dono/nome` of the repository that will receive the lab, and `GITHUB_BRANCH` must be the branch where the workflow will be published. Do not use the public catalog repository as a target.

### Option A: Create a new repository

In the `oci-rpst-aidp-lab` folder, initialize Git, register only the lab files, and create the repository on GitHub with the GitHub CLI. `--push` pushes the commit to the configured branch.

```bash
source <(sed 's/\r$//' config/lab.env)
git init --initial-branch "$GITHUB_BRANCH"
git add README.md README.en.md .gitignore .gitattributes .github config docs scripts notebooks
git commit -m "Add AIDP RPST laboratory"
gh repo create "$GITHUB_REPOSITORY" --private --source=. --remote=origin --push
```

Continue in this same folder for `plan`, `apply`, testing and cleaning.

### Option B: Use an existing repository

Still in the `oci-rpst-aidp-lab` folder, clone the test repository next to it. `copy-to-repo.sh` copies only the necessary files to the root of this clone and preserves the README and history it already has. The destination must be without local changes and must not yet contain lab files.

```bash
source <(sed 's/\r$//' config/lab.env)
gh repo clone "$GITHUB_REPOSITORY" ../oci-rpst-aidp-target
git -C ../oci-rpst-aidp-target switch "$GITHUB_BRANCH"
bash scripts/copy-to-repo.sh ../oci-rpst-aidp-target
cd ../oci-rpst-aidp-target
git add OCI-AIDP-RPST-LAB.md OCI-AIDP-RPST-LAB.en.md .gitignore .gitattributes .github config docs scripts notebooks
git commit -m "Add AIDP RPST laboratory"
git push origin "$GITHUB_BRANCH"
```

Continue **on target clone** for `plan`, `apply`, testing and cleaning. If the repository already contains the lab, do not run the copy again: compare the files and preserve `config/lab.env`, `.generated/` and `.state/` from the existing deployment.

With the repository already published, activate the immutable OIDC subject once on GitHub:

source <(sed 's/\r$//' config/lab.env)
gh api --method PUT "repos/$GITHUB_REPOSITORY/actions/oidc/customization/sub" \
--input - <<< '{"use_default":true,"use_immutable_subject":true}'

## Create the integration

In the test repository folder, use `OCI_ADMIN_PROFILE` of `config/lab.env` to create a temporary administrative session. Keep `OCI_ADMIN_AUTH=security_token` in the file. The first command opens the OCI login in the browser (or shows the link to open it); complete authentication before proceeding. The session and local key created by the CLI are in `~/.oci/`, they are not sent to GitHub.

```bash
source <(sed 's/\r$//' config/lab.env)
oci_local() {
  env -u OCI_CLI_USER -u OCI_CLI_FINGERPRINT -u OCI_CLI_TENANCY \
      -u OCI_CLI_REGION -u OCI_CLI_KEY_FILE -u OCI_CLI_SECURITY_TOKEN_FILE \
      -u OCI_CLI_CONFIG_FILE -u OCI_CLI_PROFILE -u OCI_CLI_AUTH \
    oci "$@"
}
oci_local session authenticate --profile-name "$OCI_ADMIN_PROFILE" --region "$OCI_REGION"
oci_local session validate --config-file "$HOME/.oci/config" \
  --profile "$OCI_ADMIN_PROFILE" --auth security_token
```

`validate` should show how long the session is valid. If you already have a profile with an active session, you can just run `validate`. If the session expires during the lab or cleaning, repeat `session authenticate` with the same profile. The `OCI_CLI_*` variables are only taken from these commands so that another login configured on the terminal does not replace the chosen profile.

With the session valid, plan, review the generated files and apply:

bash scripts/configure.sh plan
cat .generated/trust.json
cat .generated/policy.txt
bash scripts/configure.sh apply

apply creates OAuth application and Identity Propagation Trust. By default, it also creates a policy limited to the AIDP compartment and the repository and workflow claims. If `OCI_EXISTING_POLICY_OCID` is filled in, it only adds this statement to the informed policy, with concurrency control, without replacing existing statements. It also registers the variables and secret in the test repository.

If you are repeating the lab in the same repository, the previous `cleanup.sh` left the workflow disabled. Enable it after `apply`:

source <(sed 's/\r$//' config/lab.env)
gh workflow enable oci-aidp-rpst.yml --repo "$GITHUB_REPOSITORY"

## Authorize federated identity in workspace

`apply` configures the OIDC → RPST exchange and the IAM policy. AIDP also requires permission on the workspace. Since the OCID of the federated identity is observed after the first call, do an initial run with `discovery_only=true`: it queries the AIDP, registers the principal in Audit, and finishes without trying to send the notebook. Then grant `USER` to an exclusive role in the laboratory. **Do not reuse the OCID from a previous test:** When recreating the integration, confirm the identity issued in this run.

Run the commands in the test repository folder. The script uses the `config/lab.env` administrative profile and isolates the `OCI_CLI_*` variables that may be active on the terminal.

**Step 1 — trigger and identify the run.** `gh workflow run` returns the link of the newly created run. Extract the ID from this link, without consulting the execution list, which may take a while to show the new execution. This is the **run ID**, not the job ID `validate-aidp`.

```bash
if DISPATCH_OUTPUT=$(gh workflow run oci-aidp-rpst.yml \
     --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" \
     -f discovery_only=true 2>&1); then
  printf '%s\n' "$DISPATCH_OUTPUT"
  RUN_ID=$(printf '%s\n' "$DISPATCH_OUTPUT" | \
    sed -nE 's#.*https://github.com/[^[:space:]]+/actions/runs/([0-9]+).*#\1#p' | head -n 1)
  if [[ "$RUN_ID" =~ ^[0-9]+$ ]]; then
    printf 'ID da nova execucao: %s\n' "$RUN_ID"
  else
    printf 'Nao foi possivel extrair o ID. Copie o numero no fim do link acima.\n' >&2
  fi
else
  printf 'Nao foi possivel disparar o workflow: %s\n' "$DISPATCH_OUTPUT" >&2
fi
```

**Step 2 — monitor the execution.** Use the `RUN_ID` displayed in step 1. If you opened another terminal, enter that number again. The discovery run must end successfully, with the RPST switch and AIDP query completed; the notebook shipping step is skipped.

```bash
if [[ "$RUN_ID" =~ ^[0-9]+$ ]]; then
  if gh run watch "$RUN_ID" --repo "$GITHUB_REPOSITORY" --exit-status; then
    printf 'Execucao concluida com sucesso.\n'
  else
    printf 'Execucao falhou. Confira o log do run %s.\n' "$RUN_ID" >&2
  fi
else
  printf 'Defina RUN_ID com o numero da execucao recem-criada.\n' >&2
fi
```

Query Audit with the execution ID. The script only accepts a `identityfederateddomainapp` parent associated with the AIDP instance and the configured branch. If the event still does not appear, wait a few minutes and repeat `plan`. No roles or permissions are created in this step.

```bash
bash scripts/workspace-access.sh plan "$RUN_ID"
```

Review the displayed principal, instance, and workspace. `apply` queries Audit again, creates a unique role, adds the principal as a member `USER`, and grants `USER` the role only in the configured workspace. The state is saved in `.state/` to allow resumption and cleanup. Run once; if it fails, preserve `.state/` and repeat the same command after correcting the cause.

```bash
bash scripts/workspace-access.sh apply "$RUN_ID"
```

Workspace `USER` allows you to create files in the Shared folder. This lab only grants access to `AIDP_WORKSPACE_KEY`; To test another workspace, create a separate lab or configure RBAC for that workspace. Role and grant are AIDP features and need to be removed separately from the OCI configuration. [roles API](https://docs.oracle.com/en/cloud/paas/ai-data-platform/aiwap/api-role.html) and [workspace permissions](https://docs.oracle.com/en/cloud/paas/ai-data-platform/aiwap/op-aidataplatforms-aidataplatformid-workspaces-workspacekey-actions-managepermission-post.html).

## Run again and validate

Trigger the workflow without `discovery_only`, extract the link ID returned by the command itself and track this new execution. She must send and query the notebook successfully.

```bash
source <(sed 's/\r$//' config/lab.env)
if DISPATCH_OUTPUT=$(gh workflow run oci-aidp-rpst.yml \
     --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" 2>&1); then
  printf '%s\n' "$DISPATCH_OUTPUT"
  RUN_ID=$(printf '%s\n' "$DISPATCH_OUTPUT" | \
    sed -nE 's#.*https://github.com/[^[:space:]]+/actions/runs/([0-9]+).*#\1#p' | head -n 1)
  if [[ "$RUN_ID" =~ ^[0-9]+$ ]]; then
    printf 'ID da nova execucao: %s\n' "$RUN_ID"
  else
    printf 'Nao foi possivel extrair o ID. Copie o numero no fim do link acima.\n' >&2
  fi
else
  printf 'Nao foi possivel disparar o workflow: %s\n' "$DISPATCH_OUTPUT" >&2
fi
```

Use `RUN_ID` from this **new** run:

```bash
if [[ "$RUN_ID" =~ ^[0-9]+$ ]]; then
  if gh run watch "$RUN_ID" --repo "$GITHUB_REPOSITORY" --exit-status; then
    printf 'Execucao concluida com sucesso.\n'
  else
    printf 'Execucao falhou. Confira o log do run %s.\n' "$RUN_ID" >&2
  fi
else
  printf 'Defina RUN_ID com o numero da execucao recem-criada.\n' >&2
fi
```

To reuse the same workflow in another workspace or with another versioned notebook in the repository:

gh workflow run oci-aidp-rpst.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" \
-f workspace_key=WORKSPACE_KEY \
-f notebook_file=notebooks/other.ipynb \
-f destination_path=Shared/other.ipynb

Empty `workspace_key` uses variable `AIDP_WORKSPACE_KEY`; empty `notebook_file` uses `notebooks/hello.ipynb`; Empty `destination_path` generates a unique name for each attempt. An explicit destination can replace an existing notebook with the same path: choose a new name for the test. The source file must be a valid `.ipynb` within the repository. `discovery_only=true` only queries the AIDP and does not send a file. The OCI scope and authentication parameters remain configured in the lab and repository variables.

The workflow:

1. install a fixed release of the official AIDP CLI;
2. exchange OIDC for RPST;
3. publishes only secure paths for temporary token, key and profile;
4. consults the AIDP and registers the main federate in the Audit;
5. in normal mode, send a minimal notebook as object `NOTEBOOK` and confirm its existence with the AIDP CLI, using the same RPST.

The success of the workflow proves that the federated identity was able to write and query the file in the AIDP workspace. Running the notebook cells is a separate operation and is not part of this lab.

The AIDP_CLI_RELEASE_TAG variable allows you to select a release; the default is v1.0.0. Check checksums, signature or provenance of official artifacts before adopting another release into production.

If the call returns 403, the RPST has been issued, but the federated identity has not yet received sufficient authorization in the AIDP instance's IAM or RBAC.

## Reuse authentication

The exchange step exposes only these outputs: oci_config_file, oci_config_profile, oci_security_token_file, oci_private_key_file, oci_region and oci_aidp_id. Pass OCI_CONFIG_FILE to another step and use the RPST profile. Never print or send the contents of temporary files.

The RPST is valid for 20 minutes. Generate another one on each job or if execution exceeds this period.

## Clean up

Use the same folder as `apply`, with `.state/` and `.generated/` preserved. Remove each notebook created in the test using the path shown in message `Notebook confirmado no AIDP`, omitting the prefix `/Workspace/`. Repeat for each file. The example below uses a fictitious path:

```bash
bash scripts/workspace-access.sh delete-notebook 'Shared/oidc-rpst-lab-123456789-1.ipynb'
```

Review the role, parent, and workspace that will be affected. The script revokes only `USER` from the exclusive role of this lab, removes the federated member and deletes this role. After each operation, it saves the progress in `.state/` to allow you to resume cleaning. If the role was created by the previous manual procedure, `cleanup-plan` checks the role, member and grant in the API before allowing `cleanup-apply` to adopt this state.

```bash
bash scripts/workspace-access.sh cleanup-plan
bash scripts/workspace-access.sh cleanup-apply
```

Finally, remove the OCI integration and variables/secrets from GitHub:

```bash
bash scripts/cleanup.sh plan
bash scripts/cleanup.sh apply
```

When the lab creates a dedicated policy, cleaning removes it. When you reuse an existing policy, you only remove the statement from the lab. The AIDP instance, workspace, cluster, compartment, domain, and repository are preserved. If any call fails, consult the resource before repeating the step; do not delete `.state/` to try again.

## Start over in the same test repository

Complete the above cleanup before recreating the integration. Preserve the previous folder and its `.state/` files as a record; use a fresh, stateless generated local clone. The GitHub repository and versioned files remain available. Just copy `config/lab.env` from the previous folder, then confirm that it still points to the same repository, AIDP and workspace.

```bash
source <(sed 's/\r$//' config/lab.env)
gh repo clone "$GITHUB_REPOSITORY" ../oci-rpst-aidp-restart
cp config/lab.env ../oci-rpst-aidp-restart/config/lab.env
cd ../oci-rpst-aidp-restart
bash scripts/configure.sh check
```

Validate or renew the OCI session as per **Create the integration**. Run `configure.sh plan` and `apply` on the new clone. The previous cleanup disabled the workflow; enable it again with `gh workflow enable oci-aidp-rpst.yml --repo "$GITHUB_REPOSITORY"`. Then follow **Authorize federated identity in workspace**: first the `discovery_only=true` run, then `workspace-access.sh plan` and `apply`, and finally the full run that sends the notebook. Keep both run IDs to check Audit and cleanup.

## References

- Temporary session in OCI CLI: https://docs.oracle.com/en-us/iaas/Content/API/SDKDocs/clitoken.htm
- JWT for RPST: https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/token_exchange_grant_type_workload_id-federation.htm
- AIDP SDK and CLI: https://docs.oracle.com/en/cloud/paas/ai-data-platform/aiwap/sdkandcli.html
- AIDP CLI: https://github.com/oracle/aidataplatform-sdk/tree/main#cli
