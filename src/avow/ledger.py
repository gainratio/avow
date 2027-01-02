"""Hash-chained receipt ledger (JSONL) of signed entries, subject-agnostic.

Each line is one ``LedgerEntry``: a ``SignedReceipt`` of some subject ``S``, plus the
two fields that make the log a *log* — its sequence number and the hash of the entry
before it. Writes are ``O_APPEND`` under a lock, so appending never rewrites history, and
an append that fails takes out only what it wrote itself.

Two independent checks, because they answer two different questions:

* **Per entry** — ``verify_integrity`` re-derives each payload's hash AND verifies its
  Ed25519 signature against a pinned public key. This answers "is this line genuine?"
  with the signer's *public* key alone, never the secret seed. A hash-only check would
  be fooled by an adversary who edits a payload and recomputes its (public) content
  hash; the detached signature is the thing they cannot forge. ``append`` makes this
  check before it writes, because nothing takes a finished entry out again.
* **Across entries** — the chain walk. Every entry's ``prev_hash`` must equal the hash
  of the entry before it and its ``seq`` must equal its position, so deleting,
  reordering, reinserting an encoded line or splicing in a foreign entry breaks a link.
  This answers
  "are these the lines, in this order?", which no per-line signature ever can: a
  signature binds an entry to a signer, never to a ledger or to a position in one.

A chain alone still cannot stop **truncation** — drop the last N lines and what remains
is a perfectly self-consistent chain, as is an empty file. So the chain ends at a head
(``LedgerHead``: how many entries, and the hash of the last) that the caller pins
**out-of-band**, exactly as ``expected_public_key`` is pinned. ``append`` returns the
new head; ``verify_integrity`` requires the pinned one and rejects any ledger that does
not end exactly there. The honest limit: this moves the trust requirement from N lines
to 32 bytes, it does not remove it. Those 32 bytes must live somewhere the ledger's
writer cannot reach — another host, a git commit, a printout. A head file sitting
beside the ledger buys nothing against an attacker who can write both.

Reading needs the concrete receipt type to deserialize into (``SignedReceipt[S]``),
so ``read_all`` and verification take it as an argument. Chain-walking needs no such
type: an entry's receipt is carried as JSON, so sequence integrity is checkable by a
party that cannot parse the subjects at all.

Reads fail CLOSED. A ledger that is missing, is not a regular file, cannot be read, or
holds an unparseable line raises a coded error rather than reading as "no entries" —
otherwise a mistyped path would silently report a clean bill of health for a file
nobody ever opened. An existing but empty ledger is a legitimate initial state and
verifies only against the empty head; a ledger truncated to nothing now fails against
the head its operator pinned, which is the case the old zero-entry pass could not see."""

from __future__ import annotations

import math
import os
import stat
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from io import FileIO
from pathlib import Path
from typing import BinaryIO

if sys.platform == "win32":  # pragma: no cover - exercised on Windows
    import msvcrt
else:
    import fcntl

from pydantic import ConfigDict, ValidationError

from avow._atomic import (
    atomic_write_bytes,
    discard_staged,
    stage_bytes,
    sync_directory,
)
from avow._json_text import JsonTextModel
from avow.canonical import JsonValue, content_hash
from avow.envelope import (
    MAX_RECORD_DEPTH,
    SignedReceipt,
    Subject,
    is_deeper_than,
    payload_digest,
)
from avow.errors import (
    LedgerConfigurationInvalid,
    LedgerEntryMalformed,
    LedgerHeadUnreadable,
    LedgerHeadWriteFailed,
    LedgerIntegrityError,
    LedgerLimitExceeded,
    LedgerLockTimeout,
    LedgerRecoveryRequired,
    LedgerUnreadable,
    SignatureInvalid,
)
from avow.verify import verify_receipt

# The predecessor of the first entry. No real digest can collide with it, so an entry
# claiming genesis provenance can only ever be at position 0.
GENESIS_HASH = "sha256:" + "0" * 64
DEFAULT_LOCK_TIMEOUT_SECONDS = 5.0
MAX_LEDGER_BYTES = 64 * 1024 * 1024
MAX_LEDGER_ENTRIES = 100_000
MAX_LEDGER_LINE_BYTES = 64 * 1024
_LOCK_POLL_SECONDS = 0.01


