# Security policy

## Reporting a vulnerability

Please report security issues privately through GitHub:
**Security → Report a vulnerability** on this repository
(https://github.com/pdxlab/trustmodel-python-sdk/security/advisories/new).

Do not open a public issue or pull request for a suspected vulnerability.

Include the affected version of `trustmodel`, the steps to reproduce,
and the impact you expect. Do not include real API keys, customer data or
other secrets in the report.

## Supported versions

Security fixes are released for the latest published version of
`trustmodel` on PyPI. Upgrade to the latest version to receive them.

## Release integrity

Releases are published only from `v*` tags on `main`, using PyPI trusted
publishing (no stored PyPI token). `release.yml` uploads to TestPyPI and
`publish-production.yml` uploads to PyPI; the `testpypi` and `pypi`
environments each require approval from a second maintainer. From the
release after 3.10.1, each uploaded file carries a PyPI attestation that
names this repository and the workflow that published it.
