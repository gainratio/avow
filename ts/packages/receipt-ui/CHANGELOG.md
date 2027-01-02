# Changelog

`@gainratio/receipt-ui` is versioned separately from the repo's `v*`-tagged
`avow` / `@gainratio/avow` co-releases (see the root `CHANGELOG.md`) and
released from `receipt-ui-vX.Y.Z` tags.

## [Unreleased]

### Fixed

- **"Verified" no longer stays on the screen when the receipt changes.** If your app replaced a
  receipt, the old verdict was drawn once next to the new record, before the check ran. Now it says
  _Verifying…_ until the new receipt has its own verdict. The same goes for a new key or `verify`.

## [0.3.1]

### Changed

- **Peer dependency is now `@gainratio/avow ^0.6.0`** (was `^0.5.2`). The 0.3.1 tarball
  accepts the 0.6.0 receipt contract; legacy receipts sealed by avow `0.4.x` still render
  _Verified_ with avow `0.5.3` or newer.
- **Node floor is 22.22.2.** The package `engines.node` field and CI now require Node
  22.22.2 or newer (was 22.13.0). The jsdom test dependency moved to 31.3.0, which
  declares that floor and resolves undici 8.14.1.
- **Test toolchain upgrades.** Vitest and `@vitest/coverage-v8` move to 5.1.2 and
  TypeScript to 7.1.2 alongside jsdom 31.3.0.

### Fixed

- **Malformed receipts fail closed in the UI.** A null or structurally malformed
  receipt no longer throws out of `ReceiptBadge`, `ReceiptPanel`, or
  `useReceiptVerification`: the pin check now runs inside the guarded path, a receipt
  without a string `public_key` renders as _Not verified_ instead of crashing, and
  `ReceiptPanel` reads its display fields defensively and skips `renderPayload` when
  the receipt has no payload. The still-working legacy-receipt path from avow `0.5.3`
  is unchanged.

## [0.3.0]

### Changed

- **Renamed to `@gainratio/receipt-ui`; old name deprecated.** 0.3.0 is the first
  release under the new name. `@edgeproc/receipt-ui` 0.2.0 and older keep installing.
- **Moved to `hseshadr/avow`.** The package now lives beside the avow kernel it
  renders (`ts/packages/receipt-ui`). 0.1.0 and 0.2.0 were published from
  `hseshadr/assay`, which dropped the package when it split from avow.
- **Peer dependency is now `@gainratio/avow ^0.5.2`** (was `@edgeproc/avow ^0.1.0`). Receipts
  carry `schema: "avow.receipt/v1"`; a receipt without it renders as
  _Not verified_, because avow 0.5 rejects it.

### Fixed

- **Signer pinning is case-insensitive, matching avow.** An uppercase pinned key
  and a lowercase embedded key are the same signer. 0.2.0 compared the strings
  exactly and showed a genuine receipt as _untrusted signer_.

## [0.2.0] - 2026-07-25

### Added

- **Injectable labels (i18n).** Every rendered string can now be overridden via
  an optional `labels` prop (type `ReceiptLabels`) on `StatusPill`,
  `ReceiptBadge` and `ReceiptPanel`: per-verdict `{ text?, icon? }` for the four
  `ReceiptStatus` states, plus the panel's envelope-metadata labels (the
  `receipt` section aria-label, `algorithm`, `signerKey`, `payloadHash`,
  `signature`). The prop is a deep partial merged field-by-field with the
  built-in English defaults, so a consumer that passes nothing renders exactly
  the 0.1.0 strings — no breaking changes. New exported types: `ReceiptLabels`,
  `PanelLabels`, `StatusLabelOverride`.

## [0.1.0] - 2026-07-22

Initial release: `ReceiptBadge`, `ReceiptPanel`, `StatusPill`,
`useReceiptVerification` and `shortenHex` — a fail-closed, four-state receipt
verdict UI over `@edgeproc/avow`.