class LedgerHead(JsonTextModel):
    """Where the chain ends: how many entries the ledger holds, and the last one's hash.

    This is the whole out-of-band pin — 32 bytes plus a count, regardless of how long
    the ledger grows. Both fields matter: the hash alone cannot describe an empty
    ledger, and a count alone would be trivial to fake."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    count: int
    head_hash: str


EMPTY_HEAD = LedgerHead(count=0, head_hash=GENESIS_HASH)
"""The head of a ledger nobody has written to yet — a legitimate state to pin."""


class LedgerEntry(JsonTextModel):
    """One ledger line: its position, its predecessor's hash, and the receipt itself.

    The receipt is held as JSON rather than a parsed subject so the chain can be walked
    without knowing what any face's subject looks like; ``verify_integrity`` parses it
    into the caller's concrete receipt type when it comes time to check signatures."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seq: int
    prev_hash: str
    receipt: JsonValue


def entry_hash(entry: LedgerEntry) -> str:
    """The chain link: a hash binding this entry's position, its predecessor AND its
    whole receipt — signature included. Changing any of the three breaks the next link."""
    return content_hash(entry.model_dump(mode="json"))


def _head_after(last: LedgerEntry | None) -> LedgerHead:
    """The head of a ledger whose last line is ``last``, or of one without a line."""
    if last is None:
        return EMPTY_HEAD
    return LedgerHead(count=last.seq + 1, head_hash=entry_hash(last))


def _link_onto[S: Subject](head: LedgerHead, receipt: SignedReceipt[S]) -> LedgerEntry:
    """Build the entry that extends a chain ending at ``head``."""
    return LedgerEntry(
        seq=head.count,
        prev_hash=head.head_hash,
        receipt=receipt.model_dump(mode="json"),
    )


def _parse_entry(line: str) -> LedgerEntry:
    """Parse one ledger line, reporting a coded cause instead of a parse traceback."""
    try:
        return LedgerEntry.model_validate_json(line)
    except ValidationError as exc:
        raise LedgerEntryMalformed(f"ledger entry is not a valid chained entry: {exc}") from exc


def _require_ledger_size(size: int) -> None:
    """Fail before reading or appending beyond the supported memory boundary."""
    if size > MAX_LEDGER_BYTES:
        raise LedgerLimitExceeded(f"ledger exceeds {MAX_LEDGER_BYTES} bytes")


def _last_content(tail: bytes) -> bytes:
    """Return bytes before one canonical LF, rejecting a partial final line."""
    if not tail.endswith(b"\n"):
        raise LedgerEntryMalformed("ledger final line is incomplete")
    return tail[:-1]


def _require_complete_tail(tail: bytes, *, truncated: bool) -> None:
    """Reject a tail whose final line began before the bounded read."""
    content = tail[:-1] if tail.endswith(b"\n") else tail
    if truncated and b"\n" not in content:
        raise LedgerLimitExceeded(f"ledger line exceeds {MAX_LEDGER_LINE_BYTES} bytes")


def _decode_entry_line(line: bytes) -> str:
    """Decode one canonical, size-bounded JSONL content segment."""
    if len(line) + 1 > MAX_LEDGER_LINE_BYTES:
        raise LedgerLimitExceeded(f"ledger line exceeds {MAX_LEDGER_LINE_BYTES} bytes")
    if not line.strip():
        raise LedgerEntryMalformed("ledger contains a blank line")
    if line.endswith(b"\r"):
        raise LedgerEntryMalformed("ledger lines must use LF endings")
    try:
        return line.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise LedgerEntryMalformed("ledger entry is not valid UTF-8") from exc


def _decode_last_line(tail: bytes, *, truncated: bool) -> str:
    """Decode one bounded tail, refusing an incomplete oversized final line."""
    _require_complete_tail(tail, truncated=truncated)
    content = _last_content(tail)
    return _decode_entry_line(content.rsplit(b"\n", maxsplit=1)[-1])


def _last_line(handle: FileIO) -> str | None:
    """Read only the bounded tail needed to recover the current entry."""
    size = os.fstat(handle.fileno()).st_size
    _require_ledger_size(size)
    if size == 0:
        return None
    length = min(size, MAX_LEDGER_LINE_BYTES + 2)
    handle.seek(size - length)
    return _decode_last_line(handle.read(length), truncated=size > length)


def _last_entry(handle: FileIO) -> LedgerEntry | None:
    """Recover the untrusted last entry in O(one bounded line)."""
    line = _last_line(handle)
    return None if line is None else _parse_entry(line)


