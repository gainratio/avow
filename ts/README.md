# Avow for TypeScript

Avow signs a JSON record and gives you a receipt. Anyone with your public key can check the
receipt on their own machine, offline, and see that the record is exactly what you signed.

This folder is version `0.6.0`, which needs Node.js 22.22.2 or newer. npm still has `0.5.3`, which
needs Node.js 22.13. The malformed-receipt check below starts with `0.6.0`.

If you used the older `@edgeproc/avow` package, change your import to `@gainratio/avow`; the old
name gets no new versions. Receipts made by `0.4.x` and older still check out.

## Usage

```ts
import {
  generateSeedHex,
  publicKeyHex,
  signPayload,
  verifySignature,
} from "@gainratio/avow";

const signingSeed = generateSeedHex();
const pinnedPublicKey = await publicKeyHex(signingSeed);
const receipt = await signPayload({ artifact: "sha256:abc" }, signingSeed);
await verifySignature(receipt, pinnedPublicKey);
```

The example derives the public key before the receipt exists. In a real verifier,
obtain `pinnedPublicKey` independently through a trusted configuration or distribution
channel—never from `receipt.public_key`. Every emitted receipt has schema
`avow.receipt/v1`. Receipts sealed by `@edgeproc/avow` `0.4.x` and older have no
`schema` key and still verify; a `schema` that is present must be exactly
`avow.receipt/v1`.

Verification proves that the payload is unchanged and was signed by the caller-pinned
key. It does not prove correctness, freshness, wall-clock time, or the honesty of the
signer. Whoever holds the signing seed can sign a different version of the same record
later, and that receipt verifies too.

From `0.6.0`, verification also fails closed and coded on a malformed envelope. A receipt that is not
an object, or whose `payload_hash`, `public_key`, or `signature` is not a string, raises
the base `AvowError` with code `avow.error` instead of leaking a `TypeError`. The
`@gainratio/receipt-ui` components render that path as _Not verified_.

Not a replay defence: a valid receipt verifies identically every time it is presented.
Callers needing replay protection sign their own nonce, audience, and expiry claims
into the payload and check them after `verifySignature`; the repository's
`docs/OPERATIONS.md` ("Replay protection is caller-owned") has the recipe.

The signing seed is unencrypted hex held by the caller. This package never reads key
files, so seed storage is the integrating application's responsibility; there is no
KMS/HSM seam. The Python package's file-mode check (`avow.key_permissions_insecure`,
raised by `load_signing_key` for a group- or other-accessible key file) has no
TypeScript counterpart because no TypeScript API loads a key from disk.
