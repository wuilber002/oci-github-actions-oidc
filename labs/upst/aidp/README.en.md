# GitHub Lab OIDC → OCI UPST → AIDP

[Read this file in Portuguese](README.md)

This lab runs a GitHub Actions workflow on a GitHub-hosted runner. The job requests a JWT OIDC, exchanges it for a **User Principal Session Token (UPST)** that represents an Identity Domain service user, and sends a `.ipynb` notebook to an Oracle AI Data Platform (AIDP) workspace. The RSA key used to bind UPST and sign OCI calls exists only in process memory.

The OAuth application uses persistent `client_id` and **`client_secret`**; the secret is in GitHub Actions Secrets. The service user is also persistent until cleanup. The goal is to demonstrate access to AIDP with an identity that can be granted `USER` permissions in the workspace, not to eliminate all permanent credentials.

## Prerequisites

- Bash on Linux/WSL, Python 3.10+, Git, `jq`, `rg`, OCI CLI and GitHub CLI (`gh`).
- Testing GitHub repository managed by you.
- Administrative OCI CLI profile with access to Identity Domain, IAM and administrator permission in the AIDP workspace.
- Existing AIDP instance and workspace; the laboratory does not create them.
- Permission to create an IAM policy in the AIDP compartment or authorization to add a statement to an existing policy **in the same compartment**.
- An Identity Propagation Trust for `https://token.actions.githubusercontent.com` **cannot coexist in the same domain** with another lab trust; run the labs in sequence or use another domain.

## 1. Prepare a copy of the lab

In the root of this catalog, just copy the lab folder to a new folder:

```bash
mkdir ../oci-aidp-upst-lab
cp -a labs/upst/aidp/. ../oci-aidp-upst-lab/
cd ../oci-aidp-upst-lab
cp config/lab.env.example config/lab.env
nano config/lab.env
bash scripts/configure.sh check
```

Fill in `GITHUB_REPOSITORY` in the format `dono/repositorio`, `OCI_DOMAIN_URL`, `OCI_COMPARTMENT_OCID`, `OCI_AIDP_ID`, `AIDP_WORKSPACE_KEY`, region and home region of the tenancy. Use unique names for app, trust, user, group, and policy. `config/lab.env` is ignored by Git; do not put password, secret, token or key on it.

If you cannot create another policy, enter `OCI_EXISTING_POLICY_OCID` with an existing policy in the same AIDP compartment. `apply` preserves the current statements and adds only the lab statement; cleanup only removes this statement. Use this option only with authorization to change the shared policy.

The example uses `sa-saopaulo-1`. If the AIDP is in another region, change `OCI_REGION` and check the home region in `OCI_IAM_REGION`:

```bash
oci --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH" \
  iam region-subscription list --region "$OCI_REGION" --all
```

Authenticate `gh` and OCI CLI with the correct accounts. If you use an interactive OCI CLI session, you can reuse an already validated profile. The configuration script only removes the conflicting `OCI_CLI_*` variables from the administrative subprocess; does not change your session.

```bash
source <(sed 's/\r$//' config/lab.env)
gh auth status
oci session validate --profile "$OCI_ADMIN_PROFILE" --auth "$OCI_ADMIN_AUTH"
```

## 2. Prepare the test repository

If you haven't created the repository yet, publish a copy of the lab:

```bash
git init --initial-branch "$GITHUB_BRANCH"
git check-ignore config/lab.env
git add README.md README.en.md .gitignore .gitattributes .github config scripts notebooks requirements.txt
git commit -m "Add AIDP UPST laboratory"
gh repo create "$GITHUB_REPOSITORY" --private --source=. --remote=origin --push
```

If the repository already exists, use a clean copy of it:

```bash
LAB_SOURCE_DIR="$PWD"
gh repo clone "$GITHUB_REPOSITORY" ../oci-aidp-upst-existing
bash "$LAB_SOURCE_DIR/scripts/copy-to-repo.sh" ../oci-aidp-upst-existing
cd ../oci-aidp-upst-existing
cp config/lab.env.example config/lab.env
nano config/lab.env
source <(sed 's/\r$//' config/lab.env)
if ! git rev-parse --verify HEAD >/dev/null 2>&1; then
  git symbolic-ref HEAD "refs/heads/$GITHUB_BRANCH"
fi
git add .github config scripts notebooks requirements.txt .gitignore .gitattributes OCI-AIDP-UPST-LAB.md OCI-AIDP-UPST-LAB.en.md
git diff --cached --stat
git commit -m "Add AIDP UPST laboratory"
git push -u origin "$GITHUB_BRANCH"
```

The helper does not overwrite existing files. In a repository with its own README, the lab procedure is copied as `OCI-AIDP-UPST-LAB.md`. Keep workflow files and scripts in the root of the test repository. Confirm `GITHUB_BRANCH` after clone.

Enable the default OIDC subject with immutable IDs **in the test repository** now that it exists:

```bash
source <(sed 's/\r$//' config/lab.env)
gh api --method PUT "repos/$GITHUB_REPOSITORY/actions/oidc/customization/sub" \
  --input - <<< '{"use_default":true,"use_immutable_subject":true}'
```

## 3. Review and deploy

```bash
bash scripts/configure.sh plan
cat .generated/app.json .generated/user.json .generated/trust.json
cat .generated/group.json .generated/policy.json
bash scripts/configure.sh apply
```

