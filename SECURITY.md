# Security policy

If you think you have found a security problem, please report it privately. Do not put
private keys, real production records, or other secrets in the report.

## Supported versions

The newest release is the supported one. Today that is `0.6.0` of the Python package `avow`
on PyPI, and `0.5.3` of `@gainratio/avow` on npm, where `0.6.0` has not been published yet
(checked 1 January 2027). Python releases `0.1.0` through `0.4.1` are not supported: they
also installed stray `assay/` and `writ/` folders, and they are yanked on PyPI.

## A field that appears twice

**In `0.6.0` and older, Avow can say "ok" to a file that gives the same field twice.** That covers
every version on PyPI and npm today. The next version refuses such a file.

When a JSON file gives a field twice, most programs keep the last copy and don't mention the
first. Avow did the same. So someone who can change a receipt on its way to you, even without a
key, can put a false copy in front of the real one:

```json
{"payload": {"approved_by": "mallory", "approved_by": "dana"}, "payload_hash": "..."}
```

Avow checks `dana`, the copy that was signed, and prints `avow.verify.ok`. A person who opens the
file may read `mallory`. Signing has the same problem: `avow sign` signs the last copy, which may
not be the one you read.

**You are affected if** a person, or a program that keeps the first copy, reads the file itself. It
can be a receipt that Avow said "ok" to, or a record that someone else wrote and you sign.

**You are not affected if** your program uses the record that Avow hands back, `receipt.payload`.
That is always the copy that was signed. Nobody can sign as you this way. Avow itself never writes a
field twice, so the receipts it made stay valid.

**Until the next version is out,** read what Avow reads instead of the file itself. This prints
only the last copy of each field:

```bash
python3 -m json.tool receipt.json
```

**From the next version on,** the `avow` command refuses such a file; `avow verify` and `avow sign`
print `avow.input.invalid`. In your own code, let Avow read the text. Use
`SignedReceipt[...].model_validate_json(text)` in Python and `parseReceipt(text)` in TypeScript. If
`json.loads`, `JSON.parse` or a web framework reads it first, the false copy is already gone and Avow
can't warn you.

## A weak public key, in TypeScript

**In `@gainratio/avow` `0.5.3` and older, `verifySignature` can say "ok" to a receipt that nobody
signed, if the public key you trust is a weak one.** There are only a few; 64 zeros is one of them.
With such a key the check no longer depends on who signed, so anyone can make a receipt that fits.
The next version refuses these keys.

**You are affected if** your TypeScript code trusts public keys that other people give you. Someone
could give you a weak one, and then anyone can make receipts in that name.

**You are not affected if** the keys you trust were made with Avow or another common tool, because
those never make a weak key. Nor if you check receipts with Python, which has always refused them.

**Until the next version is out,** use the `avow verify` command for a receipt whose key you aren't
sure about.

**From the next version on,** TypeScript refuses a weak key with `avow.signature_invalid`. Both
languages then also refuse a key or signature that its signer changed on purpose, so that some
programs accept it and others don't.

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
