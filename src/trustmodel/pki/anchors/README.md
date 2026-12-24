# AgentCert trust anchors

AgentCert is a private PKI. Its root is in no browser or OS trust store, so
verifiers trust it the way Let's Encrypt clients first trusted ISRG: the root
ships with the client. `trustmodel.pki.verify_agentcert` loads:

| File | Contents |
|---|---|
| `agentcert-roots.pem` | The TrustModel Agent Trust Root (GCP CAS, HSM-backed) |
| `agentcert-intermediates.pem` | The AgentCert issuing CA(s) the root signed |

Neither file is here yet: the production root hasn't been exported. Until it
is, `verify_agentcert` raises `TrustAnchorError` unless the caller passes
`trust_roots=`.

## Adding or rotating a root

1. Export the PEMs from aurora-gateway's `infra/terraform/agentcert-cas`
   (`terraform output root_ca_pem`, plus the issuing CA's certificate).
2. Compare the root's SHA-256 fingerprint with the one recorded in the root
   key ceremony transcript (aurora-gateway `agentcert/docs/root-key-ceremony.md`).
   Don't bundle a root whose fingerprint you haven't checked out-of-band.
3. Add the PEMs here. To rotate, append the new root and keep the old one
   until every cert it issued has expired.
4. Release the SDK. Rotating a root is an SDK release, not a trust-store update.
