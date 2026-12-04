# Local catalog checks

[Read this file in Portuguese](README.md)

Run in the catalog root on Linux/WSL, without OCI/GitHub credentials. Tests use mock services and local temporary Git repositories. They do not create, change or remove resources in the services.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r tests/requirements.txt
python3 -m unittest discover -s tests -v
```

Coverage: RPST/Object Storage regression, temporary AIDP profile, copy to existing repository, deployment/resume/cleanup of labs, JWT GitHub submission, token types, public key corresponding to UPST signer, Users call with Bearer, masking, branch locking and expected rejections. The unexpected return of success on a negative test causes the test to fail.

Tests do not prove actual authorization or availability of roles in an Identity Domain. This validation requires executing the workflows according to the README of each lab. Negative tests must be preceded by a positive run in the same environment.
