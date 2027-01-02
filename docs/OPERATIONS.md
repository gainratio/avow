# Operating Avow

This page is for people running Avow for real: how to share and replace keys, how to keep a
ledger of receipts safe, and what to do when a ledger fails its check. The three things that matter
most:

- Keep the private key private.
- Give people your public key some other way than inside the receipt.
- Keep a copy of the ledger's latest head somewhere the ledger's writer can't change. If a ledger
  command prints `avow.ledger_recovery_required`, `avow.ledger_integrity` or
  `avow.ledger_entry_malformed`, stop adding to the ledger and follow
  [ledger recovery](#ledger-recovery) first.

## Runtime and network boundary

Signing, receipt verification, ledger append, and ledger verification are local file
and cryptographic operations. Avow runtime code opens no socket and calls no remote
service. Installing dependencies may use your package manager's configured network;
that is outside Avow's runtime boundary.

Receipts include the payload in cleartext. The ledger is local JSONL and Avow has no
automatic upload, telemetry, timestamp server, certificate authority, key server, or
background process. Applications remain responsible for access controls, backups,
retention, deletion, and any deliberate export.

We don't test on Windows. Going by the code, `avow verify` should work there. The commands that write
a file (`avow keygen`, `avow sign` and `avow ledger append`) should fail, because they flush the folder
to the disk, and Windows doesn't allow that. Avow also can't tell there whether other users can read
your private key.

## Trust anchors

Receipt verification needs a public key obtained independently of the receipt. Never
treat the receipt's embedded `public_key` as trusted merely because it is present.
Distribute `signing.key.pub` through a channel whose identity your verifier already
trusts.

Ledger verification needs two caller-supplied pins:

- the expected public key, which identifies the permitted signer; and
- the expected `LedgerHead`, which identifies the permitted final count and hash.

The `--head` file written beside a ledger is convenient for copying, but an attacker
who can rewrite both files can truncate both consistently. Store the authoritative
head out of band—for example in a protected release record or a separately controlled
host—and supply that pin during verification.

## Append transaction

`avow ledger append` adds one receipt at a time. It takes a lock, so that two appends can't mix,
and compares the last line of the ledger with the head file. Then it writes the new head to a
temporary file, adds the entry to the ledger, and renames the temporary file to the head file. It
flushes each of them to the disk.

From `0.7.0` on, it checks the receipt before it writes anything. It refuses:

- a receipt that was changed after it was signed, with a code such as `avow.payload_hash_mismatch`;
- a receipt from another key than the last one in the ledger (`avow.signer_mismatch`), because
  `avow ledger verify` checks the whole ledger against one key; and
- a record nested too deep to be read back from a ledger (`avow.ledger_limit_exceeded`).

`0.6.0` and older write such a receipt down, and after that `avow ledger verify` fails for good,
because nothing takes an entry out of a ledger. If that happened to you, keep the old ledger, start a
new one, and append the receipts that still check out.

From `0.7.0` on, an append that can't write everything takes its entry out of the ledger again. On a
full disk, for example, it prints `avow.file.error`, and both files are as they were. Make room and
append the receipt again. If it can't take the entry out either, it exits with `3`. That happens, for
example, if you made the ledger append-only with `chflags uappnd` or `chattr +a`. `0.6.0` and older
always leave the entry, or a part of it, in the ledger, and then no append works any more.
[Ledger recovery](#ledger-recovery) gets you out of both.

Two things `append` can't tell you. It doesn't know which key you trust, so the first receipt in a
ledger may come from any key. And it reads only the last line. If someone changes an older line,
`avow ledger verify` finds it, and `append` doesn't.

A ledger holds at most 100,000 entries and 64 MiB. A line holds at most 64 KiB, and a record nested
at most 198 levels deep, which is one less than elsewhere. An append waits five seconds for the lock;
in Python you can change that. `avow ledger verify` fails if a file is missing or isn't a plain file,
if a line is damaged or incomplete, if a signature or a link is wrong, or if the ledger doesn't end
at the head.

## Ledger recovery

If an append is stopped halfway, by a crash or by `kill` for example, the ledger may no longer fit its
head file. In `0.6.0` and older, a full disk can do that too. Run `avow ledger verify` while nothing
appends, or it may fail on a good ledger. The two commands tell you what happened:

| `avow ledger append` | `avow ledger verify` | What happened |
| --- | --- | --- |
| prints `avow.ledger_recovery_required`, exit `3` | prints `avow.ledger_integrity`, exit `2` | The last entry is whole, but the head file doesn't count it. Or the end of the ledger is missing. |
| prints `avow.ledger_entry_malformed`, exit `2` | prints `avow.ledger_entry_malformed`, exit `2` | Only a part of the last entry is there. |
| prints `avow.ledger_recovery_required`, exit `3` | prints `avow.ledger_head_unreadable`, exit `2` | The head file is missing or damaged. |
| prints `avow.ledger_entry_malformed`, exit `2` | prints `avow.ledger_head_unreadable`, exit `2` | Both: only a part of the last entry is there, and no good head file. |
| prints `avow.ledger_recovery_required`, exit `3` | prints `avow.ledger.verify.ok`, exit `0` | Nothing is damaged. Only a flush to the disk failed. Look at the last line of the ledger before you append the receipt again, because it may be there already. |
| works | fails | This was no crash. Make sure that you have the right public key. If you do, an older line was changed, or [a bad receipt was written down](#append-transaction). |

If an append was stopped and `avow ledger verify` prints `avow.ledger.verify.ok`, nothing is damaged
either. Look at the last line then too.

Avow doesn't repair the first four for you, because it can't know whether you wanted that last entry.
If you still have its receipt, the simplest way is to take the entry out and append the receipt again:

1. Stop everything that appends to this ledger. If the disk is full, make room.
2. Look up `count` in the head file. That many entries were finished. If you also keep the head
   somewhere else, and that one counts more, put it in place of the head file. If the head file is
   missing or damaged, look at the ledger:
   - With only one line, or a part of one, start again: delete the head file if there is one, empty the
     ledger, and append the receipt.
   - With more lines, don't start again. You lost the head file, not the ledger. Put your newest copy of
     the head in its place and go on with step 3. That cuts off everything that was appended after this
     copy.
3. Keep only that many lines. Here the count is 12. The commands check them in a new file first, and
   change your ledger only if they are fine. `damaged.jsonl` is then a copy of the old one:

```bash
head -n 12 ledger.jsonl > mended.jsonl &&
  avow ledger verify --ledger mended.jsonl --head ledger.head --public-key signing.key.pub &&
  cp ledger.jsonl damaged.jsonl &&
  cp mended.jsonl ledger.jsonl &&
  rm mended.jsonl
```

4. If this prints `avow.ledger.verify.ok` and nothing else, append again whatever was cut off. If it
   prints another code and the count was right, one of these lines was changed or is missing, and only
   a backup helps.

If you don't have the receipt any more, or no copy of a lost head file, you can keep a last entry that
is whole. Check it yourself first:

1. Stop everything that appends to this ledger, and keep copies of both files and of your logs.
2. If you still have a head file, make sure that the lines before the last one fit it, with steps 2
   and 3 above on a copy.
3. Find out whether the last entry is really the one you meant to add, and whether your key signed it.
4. Only then save the new head with `save_head` in Python. `avow ledger verify` must now print
   `avow.ledger.verify.ok`. Then replace the copy of the head that you keep somewhere else.

On purpose, no command does this for you. `current_head()` says what the file claims, and that is no
proof. So never pass it to `save_head()` before you have checked the entry. If you can't find out what
happened, leave the ledger as it is and go back to a backup.

An append that was stopped can also leave a temporary file next to the head file, such as
`.ledger.head.933ag5ba`. Once nothing appends any more, you can delete it.

## Stable command boundary

Successful commands write one code to standard output:

| Operation | Code |
| --- | --- |
| key generation | `avow.keygen.ok` |
| sign | `avow.sign.ok` |
| receipt verify | `avow.verify.ok` |
| ledger append | `avow.ledger.append.ok` |
| ledger verify | `avow.ledger.verify.ok` |

Expected failures write one stable code to standard error. They do not echo arguments,
payloads, key bytes, exception messages, tracebacks, or usage text. Parser, validation,
key, file, receipt-schema, canonicalization, signer, signature, payload-hash, ledger
configuration, lock, size, read, parse, integrity, and head-read failures exit `2`.
`avow ledger append` exits with `3` when you have to look at the two files yourself: if they disagree,
if it couldn't take an unfinished entry out again, or if it put the new head in place and then couldn't
flush that to the disk. In `0.6.0` and older, any other failure to write the head file also exits with
`3`, because the entry is already in the ledger by then.

A file in which a field appears twice gets the code for any damage to that kind of file:

| File | Code |
| --- | --- |
| a receipt, or a record to sign | `avow.input.invalid` |
| a ledger line | `avow.ledger_entry_malformed` |
| the head file, in `avow ledger verify` | `avow.ledger_head_unreadable` |
| the head file, in `avow ledger append` | `avow.ledger_recovery_required` |

`0.6.0` and older don't notice it; see [known problems](../SECURITY.md#known-problems). Don't use a
receipt that Avow refuses, whatever the code. Ask the sender for a new one.

Applications should branch on typed `AvowError.code` values in Python/TypeScript and
on the stable command code plus exit status at the process boundary. Do not match
human-readable exception messages.

## The shared JSON boundary

Python and TypeScript share one portable `JsonValue`/I-JSON-compatible domain:

- object values with Unicode-scalar string keys;
- arrays;
- Unicode-scalar string values;
- finite numbers whose integer-valued members stay within ±(2^53−1);
- booleans; and
- `null`.

An object gives each field once. Two names are the same field if they are equal after JSON escapes
are decoded, so `"id"` and `"\u0069d"` are. Names that differ in case or in Unicode form are
different fields.

From `0.7.0` on, a value may sit inside at most 199 lists and objects. Pydantic, which reads
the JSON text in Python, stops at 200, and the receipt around the record is one of them. Both
languages refuse to sign or check a deeper record. `0.6.0` and older can sign one, but Python can't
read its receipt.

Every new receipt carries the envelope schema `avow.receipt/v1`. A receipt with no
`schema` key is the form avow `0.4.x` and older sealed; it still verifies, under the same
hash and signature rules. A `schema` that is present but is not exactly `avow.receipt/v1`
fails first with `avow.receipt_schema_mismatch`, before payload or signer checks.
`schema` is an unsigned label: removing it from a v1 receipt gives exactly the receipt
`0.4.x` would have sealed for the same payload and key, so it changes nothing the
signature covers.

Ed25519 libraries don't all agree on which signatures are valid. From `0.7.0` on, Avow is stricter
than some of them. The public key and the nonce (the first 32 bytes of the signature) must each be a
multiple of the base point, not zero, and written in the one standard form. The signature must then
fit the record. Anything else fails with `avow.signature_invalid`. The keys and signatures that Avow
makes always pass.

White space inside the hex text is refused too. In a signature it gives `avow.signature_invalid`, in
the public key of a receipt `avow.signer_mismatch`, and in a key file `avow.key.invalid`. A line break
at the end of a key file is fine.

Larger exact integers must be strings. NaN, positive/negative infinity, lone surrogate
code points, non-string keys, functions, symbols, accessors, sparse arrays, cyclic
graphs, custom-prototype TypeScript objects, and mutable Pydantic models are outside
the accepted boundary. Avow snapshots accepted caller-owned data before canonicalizing
it, preventing a later caller mutation from changing the receipt.

## Key and data handling

- `keygen` refuses to overwrite either the private key or its `.pub` companion.
- The private key is an unencrypted 32-byte Ed25519 seed. Its only protection is the
  owner-only `0600` mode `keygen` and `save_signing_key` apply; there is no passphrase
  and no KMS/HSM seam yet.
- On POSIX systems `load_signing_key` (and therefore `avow sign`) refuses a key file
  whose mode grants any group or other permission bit, failing closed with
  `avow.key_permissions_insecure` (exit `2` at the command boundary) before the seed is
  used. Restore the mode with `chmod 600`; if another account may have read the seed,
  treat it as compromised and rotate. Non-POSIX platforms have no comparable mode bits,
  so the check is skipped there and access control is the operator's responsibility.
  The TypeScript package never reads key files: it takes the seed as caller-held hex, so
  seed storage there is entirely the integrating application's.
- Keep private-key files outside shared evidence directories.
- A signature is authenticity and integrity, not encryption. Minimize payloads before
  signing; hashes of low-entropy personal data can still be linkable personal data.
- Back up authoritative public keys and ledger heads independently of the ledger.
- Rotation, revocation, signer authorization, retention, and deletion policy belong to
  the integrating application; Avow does not infer them (see [key rotation](#key-rotation)).

## Replay protection is caller-owned

Avow is not a replay defence. A receipt carries no nonce, audience, or expiry that Avow
checks, and a valid receipt verifies identically on every presentation. A caller that
must reject reuse builds that check on top of the envelope:

1. Put the claims inside the payload you sign, so the signature covers them — for
   example `{"nonce": "<128-bit random hex>", "aud": "deploy-gate.prod",
   "exp": "2026-09-23T12:05:00Z", "evidence": {...}}`. Claims kept outside the signed
   payload can be edited freely.
2. Call `verify_signature` (or `verifySignature` in TypeScript) against the pinned key
   first. Only a receipt that verifies has claims worth reading.
3. Then check the claims yourself: `aud` equals this verifier's identity, `exp` is in
   the future by your own trusted clock, and `nonce` is absent from your seen-nonce
   store.
4. Record the nonce in a durable seen-nonce store, atomically with accepting the
   receipt, and keep each entry at least until its `exp` passes so the store can be
   pruned.

Reject the receipt if any step fails. The ledger is not a substitute: its chain detects
a recorded line copied to another position (`avow.ledger_integrity`), but repeated
`append` calls with the same receipt are the caller's to refuse.

## Key rotation

Avow has no rotation or revocation mechanism; this is the recipe it supports:

1. Generate a new pair with `avow keygen --out <new>.key` and distribute
   `<new>.key.pub` through your trusted channel.
2. During the overlap window, pin both public keys: verify each receipt against the new
   key first and, if that fails with `avow.signer_mismatch`, against the old key. Accept
   the receipt only if one of them verifies. Remove the old pin when the window closes.
3. Keep one ledger per signing key. `verify_ledger` pins exactly one expected signer, so
   start a new ledger (and a new out-of-band head pin) for the new key rather than
   appending new-key receipts to the old key's chain. Retain the old ledger, its final
   head, and its public key for as long as its receipts must stay verifiable.
4. Destroy the old private seed once no signer needs it. If rotation is because of
   suspected compromise, remove the old public-key pin immediately instead of waiting
   for the overlap window, and treat receipts it signed after the suspected exposure as
   untrusted.

## Verification limits

Avow proves that the received payload is unchanged and signed by the caller-pinned
key. With a correctly pinned ledger head, it also detects deletion, insertion,
reordering, foreign entries, and truncation of the recorded chain.

It does not protect against the signer. Whoever holds the private key can sign a different
version of the same record later, or rebuild a whole ledger. What stops that from going
unnoticed is a receipt or a ledger head that someone else already has.

It does not prove semantic correctness, completeness, fairness, freshness, wall-clock
time, signer honesty, authorization, confidentiality, or first presentation. A valid
receipt can be replayed forever. Applications needing semantic replay prevention must
keep caller-owned nonce or request-ID state; see
[replay protection is caller-owned](#replay-protection-is-caller-owned).