def _try_lock(descriptor: int) -> None:
    """Take the exclusive lock non-blocking, or raise OSError if it is held.

    POSIX uses ``flock``. Windows has no ``fcntl``; ``msvcrt.locking`` locks a
    byte range, so both paths lock byte 0 of the ledger file (a fixed byte, not
    the append position) to keep the same mutual-exclusion contract.
    """
    if sys.platform == "win32":  # pragma: no cover - exercised on Windows
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(descriptor: int) -> None:
    """Release the lock taken by :func:`_try_lock`."""
    if sys.platform == "win32":  # pragma: no cover - exercised on Windows
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(descriptor, fcntl.LOCK_UN)


def _is_lock_conflict(exc: OSError) -> bool:
    """Return whether ``exc`` means another process holds the lock."""
    if isinstance(exc, BlockingIOError):
        return True
    # Windows reports a held byte-range lock as EACCES (13); EDEADLK is 36.
    return sys.platform == "win32" and exc.errno in (13, 36)


def _acquire_lock(descriptor: int, timeout_seconds: float) -> None:
    """Take the ledger lock or fail with a stable code at the bounded deadline."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            _try_lock(descriptor)
            return
        except OSError as exc:
            if not _is_lock_conflict(exc):
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                message = f"ledger lock not acquired within {timeout_seconds:.3f} seconds"
                raise LedgerLockTimeout(message) from exc
            time.sleep(min(_LOCK_POLL_SECONDS, remaining))


def _require_bounded_timeout(timeout_seconds: float) -> None:
    """Reject a deadline that could wait forever or predate the call."""
    if not math.isfinite(timeout_seconds) or timeout_seconds < 0:
        message = "ledger lock timeout must be one finite, non-negative number"
        raise LedgerConfigurationInvalid(message)


@contextmanager
def _locked_ledger(path: Path, timeout_seconds: float) -> Iterator[FileIO]:
    """Open and lock the ledger file using the protocol shipped before 0.4.1.

    The file has no buffer. One would keep the rest of an entry that did not fit, and write it
    when the file is closed, after the ledger has been cut back."""
    _require_bounded_timeout(timeout_seconds)
    with path.open("a+b", buffering=0) as handle:
        _acquire_lock(handle.fileno(), timeout_seconds)
        try:
            yield handle
        finally:
            _unlock(handle.fileno())


def _prepare_append[S: Subject](
    receipt: SignedReceipt[S], last: LedgerEntry | None, size: int
) -> tuple[bytes, LedgerHead]:
    """Encode the entry after ``last``, and refuse one that would spoil the ledger."""
    entry = _link_onto(_head_after(last), receipt)
    _require_genuine(entry, last)
    encoded = (entry.model_dump_json() + "\n").encode()
    _require_append_limits(size, entry, encoded)
    return encoded, _head_after(entry)


def _require_genuine(entry: LedgerEntry, last: LedgerEntry | None) -> None:
    """Refuse an entry that ``verify_ledger`` would refuse, whichever key it pins.

    It pins one key for the whole ledger. So the first receipt may bring any key, and every
    later one needs the key of the receipt before it."""
    receipt = _entry_receipt(entry, SignedReceipt[JsonValue])
    neighbour = receipt if last is None else _entry_receipt(last, SignedReceipt[JsonValue])
    verify_receipt(receipt, expected_public_key=neighbour.public_key)


def _write_entry(encoded: bytes, handle: FileIO, path: Path) -> None:
    """Append and durably flush one fully prepared entry under the caller's lock."""
    rest = memoryview(encoded)
    while rest:  # a nearly full disk takes only part of it at once
        rest = rest[handle.write(rest) :]
    os.fsync(handle.fileno())
    sync_directory(path.parent)


def _cut_back(handle: FileIO, size: int) -> None:
    """Take out an entry that could not be finished, such as on a full disk.

    Half an entry stops every later command, and so does one that its pin doesn't count. The
    caller holds the lock, so what is cut off is its own."""
    try:
        handle.truncate(size)
        os.fsync(handle.fileno())
    except OSError as exc:
        raise LedgerRecoveryRequired("an unfinished entry could not be taken out") from exc