`plan` queries and generates local files for review. `apply` creates the OAuth application, service user, and group; disables the login to the Console and the issuance of API keys, auth tokens, customer secret keys, database credentials, OAuth2 and SMTP for this user; creates an IAM policy `use ai-data-platforms` in the AIDP compartment or adds a statement equivalent to the informed policy; creates the trust that binds GitHub's immutable subject to the user; grants `USER` to the user's **OCID** in the workspace; and registers variables `AIDP_UPST_*` and the secret `AIDP_UPST_CLIENT_SECRET` in the test repository. The script records IDs in `.state/resources.json` to resume a failure and clean up afterwards. Preserve `.state` and `.generated`.

The user is created in Identity Domain with `serviceUser=true`, not as a regular personal account. The IAM policy grants the lab group the verb `use` for **all AIDPs in the indicated compartment**; AIDP permission `USER` is only granted to the configured workspace. To also isolate the scope of the IAM policy, use a compartment dedicated to the lab. The OAuth app continues to have a persistent `client_secret` in GitHub Actions Secrets.

The operator must have permission to update the workspace's RBAC. If the grant fails, see the step reported in the error, adjust the administrative permission and repeat `apply` without deleting the state.

## 4. Validate on GitHub

```bash
source <(sed 's/\r$//' config/lab.env)
gh workflow run oci-aidp-upst.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH"
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-aidp-upst.yml --limit 5
RUN_ID=COLE_O_ID_DA_EXECUCAO
gh run watch "$RUN_ID" --repo "$GITHUB_REPOSITORY" --exit-status
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log |
  rg 'OIDC do GitHub obtido|Troca JWT por UPST concluida|Usuario de servico representado|ListAiDataPlatformWorkspaces retornou|Notebook confirmado'
```

Expected result: immutable OIDC subject confirmed; UPST issued to the service user's OCID; AIDP listing with HTTP 200; notebook confirmed in workspace. AIDP validates the OCI request signed with the UPST and the ephemeral private key. The example notebook is sent to the **root** of the workspace, where permission `USER` documents file creation. The upload remains in AIDP until you manually clean the test data.

For another versioned notebook or other authorized workspace:

```bash
gh workflow run oci-aidp-upst.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" \
  -f workspace_key=CHAVE_DO_WORKSPACE \
  -f notebook_file=notebooks/outro.ipynb \
  -f destination_path=outro.ipynb
```

`apply` grants `USER` only to `config/lab.env`'s workspace. To test another workspace, an administrator must grant the same permission to the service user in that workspace and then revoke it. A subfolder destination may also require additional permission on the folder.

To examine a fault without printing tokens:

```bash
gh run view "$RUN_ID" --repo "$GITHUB_REPOSITORY" --log-failed
```

## 5. Test rejections

After the positive test, perform two expected rejections:

```bash
gh workflow run oci-aidp-upst.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" \
  -f test_case=wrong-audience
gh workflow run oci-aidp-upst.yml --repo "$GITHUB_REPOSITORY" --ref "$GITHUB_BRANCH" \
  -f test_case=bad-secret
gh run list --repo "$GITHUB_REPOSITORY" --workflow oci-aidp-upst.yml --limit 5
```

For each run, run `gh run watch ID --repo "$GITHUB_REPOSITORY" --exit-status`. Each should end in green with `Teste negativo aprovado: Troca de token rejeitado com HTTP ...`. These tests do not change the stored secret or trust.

## 6. Clean

First remove the notebooks created by the test. The default name appears in the log (`Notebook confirmado...`) and is unique to the run. For each default name, with the same administrative profile and `config/lab.env` used in `apply`:

```bash
bash scripts/delete-notebook.sh oidc-upst-lab-RUN_ID-ATTEMPT.ipynb
```

The helper checks the notebook before deleting it and only accepts the lab's default name format. For custom targets or another workspace, use the AIDP interface or [Notebook Delete API](https://docs.oracle.com/en/cloud/paas/ai-data-platform/aiwap/op-aidataplatforms-aidataplatformid-workspaces-workspacekey-notebook-api-contents-contentpath-delete.html) and check the target before deleting.

Then, **in the same local folder where `apply` was executed**:

```bash
bash scripts/cleanup.sh plan
bash scripts/cleanup.sh apply
cat .state/resources.json
```

The cleanup disables the workflow, revokes the service user's `USER` permission in the workspace, deactivates the app, and deletes the dedicated policy, trust, group, user, and app created by the lab. When a shared policy was used, remove only the lab statement and preserve the policy. It also removes the variables and secret `AIDP_UPST_*` from the repository. The AIDP instance, workspace, Identity Domain, compartment, and GitHub repository are preserved. If the cleanup fails, correct the cause and retry cleanup `apply` with the intact state.

Optionally, delete the test GitHub repository after confirming that it contains no other projects. lab does not automatically delete it.

## References

- [Exchange of JWT for UPST and impersonation](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/json_web_token_exchange.htm)
- [AIDP Permissions Template](https://docs.oracle.com/en/cloud/paas/ai-data-platform/aidug/permissions-model.html)
- [API for workspace permissions](https://docs.oracle.com/en/cloud/paas/ai-data-platform/aiwap/op-aidataplatforms-aidataplatformid-workspaces-workspacekey-actions-managepermission-post.html)
