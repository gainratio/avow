# Avow for TypeScript

A Python and TypeScript library that signs a JSON record, such as an approval, so anyone can check offline that it's exactly what you signed.

Signing gives you a receipt, which anyone with your public key can check on their own machine.

This folder is version `0.6.0`, which needs Node.js 22.22.2 or newer. npm still has `0.5.3`, which
needs Node.js 22.13.

If you used the older `@edgeproc/avow` package, change your import to `@gainratio/avow`; the old
name gets no new versions. Receipts made by `0.4.x` and older still check out.

## Usage

This sample needs `0.7.0`. If npm gives you `0.5.3`, drop `parseReceipt` from the import and write
`JSON.parse(text)`.

```ts
import {
  generateSeedHex,
  parseReceipt,
  publicKeyHex,
  signPayload,
  verifySignature,
} from "@gainratio/avow";

// You sign a record and send the receipt as text.
const signingSeed = generateSeedHex();
const pinnedPublicKey = await publicKeyHex(signingSeed);
const signed = await signPayload({ artifact: "sha256:abc" }, signingSeed);
const text = JSON.stringify(signed);

// Whoever gets it uses parseReceipt, because JSON.parse hides a field that appears twice.
const receipt = parseReceipt(text);
await verifySignature(receipt, pinnedPublicKey);
console.log("signed and checked:", receipt.payload);
```

The example derives the public key before the receipt exists. In a real verifier,
obtain `pinnedPublicKey` independently through a trusted configuration or distribution
channel—never from `receipt.public_key`. Every emitted receipt has schema
`avow.receipt/v1`. Receipts sealed by `@edgeproc/avow` `0.4.x` and older have no
`schema` key and still verify; a `schema` that is present must be exactly
`avow.receipt/v1`.

### Read a receipt with `parseReceipt`

A receipt reaches you as text: a file, or the body of a response. Don't read it with `JSON.parse` or
`response.json()`. If a field appears twice, they keep the last copy and drop the first without
telling you. So someone could put a false copy in front of the signed one: a person reads the first,
and `verifySignature` only ever sees the last.

`parseReceipt` refuses such text. It also refuses text that isn't JSON or is nested too deep for
Python to read, and a receipt with a missing, unknown or mistyped field. Each raises `InputInvalid`
with the code `avow.input.invalid`, and the message names the field. Don't use a receipt that was
refused. Ask the sender for a new one.

`avow verify` refuses the same files. It prints the same codes too, except when the record holds
`NaN`, an infinity or broken Unicode: there, one of the two says `avow.input.invalid` and the other
`avow.canonicalization_failed`.

On `0.5.3`, which doesn't have `parseReceipt`, show people `receipt.payload`, the copy that was
checked, never the text you received. `0.5.3` also accepts a receipt with an extra field next to the
payload, and a few weak public keys. See
[known problems](https://github.com/gainratio/avow/blob/main/SECURITY.md#known-problems).

### What a check proves

Verification proves that the payload is unchanged and was signed by the caller-pinned
key. It does not prove correctness, freshness, wall-clock time, or the honesty of the
signer. Whoever holds the signing seed can sign a different version of the same record
later, and that receipt verifies too.

From `0.7.0` on, `verifySignature` takes exactly one receipt. Anything else raises `InputInvalid`:
`null`, a missing or mistyped field, or a field that a receipt doesn't have. The signature covers only
`payload`, so anyone could have added a field next to it. If you keep your own data with a receipt,
such as a database id, pass only the receipt. The `@gainratio/receipt-ui` components show a receipt
that was refused as _Not verified_.

Not a replay defence: a valid receipt verifies identically every time it is presented.
Callers needing replay protection sign their own nonce, audience, and expiry claims
into the payload and check them after `verifySignature`; the repository's
`docs/OPERATIONS.md` ("Replay protection is caller-owned") has the recipe.

The signing seed is unencrypted hex held by the caller. This package never reads key
files, so seed storage is the integrating application's responsibility; there is no
KMS/HSM seam. The Python package's file-mode check (`avow.key_permissions_insecure`,
raised by `load_signing_key` for a group- or other-accessible key file) has no
TypeScript counterpart because no TypeScript API loads a key from disk.