def _require_append_limits(size: int, entry: LedgerEntry, encoded: bytes) -> None:
    """Reject any append that would cross a declared support ceiling."""
    if entry.seq >= MAX_LEDGER_ENTRIES:
        raise LedgerLimitExceeded(f"ledger exceeds {MAX_LEDGER_ENTRIES} entries")
    # The entry around a receipt is one level more, as the receipt around a record is.
    if is_deeper_than(MAX_RECORD_DEPTH, entry.receipt):
        raise LedgerLimitExceeded(f"receipt is nested more than {MAX_RECORD_DEPTH} levels deep")
    if len(encoded) > MAX_LEDGER_LINE_BYTES:
        raise LedgerLimitExceeded(f"ledger line exceeds {MAX_LEDGER_LINE_BYTES} bytes")
    if size + len(encoded) > MAX_LEDGER_BYTES:
        raise LedgerLimitExceeded(f"ledger exceeds {MAX_LEDGER_BYTES} bytes")


def append[S: Subject](
    receipt: SignedReceipt[S],
    *,
    path: Path,
    lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
) -> LedgerHead:
    """Durably append a genuine receipt under a bounded lock; return the head to pin externally."""
    with _locked_ledger(path, lock_timeout_seconds) as handle:
        size = os.fstat(handle.fileno()).st_size
        encoded, head = _prepare_append(receipt, _last_entry(handle), size)
        try:
            _write_entry(encoded, handle, path)
        except BaseException:
            _cut_back(handle, size)
            raise
        return head


def _regular_file_size(handle: BinaryIO, path: Path) -> int:
    """Validate the opened descriptor and close it on any metadata failure."""
    try:
        metadata = os.fstat(handle.fileno())
    except OSError as exc:
        handle.close()
        raise LedgerUnreadable(f"ledger is not a readable file: {path}") from exc
    if not stat.S_ISREG(metadata.st_mode):
        handle.close()
        raise LedgerUnreadable(f"ledger is not a readable file: {path}")
    return metadata.st_size


def _open_readable_ledger(path: Path) -> tuple[BinaryIO, int]:
    """Open once and validate the actual inode, never a path checked before open."""
    try:
        handle = path.open("rb")
    except OSError as exc:
        raise LedgerUnreadable(f"ledger is not a readable file: {path}") from exc
    return handle, _regular_file_size(handle, path)


def _decode_complete_line(line: bytes) -> str:
    """Decode one complete encoded line with exact terminator accounting."""
    if len(line) > MAX_LEDGER_LINE_BYTES:
        raise LedgerLimitExceeded(f"ledger line exceeds {MAX_LEDGER_LINE_BYTES} bytes")
    if not line.endswith(b"\n"):
        raise LedgerEntryMalformed("ledger final line is incomplete")
    return _decode_entry_line(line[:-1])


def _read_bounded_entries(handle: BinaryIO) -> list[LedgerEntry]:
    """Stream a ledger into its explicitly bounded public tuple."""
    entries: list[LedgerEntry] = []
    total = 0
    while line := handle.readline(MAX_LEDGER_LINE_BYTES + 1):
        total += len(line)
        _require_ledger_size(total)
        entries.append(_parse_entry(_decode_complete_line(line)))
        if len(entries) > MAX_LEDGER_ENTRIES:
            raise LedgerLimitExceeded(f"ledger exceeds {MAX_LEDGER_ENTRIES} entries")
    return entries


def read_entries(path: Path) -> tuple[LedgerEntry, ...]:
    """Read every entry within the documented byte, line, and count ceilings."""
    handle, size = _open_readable_ledger(path)
    try:
        with handle:
            _require_ledger_size(size)
            entries = _read_bounded_entries(handle)
    except OSError as exc:
        raise LedgerUnreadable(f"ledger cannot be read: {path}") from exc
    return tuple(entries)


def _entry_receipt[S: Subject](
    entry: LedgerEntry, receipt_type: type[SignedReceipt[S]]
) -> SignedReceipt[S]:
    """Parse an entry's receipt into the caller's concrete type."""
    try:
        return receipt_type.model_validate(entry.receipt)
    except ValidationError as exc:
        raise LedgerEntryMalformed(f"ledger entry is not a valid receipt: {exc}") from exc


def read_all[S: Subject](
    path: Path, receipt_type: type[SignedReceipt[S]]
) -> tuple[SignedReceipt[S], ...]:
    """Read every receipt from the ledger, failing closed if it cannot be read."""
    return tuple(_entry_receipt(entry, receipt_type) for entry in read_entries(path))


def current_head(path: Path) -> LedgerHead:
    """The head this FILE claims — derived from its own bytes, therefore not evidence.

    Useful for recording the head after a batch of appends, and for modelling the
    strongest attacker: one who rewrites the ledger *and* recomputes a self-consistent
    chain over it. Verification must still reject that, because it is checked against
    the head the operator pinned earlier, not against the file's own arithmetic."""
    entries = read_entries(path)
    return _head_after(entries[-1] if entries else None)


