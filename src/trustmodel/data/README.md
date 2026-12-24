# AgentCert trust anchor

Offline verification (`trustmodel.agentcert_pki`, TRUS-1575) trusts the
**TrustModel Agent Trust Root** distributed here — AgentCert is a private PKI,
so the root ships with the SDK (the Let's-Encrypt model) rather than living in
OS/browser trust stores.

Drop the production root chain in as **`trustmodel_agentcert_root.pem`**. It is
the `root_ca_pem` output of the CAS provisioning module
(`aurora-gateway/infra/terraform/agentcert-cas`, TRUS-1569):

```bash
terraform -chdir=infra/terraform/agentcert-cas output -raw root_ca_pem \
  > src/trustmodel/data/trustmodel_agentcert_root.pem
```

Until it's present, `verify_certificate(...)` raises `TrustAnchorError` unless a
root is passed explicitly (`root_pem=`) or via `TRUSTMODEL_AGENTCERT_ROOT_PEM`.
