# Security policy

If you think you have found a security problem, please report it privately. Do not put
private keys, real production records, or other secrets in the report.

## Supported versions

The newest release is the supported one. Today that is `0.6.0` of the Python package `avow`
on PyPI, and `0.5.3` of `@gainratio/avow` on npm, where `0.6.0` has not been published yet
(checked 1 January 2027). Python releases `0.1.0` through `0.4.1` are not supported: they
also installed stray `assay/` and `writ/` folders, and they are yanked on PyPI.

## Known problems

`0.7.0` fixes these. They are in `0.6.0` and older, and in `0.5.3` and older on npm.

- **A field that appears twice.** Somebody can put a false copy of a field, such as the approver, in
  front of the real one. Avow checks the real one, so the check passes, but a person who opens the
  file sees the false one first. Ledgers, and records that you sign, have the same problem. Until you
  upgrade, read the record that Avow checked, `receipt.payload`, and not the text of the file. To see
  it, run `python3 -m json.tool receipt.json`.
- **A field next to the record (npm only).** The signature covers only `payload`. Somebody can add a
  field beside it, and the check still passes. Until you upgrade, use only `receipt.payload`.
- **A weak public key (npm only).** With a few special keys, such as 64 zeros, a receipt passes
  although nobody signed it. Avow never makes such a key, so this matters only if you accept keys from
  people you don't know. Until you upgrade, check their receipts with `avow verify`, which refuses
  these keys.
- **Your own Pydantic model (Python only).** If you read a receipt as `SignedReceipt[YourModel]`,
  somebody can add a field that your model doesn't know, or remove one that has a default, and the
  check still passes. Until you upgrade, check with `JsonValue`, then build your model from
  `receipt.payload`.
- **A key or signature that its signer changed.** A dishonest signer can make a receipt that one
  language accepts and the other refuses. `0.7.0` refuses it in both.

**Upgrading is not enough if something else reads the file before Avow does,** such as `json.loads`,
`JSON.parse` or a web framework. The false copy is then already gone, and Avow can't see what your own
model changes either. Give Avow the text: `avow verify`,
`SignedReceipt[JsonValue].model_validate_json(text)` in Python, or `parseReceipt(text)` in TypeScript.

If Avow refuses a file, don't use it. Ask the sender for a new one.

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
