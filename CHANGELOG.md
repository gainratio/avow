# Changelog

All notable standalone Avow changes will be recorded here.

## [Unreleased]

This will be `0.7.0`, on PyPI and on npm.

### Security

[SECURITY.md](SECURITY.md#known-problems) says who is affected and what to do until you upgrade.
Receipts that `0.6.0` could read from a file still verify, unless they are one of the files below.

- **A file that gives the same field twice is refused.** When a JSON file gives a field twice, most
  programs keep the last copy and don't mention the first. Avow did the same. So someone could put a
  false copy in front of a signed one, and `avow verify` still printed `avow.verify.ok`. Now the `avow`
  commands and `SignedReceipt[...].model_validate_json` in Python refuse such a file, however deep the
  field is, and also if one of the two names is written with JSON escapes. `avow verify` and
  `avow sign` print `avow.input.invalid`, as they do for any other file that isn't valid.
  **Upgrading is not enough if your code calls `json.loads` or `JSON.parse` first.** They drop the
  false copy, and the check still passes. Give Avow the text instead: `model_validate_json(text)` in
  Python, `parseReceipt(text)` in TypeScript.
- **Your own Pydantic model can't hide a change to the file (Python).** Pydantic drops fields that a
  model doesn't know, fills in missing ones and converts types. So `SignedReceipt[YourModel]` could
  accept a file with a field added or removed. Now `model_validate_json` refuses it and names the
  field. That includes a receipt that was written without some of its fields, for example with
  `exclude_none=True`; `avow verify` has always refused those. If something else parses the JSON
  first, check it with `JsonValue`, then build your model from `receipt.payload`.
- **TypeScript refuses a weak public key.** With a few special keys (64 zeros is one), the check no
  longer depends on who signed, so anyone can make a receipt that fits. `verifySignature` accepted
  those receipts. Now it refuses them with `avow.signature_invalid`, as Python always has. This
  affects you only if your TypeScript code trusts such a key, and Avow never makes one.
- **TypeScript refuses a field beside the signed record.** The signature covers only `payload`.
  Anyone could add a field next to it, such as an approver, and `verifySignature` still accepted the
  receipt. Now it refuses the receipt, as Python always has, with an `InputInvalid` that names the
  field. If you keep your own data in the same object as a receipt, such as a database id, pass only
  the receipt to `verifySignature`.
- **Both languages refuse a key or signature that its signer changed on purpose.** A dishonest
  signer could make a receipt that TypeScript accepts and Python refuses. Now both refuse it with
  `avow.signature_invalid`. This looks at the key and the signature more closely, so checking a small
  receipt takes about two and a half times as long as before (1 to 3 ms on a busy laptop). In Python
  it needs PyNaCl `1.6.2` or newer, which Avow now asks for; older ones miss some of these keys
  (CVE-2025-69277).
- **Python refuses white space inside a signature or a public key.** It used to skip spaces and line
  breaks there, and TypeScript didn't. A line break at the end of a key file is still fine.

### Added

- **TypeScript: `parseReceipt(text)`.** Use it instead of `JSON.parse` for a receipt that arrives as
  text. It refuses text that isn't JSON, a field that appears twice, and a missing, unknown or
  mistyped field. Each raises the new `InputInvalid`, with the code `avow.input.invalid` and the name
  of the field in the message.

### Fixed

- **`avow ledger append` checks a receipt before it writes it down.** It used to take any receipt,
  also one that was changed after it was signed. After that, `avow ledger verify` failed for good,
  because nothing takes an entry out of a ledger. Now `append` refuses such a receipt and writes
  nothing. In Python, `append` and `append_and_save_head` raise the same errors as `verify_receipt`.
- **A full disk no longer breaks a ledger.** When `avow ledger append` ran out of space, it left the
  new entry, or a part of it, in the ledger. After that, no append worked any more. Now it takes the
  entry out again and prints `avow.file.error`, so you can make room and append the receipt again.
  The same goes for any other failed write, and for Ctrl-C. If it can't take the entry out either, it
  exits with `3`. A crash or a `kill` at the wrong moment can still leave one entry too many.
  [OPERATIONS.md](docs/OPERATIONS.md#ledger-recovery) says how to repair such a ledger, also one from
  an older version.
- **A head file with bytes that aren't text gets the right code.** Both ledger commands printed
  `avow.key.invalid` for it. Now they treat it like any other damaged head file: `append` prints
  `avow.ledger_recovery_required`, and `verify` prints `avow.ledger_head_unreadable`.
- **Avow asks for pydantic `2.11` or newer.** It allowed `2.10`, and with that `avow sign` wrote a
  receipt that `avow verify` refuses with `avow.input.invalid`. If you have such a receipt, rename its
  field `receipt_schema` to `schema`. The signature doesn't cover that name, so it then verifies.

### Changed

- **A ledger takes receipts from one key only.** `avow ledger verify` could never check a ledger with
  two keys in it. Now `append` refuses the second key with `avow.signer_mismatch`. Keep one ledger
  per key.
- **`avow ledger append` exits with `2`, not `3`, if it can't write the head file.** `3` means that you
  have to look at the two files yourself, and now both are as they were. In Python,
  `append_and_save_head` raises the `OSError` itself there, and no longer `LedgerHeadWriteFailed`.
- **One limit for nested records in both languages.** A value may sit inside at most 199 lists and
  objects. Python used to sign a deeper record and then couldn't read its own receipt. TypeScript had
  no limit, so it signed and checked receipts that Python refuses. Now neither signs nor checks a
  deeper record. This affects no receipt that Python could check.
- **TypeScript: `verifySignature` raises `InputInvalid` for a malformed receipt.** In the `0.6.0`
  source it was the base `AvowError`, with the code `avow.error`. That version was never on npm.

## [0.6.0]

This is a minor release under pre-1.0 SemVer: removing a public export and raising the
runtime and test toolchain majors are breaking for consumers, so the version moves from
`0.5.3` to `0.6.0`.

### Changed

- **TypeScript development floor is Node 22.22.2.** `@gainratio/receipt-ui`'s jsdom
  31.3.0 test dependency declares Node `^22.22.2 || ^24.15.0 || >=26.0.0` and resolves
  undici 8.14.1, so the documented floor, both `engines` fields, CI, and the
  release-candidate check now agree on Node 22.22.2.
- **Removed the long-deprecated Python `avow.errors.ReplayMismatch` alias.** Its comment
  said it would be removed in 0.4.0; the alias pointed at `PayloadHashMismatch` and was
  unused. Use `avow.errors.PayloadHashMismatch` (code `avow.payload_hash_mismatch`).
- **Dependency majors moved.** `canonicalize` 3.0.0 -> 5.1.0 (the shared RFC 8785
  vectors still pass byte-for-byte), `@gainratio/receipt-ui`'s `jsdom` 30.1.3 -> 31.3.0,
  Vitest and `@vitest/coverage-v8` 4.1.12 -> 5.1.2, and TypeScript 5.9.3 -> 7.1.2.
  TypeScript 7 replaced the classic JavaScript compiler API, so the package-boundary
  test now parses the flat re-export list directly instead of importing
  `createSourceFile` and the `is*` guards.
- **Python release benchmark budgets run in CI.** A new `benchmark` job runs
  `uv run python -m benchmarks.release` on every push and pull request, enforcing the
  same envelope and ledger latency and RSS budgets as the release candidate instead of
  only at release time.

### Fixed

- **Malformed receipts fail closed in TypeScript.** `verifySignature` now validates the
  receipt envelope before reading its fields, raising a coded `AvowError` instead of a
  raw `TypeError` for a null or structurally malformed receipt. `@gainratio/receipt-ui`
  catches the same path and renders _Not verified_.
- **`import avow` should no longer fail on Windows,** though we haven't tried it there.
  `avow.ledger` imported `fcntl` at module scope, so the whole package (including
  `sign_payload` and `verify_receipt`) raised `ModuleNotFoundError` on that platform. The
  exclusive file lock now uses `msvcrt.locking` on Windows and keeps `flock` on POSIX,
  locking byte 0 of the ledger file on both paths so the protocol and error semantics are
  unchanged. Windows still skips the POSIX `0600` key-file check, as documented in
  `docs/OPERATIONS.md`.

## [0.5.3]

- **fix: receipts sealed by avow `0.4.x` and older verify again, in Python and
  TypeScript.** `0.5.0` made the `schema` field required and refused every receipt
  without it, so every receipt sealed before `0.5.0` (including receipts sealed through
  `@edgeproc/privacy-core` `0.2.x`–`0.3.1`) and every `0.4.x` ledger stopped verifying.
  A receipt with **no** `schema` key is now accepted as the legacy form and checked
  under the same rules it was sealed under: the same payload hash and an Ed25519
  signature over the same RFC 8785 bytes. New receipts still carry
  `schema: "avow.receipt/v1"`. A `schema` that is present but is not exactly
  `avow.receipt/v1` (including `null`, `""`, and unknown versions) is still refused with
  `avow.receipt_schema_mismatch`. Python writes a legacy receipt back without a
  `schema` key, so it round-trips unchanged.
- **Why this is safe:** `schema` has never been covered by the signature. A v1 receipt
  with the label removed is byte-for-byte the receipt `0.4.x` would have sealed for the
  same payload and key, so removing it changes no payload, hash, signer, or signature
  check. Tests pin this against receipts sealed by the released `avow==0.4.1` and
  `@edgeproc/avow@0.4.1` (`testdata/vectors/legacy_receipts.json`).
- **Still refused:** a legacy receipt whose payload is outside the closed JSON domain
  (for example an integer above 2^53−1, which `@edgeproc/avow` `0.4.x` could seal in
  TypeScript). JavaScript and Python read that JSON text as different numbers, so it is
  not one payload in both languages. Python never accepted such receipts.
- **Inverted tests (a stated contract is reversed):** the tests that asserted "a
  receipt without `schema` is rejected" now assert it verifies. They were asserting
  the defect.
- Docs: rewrite the README in plain English: what a receipt is, a CLI walkthrough with real
  output, honest limits, and install steps. Move the technical detail into the new
  `docs/ARCHITECTURE.md`, add `docs/GETTING_STARTED.md` for new developers, and update
  the README contract tests to pin the new section order and ban internal jargon.
- Record that `0.5.0` is released and that `0.1.0` through `0.4.1` are now yanked on PyPI.

## [0.5.2]

- **npm package renamed to `@gainratio/avow`; old name deprecated.** `@edgeproc/avow`
  `0.5.1` and older keep installing (with a deprecation warning once the old name is
  deprecated); new releases ship only as `@gainratio/avow`. Change
  `npm install @edgeproc/avow` to `npm install @gainratio/avow` and update imports.
  No code change. The Python package `avow` moves to `0.5.2` in lockstep, unchanged.

## [0.5.1]

- **fix: typer is no longer a hard dependency (0.5.0 conflicted with edge-proc).** `0.5.0`
  required `typer>=0.16,<0.26` for every install, while `edge-proc` `0.5.0` needs
  `typer>=0.26.8` and `assay-engine[cli]` needs `typer>=0.27`, so no resolver could
  install them together. `pip install avow` is now the library alone (`pydantic`,
  `pynacl`, `rfc8785`); the `avow` command moves to the `cli` extra,
  `pip install "avow[cli]"`, which needs `typer>=0.27.2`. `click` is no longer a
  dependency. Running `avow` without the extra prints
  `avow.cli_extra_missing` and exits 2 instead of a traceback. A new test resolves
  avow beside `edge-proc`, `edgeproc-core`, and `assay-engine` from PyPI on every CI run.
- **Upgrade note:** if you use the command, install `avow[cli]`. The `0.5.0` key-mode rule
  still applies: `avow sign` refuses a signing key that any group or other user can read
  (`avow.key_permissions_insecure`); fix it with `chmod 600 <key>`.
- `@edgeproc/avow` moves to `0.5.1` in lockstep with no TypeScript changes.

## [0.5.0]

The first release built from this repository, and the first clean `avow` wheel.

> **Correction (added in 0.5.3).** The line below saying "No receipt, ledger, or other
> wire format changes" was wrong. `0.5.0` changed the receipt contract and the npm API:
>
> - **Receipts gained a required `schema: "avow.receipt/v1"` field.** Python
>   (`SignedReceipt` parsing, `verify_signature`, `avow verify`) and TypeScript
>   (`verifySignature`) refused any receipt without it, so every receipt and ledger
>   sealed by `0.4.x` or older stopped verifying. Fixed in `0.5.3`.
> - **`@edgeproc/avow` removed `ReplayMismatch`.** It was a deprecated alias of
>   `PayloadHashMismatch` since `0.3.0`. Use `PayloadHashMismatch` (code
>   `avow.payload_hash_mismatch`). Python still had `avow.errors.ReplayMismatch` in 0.5.3;
>   the Unreleased entry removes the alias.
> - **`@edgeproc/avow` removed the metrics exports** (`binaryRates`, `confusionCounts`,
>   `ratesFromCounts`, `DEFAULT_THRESHOLD`, `precisionAtK`, `recallAtK`, `f1AtK`, `mrr`,
>   `binaryJudgments`, `AssayError`, `EmptyRelevantSet`, `InvalidRankingRequest`,
>   `InvalidScoreRequest`, and their types). They are scoring, not signing, and now ship
>   in the scoring package `@gainratio/assay`. Import them from there.
> - **TypeScript payloads are checked against the closed JSON domain** when signing and
>   verifying: integers beyond ±(2^53−1), lone surrogates, accessors, sparse arrays,
>   cycles, and non-plain objects fail with `avow.canonicalization_failed`. Python
>   already refused integers outside that range.

- **Packaging:** the release verifier now refuses any wheel or sdist that installs a
  top-level name other than `avow`, and clean-installs the wheel beside
  `assay-engine` in both orders. Every `avow` release up to `0.4.1` (published from
  the pre-split `hseshadr/assay` repo) shipped top-level `assay/` and `writ/`
  packages that overwrote `assay-engine` and broke `from assay import ScoreResult`.
  This repo has never built those packages; the guard keeps it that way.
- **Upgrade note:** if an older `avow` overwrote or, on uninstall, removed
  `assay-engine`'s files, uninstall and reinstall `assay-engine` after upgrading:
  `pip uninstall assay-engine && pip install assay-engine`.
- **Planned:** once `0.5.0` is verified on PyPI, yank `0.1.0` through `0.4.1` there so
  resolvers stop picking a release that clobbers `assay-engine`.
- Rewrite the README to the portfolio template: a plain-language first screen, a
  runnable 60-second example whose real output is the hero, and a
  `tests/test_readme_contract.py` gate that re-runs that example with network access
  disabled. The Python and npm package descriptions now equal the README tagline.
- Extract the opaque JSON receipt and ledger kernel into the standalone `avow` project.
- Release Python `avow` and npm `@edgeproc/avow` together at `0.5.0`.
- Add exact-commit Python, Node 22, parity, mutation, example, artifact, and security gates.
- Add token-free trusted-publishing workflows that remain inactive until an exact version
  tag is pushed.
- **Security:** `load_signing_key` (and so `avow sign`) now fails closed with the new
  `KeyPermissionsInsecure` error, code `avow.key_permissions_insecure`, when a POSIX key
  file grants any group or other permission bit. Keys written by `keygen` or
  `save_signing_key` are already `0600` and load unchanged; the check is skipped on
  non-POSIX platforms. No receipt, ledger, or other wire format changes.
- Document the boundary plainly: Avow is not a replay defence, and the signing key is an
  unencrypted seed protected only by filesystem permissions with no KMS/HSM seam. Add
  caller-owned replay-protection and key-rotation recipes to `docs/OPERATIONS.md`.