def _require_link(entry: LedgerEntry, position: int, prev_hash: str) -> None:
    """Fail closed unless ``entry`` is the entry that belongs at ``position``."""
    if entry.seq != position:
        raise LedgerIntegrityError(
            f"ledger entry at position {position} claims sequence {entry.seq}"
        )
    if entry.prev_hash != prev_hash:
        raise LedgerIntegrityError(f"ledger entry {position} does not chain to the entry before it")


def _verify_chain(entries: tuple[LedgerEntry, ...], expected_head: LedgerHead) -> None:
    """Walk every link and require the chain to end exactly at its pinned head."""
    prev_hash = GENESIS_HASH
    for position, entry in enumerate(entries):
        _require_link(entry, position, prev_hash)
        prev_hash = entry_hash(entry)
    head = LedgerHead(count=len(entries), head_hash=prev_hash)
    if head != expected_head:
        raise LedgerIntegrityError(
            f"ledger ends at {head.count} entries / {head.head_hash}, "
            f"but the pinned head is {expected_head.count} entries / {expected_head.head_hash}"
        )


def _verify_entry[S: Subject](receipt: SignedReceipt[S], expected_public_key: str) -> None:
    """Fail closed unless the entry's hash matches AND its signature verifies under the
    pinned key. The hash pre-check names the corrupted entry; the signature check is what
    stops an adversary who recomputed the hash from laundering a forged payload through."""
    if payload_digest(receipt.payload) != receipt.payload_hash:
        raise LedgerIntegrityError(f"tampered ledger entry: {receipt.payload_hash}")
    try:
        verify_receipt(receipt, expected_public_key=expected_public_key)
    except SignatureInvalid as exc:
        raise LedgerIntegrityError(f"tampered ledger entry: {receipt.payload_hash}") from exc


def verify_integrity[S: Subject](
    path: Path,
    receipt_type: type[SignedReceipt[S]],
    *,
    expected_public_key: str,
    expected_head: LedgerHead,
) -> tuple[SignedReceipt[S], ...]:
    """Require every signature and link plus both caller-supplied pins."""
    entries = read_entries(path)
    receipts = tuple(_entry_receipt(entry, receipt_type) for entry in entries)
    for receipt in receipts:
        _verify_entry(receipt, expected_public_key)
    _verify_chain(entries, expected_head)
    return receipts


def verify_ledger[S: Subject](
    path: Path,
    receipt_type: type[SignedReceipt[S]],
    *,
    expected_public_key: str,
    expected_head: LedgerHead,
) -> tuple[SignedReceipt[S], ...]:
    """Verify every receipt and chain link against caller-pinned trust anchors."""
    return verify_integrity(
        path,
        receipt_type,
        expected_public_key=expected_public_key,
        expected_head=expected_head,
    )


def _head_bytes(head: LedgerHead) -> bytes:
    """Encode a head the way :func:`read_head` reads it."""
    return (head.model_dump_json() + "\n").encode()


@contextmanager
def _coded_head_failure(path: Path) -> Iterator[None]:
    """Say that the head is what could not be written, not the ledger."""
    try:
        yield
    except OSError as exc:
        raise LedgerHeadWriteFailed(f"could not durably write ledger head: {path}") from exc


def save_head(head: LedgerHead, *, path: Path) -> None:
    """Write a head for the operator to carry out-of-band.

    Writing it *next to the ledger* is a convenience for copying it elsewhere, never a
    control: anyone who can rewrite the ledger can rewrite a file beside it."""
    with _coded_head_failure(path):
        atomic_write_bytes(_head_bytes(head), path=path)


def _same_parent(left: Path, right: Path) -> bool:
    """Ask the filesystem whether two destination directories are one directory."""
    try:
        return left.parent.samefile(right.parent)
    except FileNotFoundError:
        return left.parent.resolve() == right.parent.resolve()


def _probe_absent_names(left: Path, right: Path) -> bool:
    """Ask the destination volume whether its directory rules collapse two names."""
    with tempfile.TemporaryDirectory(prefix=".avow-path-probe-", dir=left.parent) as directory:
        first, second = Path(directory) / left.name, Path(directory) / right.name
        first.touch(exist_ok=False)
        try:
            second.touch(exist_ok=False)
        except FileExistsError:
            return True
    return False


