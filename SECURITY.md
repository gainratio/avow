# Security policy

If you think you have found a security problem, please report it privately. Do not put
private keys, real production records, or other secrets in the report.

## Supported versions

The newest release is the supported one. Today that is `0.6.0` of the Python package `avow`
on PyPI, and `0.5.3` of `@gainratio/avow` on npm, where `0.6.0` has not been published yet
(checked 1 January 2027). Python releases `0.1.0` through `0.4.1` are not supported: they
also installed stray `assay/` and `writ/` folders, and they are yanked on PyPI.

## Report a vulnerability

Use GitHub's private vulnerability reporting for this repository when it is available.
Until then, email `harish.seshadri@gmail.com` with:

- the affected operation and version;
- a minimal reproduction using non-sensitive data;
- the security impact; and
- any mitigation you have already tested.

Please allow time to reproduce and assess the report before public disclosure. Security
reports are handled separately from ordinary bug reports.

## Security boundaries

Avow verifies content integrity and a caller-pinned Ed25519 signer. It does not make
payloads confidential, establish that evidence is true, or prevent a valid receipt from
being presented more than once. Private signing keys remain the operator's responsibility.

Whoever holds the private key can sign a different version of the same record later, and a
receipt does not show when it was signed. To notice such a change, someone else must already
hold the earlier receipt or a ledger head that covers it.

Release workflows use short-lived PyPI and npm OIDC identities. They do not accept stored
registry write tokens. Eligibility, tests, dependency and secret scans, artifact builds,
and clean-install checks run before either minimal publishing job can request an OIDC
identity. Each registry is checked independently: an absent release is published, an
identical release with provenance is safely skipped, and any existing mismatch stops the
workflow.
