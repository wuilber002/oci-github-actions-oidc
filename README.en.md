# GitHub Actions and OCI Labs with OIDC

[Read this file in Portuguese](README.md)

Five lab scenarios to compare exchanging GitHub's OIDC token for OCI temporary credentials. They all run on runners hosted on GitHub and use the OCI and GitHub CLIs in local configuration.

| Lab | Token received | Identity represented | Validation |
| --- | --- | --- | --- |
| [RPST / Object Storage](labs/rpst/object_storage/README.en.md) | Resource Principal Session Token | Federated workload | List up to 10 objects from a bucket |
| [RPST / AIDP](labs/rpst/aidp/README.en.md) | Resource Principal Session Token | Federated workload | Send and confirm notebook via CLI AIDP |
| [OAuth Access Token](labs/oauth/README.en.md) | OAuth Access Token | Service user by impersonation | Query the test user in the Identity Domain API |
| [UPST / Object Storage](labs/upst/README.en.md) | User Principal Security Token | Service user by impersonation | List up to 10 objects from a bucket |
| [UPST / AIDP](labs/upst/aidp/README.en.md) | User Principal Security Token | Service user by impersonation | Send notebook to a workspace |

**The flows in this repository authenticate the exchange with Client ID and Client Secret.** The Client Secret is persistent and lives in GitHub Actions Secrets. JWTs and tokens received are temporary; RPST and UPST also use a temporary RSA key per run. This does not demonstrate authentication without persistent secret.

Validate each integration by running the workflow and checking the expected result in the laboratory guide. Simulated local tests are not a substitute for verifying token exchange and authorization in the target OCI environment.

## To start

The examples use `sa-saopaulo-1` (São Paulo). Use the region corresponding to the environment's resources. The IAM home region is a separate parameter and must match the tenancy, even when it is different from São Paulo.

```bash
git clone https://github.com/wuilber002/oci-github-actions-oidc.git
cd oci-github-actions-oidc

# Choose a folder from the table above and copy only this lab.
LAB_PATH=labs/rpst/aidp
LAB_DIR=oci-rpst-aidp-lab
mkdir "../$LAB_DIR"
cp -a "$LAB_PATH/." "../$LAB_DIR/"
cd "../$LAB_DIR"
```

Follow the README of the copied folder. It covers new or existing repository, local authentication, deployment, manual workflow execution, expected results, and removal. Each lab is self-sufficient; does not depend on files from other folders. The RPST sublabs share the authentication mechanism, but validate different target services.

Use dedicated test repositories and separate local configurations. The scripts break if there is already another GitHub issuer trust in the same Identity Domain: **run one lab at a time, clean it up before testing the next one, or use separate domains**. They do not automatically remove or change existing trusts.

The catalog of this repository publishes the workflows within each lab. They only start running in your test repository after the `.github/workflows/` folder is copied to its root. You do not need to configure secrets in the public catalog repository.

## Authentication flows

### RPST: workload identity

```mermaid
flowchart LR
    G[GitHub OIDC] --> E[Exchange authenticated with Client ID and Secret]
    E --> R[RPST bound to a temporary RSA key]
    R --> O[Signed OCI request authorized by a claim-based policy]
```

### OAuth: impersonation for Identity Domain APIs

```mermaid
flowchart LR
    G[GitHub OIDC] --> E[Exchange authenticated with Client ID and Secret]
    E --> A[Service user's OAuth Access Token]
    A --> U[Users API with Bearer token and domain permissions]
```

### UPST: impersonation for OCI services

```mermaid
flowchart LR
    G[GitHub OIDC] --> E[Exchange authenticated with Client ID and Secret]
    E --> U[Service user's UPST bound to a temporary RSA key]
    U --> O[Object Storage or AIDP with a signature and group policy]
    O --> A[Additional workspace permission for AIDP]
```

JWT GitHub identifies the execution source. The OAuth application authenticates the person requesting the exchange. The trust validates the sender and conditions of the JWT and defines the target identity. The received token authenticates the next call; permissions continue to be evaluated by the target API. The local administrative session is not sent to workflows.

## Cleaning and updating

Each lab has `scripts/cleanup.sh plan` and `scripts/cleanup.sh apply`, with local state for resuming failures. Cleanup removes the resources created by the integration and their variables/secrets on GitHub, and disables the workflow. Optional deletion of the test repository and legacy OCI resources is separate in the respective guide.

Before updating a deployment, preserve `.state/`, `.generated/`, and `config/lab.env`. Run cleanup on the same copy used to deploy the integration. Do not substitute state files or local parameters for the examples distributed in the catalog.

## Official documentation

- [JWT to RPST](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/token_exchange_grant_type_workload_id-federation.htm)
- [JWT for OAuth Access Token](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/token_exchange_grant_type_oauth.htm)
- [JWT to UPST](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/json_web_token_exchange.htm)
- [Using OAuth in Identity Domain APIs](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/OATOAuthClientWebApp.htm)

## Catalog local check

See [the local test guide](tests/README.en.md) to run regression and mock tests without accessing OCI or GitHub.