def _unchecked_absent_alias(left: Path, right: Path) -> bool:
    """Resolve absent destinations and ask their actual volume about name equality."""
    if left.exists() or right.exists():
        return False
    if left.resolve() == right.resolve():
        return True
    return _same_parent(left, right) and _probe_absent_names(left, right)


def _absent_paths_alias(left: Path, right: Path) -> bool:
    """Translate an unknowable filesystem identity into one coded failure."""
    try:
        return _unchecked_absent_alias(left, right)
    except OSError as exc:
        raise LedgerConfigurationInvalid("ledger persistence paths could not be resolved") from exc


def _paths_alias(left: Path, right: Path) -> bool:
    """Whether two path spellings name, or would name, the same filesystem entry."""
    try:
        return left.samefile(right)
    except FileNotFoundError:
        return _absent_paths_alias(left, right)
    except OSError as exc:
        raise LedgerConfigurationInvalid("ledger persistence paths could not be resolved") from exc


def require_distinct_paths(paths: tuple[Path, ...]) -> None:
    """Reject filesystem aliases across persistence roles before any write."""
    for index, left in enumerate(paths):
        for right in paths[index + 1 :]:
            if _paths_alias(left, right):
                raise LedgerConfigurationInvalid("persistence roles must use distinct paths")


def _required_pin(path: Path) -> LedgerHead:
    """Read a required pin and translate absence or damage to operator recovery."""
    try:
        return read_head(path)
    except LedgerHeadUnreadable as exc:
        raise LedgerRecoveryRequired("ledger head requires operator recovery") from exc


def _require_current_pin(current: LedgerHead, path: Path) -> None:
    """Refuse to absorb an unacknowledged ledger tail into a later pin."""
    if current == EMPTY_HEAD and not (path.exists() or path.is_symlink()):
        return
    if _required_pin(path) != current:
        raise LedgerRecoveryRequired("ledger head requires operator recovery")


def _is_pinned(head: LedgerHead, path: Path) -> bool:
    """Whether ``head`` is the pin in place. One that can't be read, as on a lost disk, isn't."""
    try:
        return read_head(path) == head
    except LedgerHeadUnreadable:
        return False


def append_and_save_head[S: Subject](
    receipt: SignedReceipt[S],
    *,
    path: Path,
    head_path: Path,
    lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
) -> LedgerHead:
    """Append a genuine receipt and save its pin under one bounded lock, or change neither file."""
    require_distinct_paths((path, head_path))
    with _locked_ledger(path, lock_timeout_seconds) as handle:
        require_distinct_paths((path, head_path))
        return _combined_existing(receipt, handle, path, head_path)


def _take_back(staged: Path, handle: FileIO, size: int) -> None:
    """Delete a pin that was never put in place, and then take out its entry.

    In this order, because a full APFS disk can't shorten the ledger before something is deleted."""
    try:
        discard_staged(staged)
    finally:
        _cut_back(handle, size)


def _commit_with_pin(
    encoded: bytes, head: LedgerHead, handle: FileIO, path: Path, pin: Path
) -> None:
    """Append the entry and rename its pin into place, or change neither file.

    The pin is written out first, so only a crash or a kill right before the rename can part the
    two. If the entry can't be taken out after an error, ``LedgerRecoveryRequired`` says so."""
    size = os.fstat(handle.fileno()).st_size
    staged = stage_bytes(_head_bytes(head), path=pin)
    try:
        _write_entry(encoded, handle, path)
        os.replace(staged, pin)
    except BaseException:
        if not _is_pinned(head, pin):
            _take_back(staged, handle, size)
        raise
    with _coded_head_failure(pin):
        sync_directory(pin.parent)


def _combined_existing[S: Subject](
    receipt: SignedReceipt[S], handle: FileIO, path: Path, pin: Path
) -> LedgerHead:
    """Commit against an existing ledger only after its current pin matches."""
    last = _last_entry(handle)
    _require_current_pin(_head_after(last), pin)
    encoded, head = _prepare_append(receipt, last, os.fstat(handle.fileno()).st_size)
    _commit_with_pin(encoded, head, handle, path, pin)
    return head


def read_head(path: Path) -> LedgerHead:
    """Read a pinned head written by :func:`save_head`, failing closed if unusable.

    A missing or malformed pin means the verifier has nothing to check against, which
    is a failure — never a licence to verify the ledger against itself."""
    try:
        return LedgerHead.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # unreadable, or not UTF-8, not JSON, not a head
        raise LedgerHeadUnreadable(f"pinned ledger head is unusable: {path}") from exc
