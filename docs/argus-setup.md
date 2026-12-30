# Argus for the public Python SDK

The workflow checks out the trusted SDK base and the private engine at immutable commit `19333d1f9176967d831d99f1ec9e264842db210f`, then invokes the engine locally. It never checks out or executes PR source. PR files are fetched as Git objects by the engine. No engine code is published in this repository.

## One-time setup

Configure the repository Actions secret `ARGUS_ENGINE_READ_TOKEN` using a fine-grained token restricted to `pdxlab/argus-engine`, Contents: Read-only. The built-in SDK GITHUB_TOKEN cannot read the private engine. Do not use a broad personal token. Set an expiry and rotate before expiry.

Existing variables `AZURE_CLIENT_ID_ARGUS`, `AZURE_TENANT_ID`, and `AZURE_SUBSCRIPTION_ID_QA` and the SDK main/pull-request federated identity subjects are retained. Azure model authentication uses OIDC, not a model API key.

After merging this workflow to main and configuring the secret:

```sh
gh workflow run argus.yml --repo pdxlab/trustmodel-python-sdk --ref main -f pr=81 -f force=true
```

Opening/reopening a non-draft same-repository PR or commenting `@argus` (write permission required) also runs reviews. Pushes alone do not rerun reviews. Forks are excluded. The no-review guard fails if no fresh bot review was posted. Argus cannot merge and is configured not to approve.

A green workflow means the engine completed and posted a review; inspect its verdict and exact commit before treating a PR as ready. Code-owner approval is still required.
