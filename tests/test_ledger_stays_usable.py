"""Claim: an append that fails leaves the ledger as it was, so the next one works.

Nothing takes an entry out of a ledger. So one bad receipt, or half a line, used to stop
``avow ledger verify`` for good."""

from __future__ import annotations

import errno
import fcntl
import os
from collections.abc import Callable
from contextlib import suppress
from itertools import chain, repeat
from pathlib import Path
from unittest.mock import Mock

import pytest
from full_disk import room_in_a_file
from pydantic import BaseModel, ConfigDict
from typer.testing import CliRunner

from avow import (
    SignedReceipt,
    append,
    generate_signing_key,
    load_signing_key,
    public_key_hex,
    sign_payload,
    verify_receipt,
)
from avow.canonical import JsonValue
from avow.cli import app
from avow.errors import PayloadHashMismatch

_RUNNER = CliRunner()
_RECEIPT = Path("receipt.json")
_KEYGEN = ("keygen", "--out", "signing.key")
_SIGN = ("sign", "--payload", "decision.json", "--key", "signing.key", "--out", "receipt.json")
_VERIFY = ("verify", "--receipt", "receipt.json", "--public-key", "signing.key.pub")


def _answer(command: tuple[str, ...]) -> tuple[int, str]:
    result = _RUNNER.invoke(app, command)
    return result.exit_code, (result.stdout + result.stderr).strip()


def _append(ledger: str = "ledger.jsonl", head: str = "ledger.head") -> tuple[int, str]:
    files = ("--receipt", "receipt.json", "--ledger", ledger, "--head", head)
    return _answer(("ledger", "append", *files))


def _verify_ledger() -> tuple[int, str]:
    files = ("--ledger", "ledger.jsonl", "--head", "ledger.head")
    return _answer(("ledger", "verify", *files, "--public-key", "signing.key.pub"))


def _sign(decision: str) -> None:
    Path("decision.json").write_text(decision, encoding="utf-8")
    assert _answer(_SIGN) == (0, "avow.sign.ok")


@pytest.fixture
def recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder where the real commands signed a decision and recorded its receipt."""
    monkeypatch.chdir(tmp_path)
    assert _answer(_KEYGEN) == (0, "avow.keygen.ok")
    _sign('{"approved_by": "dana"}')
    assert _append() == (0, "avow.ledger.append.ok")
    return tmp_path


def _contents(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def _assert_usable() -> None:
    """The ledger still checks out, and it still takes a good receipt."""
    assert _verify_ledger() == (0, "avow.ledger.verify.ok")
    _sign('{"approved_by": "noor"}')
    assert _append() == (0, "avow.ledger.append.ok")
    assert _verify_ledger() == (0, "avow.ledger.verify.ok")


def _changed_approver(receipt: str) -> str:
    return receipt.replace('"dana"', '"mallory"')


def _number_too_large_to_sign(receipt: str) -> str:
    return receipt.replace('"dana"', str(2**60))


def _made_up_signature(receipt: str) -> str:
    before, signature = receipt.split('"signature":"')
    return f'{before}"signature":"{"0" * 128}{signature[128:]}'


def _receipt_from_another_key(_receipt: str) -> str:
    return sign_payload({"approved_by": "dana"}, generate_signing_key()).model_dump_json()


@pytest.mark.parametrize(
    "spoil",
    [
        _changed_approver,
        _number_too_large_to_sign,
        _made_up_signature,
        _receipt_from_another_key,
    ],
)
def test_should_refuse_a_receipt_that_would_spoil_the_ledger(
    recorded: Path, spoil: Callable[[str], str]
) -> None:
    # Given a receipt that `avow verify` refuses
    _RECEIPT.write_text(spoil(_RECEIPT.read_text(encoding="utf-8")), encoding="utf-8")
    refusal = _answer(_VERIFY)
    assert refusal[0] == 2
    before = _contents(recorded)
    # When someone appends it all the same
    answer = _append()
    # Then append refuses it with the same code, and the ledger is as good as it was
    assert answer == refusal
    assert _contents(recorded) == before
    _assert_usable()


def _nested(levels: int) -> str:
    return "[" * levels + "1" + "]" * levels


def test_should_refuse_a_record_that_is_too_deep_for_a_ledger_line(recorded: Path) -> None:
    # Given the deepest record that a ledger line holds, and one that is a level deeper
    _sign(_nested(198))
    assert _append() == (0, "avow.ledger.append.ok")
    _sign(_nested(199))
    assert _answer(_VERIFY) == (0, "avow.verify.ok")
    before = _contents(recorded)
    # When the deeper one is appended
    answer = _append()
    # Then append refuses what nobody could read back, and the ledger is as good as it was
    assert answer == (2, "avow.ledger_limit_exceeded")
    assert _contents(recorded) == before
    _assert_usable()


class _Approval(BaseModel):
    model_config = ConfigDict(frozen=True)
    approved_by: str


class _Payment(_Approval):
    amount: int


def test_should_refuse_a_receipt_that_its_type_writes_down_without_a_signed_field(
    recorded: Path,
) -> None:
    # Given a receipt for a payment that checks out in Python, in a type that has no amount
    key = load_signing_key(Path("signing.key"))
    signed = sign_payload(_Payment(approved_by="dana", amount=500), key)
    receipt = SignedReceipt[_Approval](
        schema=signed.receipt_schema,
        payload=signed.payload,
        payload_hash=signed.payload_hash,
        public_key=signed.public_key,
        signature=signed.signature,
    )
    verify_receipt(receipt, expected_public_key=public_key_hex(key))
    assert "amount" not in receipt.model_dump_json()
    before = _contents(recorded)
    # When it is appended
    with pytest.raises(PayloadHashMismatch):
        append(receipt, path=Path("ledger.jsonl"))
    # Then append refuses the line it would have written, and the ledger is as good as it was
    assert _contents(recorded) == before
    _assert_usable()


def test_should_leave_no_half_line_when_the_disk_is_full(recorded: Path) -> None:
    # Given room for only half of the next line
    before = _contents(recorded)
    room = len(before["ledger.jsonl"]) * 3 // 2
    # When the receipt is appended
    with room_in_a_file(room):
        answer = _append()
    # Then the command fails, and the ledger is as good as it was
    assert answer == (2, "avow.file.error")
    assert _contents(recorded) == before
    _assert_usable()


def _append_in_python() -> None:
    receipt = SignedReceipt[JsonValue].model_validate_json(_RECEIPT.read_bytes())
    append(receipt, path=Path("ledger.jsonl"))


def test_should_leave_no_half_line_when_python_code_appends_on_a_full_disk(recorded: Path) -> None:
    # Given room for only half of the next line
    before = _contents(recorded)
    room = len(before["ledger.jsonl"]) * 3 // 2
    # When Python code appends the receipt, without a head file
    with room_in_a_file(room), pytest.raises(OSError, match="too large"):
        _append_in_python()
    # Then the ledger is as good as it was
    assert _contents(recorded) == before
    _assert_usable()


def test_should_leave_no_entry_when_ctrl_c_stops_python_code_that_appends(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given someone who presses Ctrl-C while the entry is being flushed to the disk
    before = _contents(recorded)
    flush = Mock(side_effect=chain([KeyboardInterrupt], repeat(None)))
    # When Python code appends the receipt, without a head file
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(os, "fsync", flush)
        _append_in_python()
    # Then the ledger is as good as it was
    assert _contents(recorded) == before
    _assert_usable()


def _is_ledger(descriptor: int) -> bool:
    return os.path.samestat(os.fstat(descriptor), Path("ledger.jsonl").stat())


def test_should_make_room_before_it_takes_an_entry_out(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given a full disk that can't even shorten the ledger while the new head takes up room.
    # APFS, the file system of every Mac, is like that
    before = _contents(recorded)
    flush = os.fsync

    def flush_if_there_is_room(descriptor: int) -> None:
        if _is_ledger(descriptor) and list(recorded.glob(".ledger.head.*")):
            raise OSError(errno.ENOSPC, "No space left on device")
        flush(descriptor)

    # When the receipt is appended
    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", flush_if_there_is_room)
        answer = _append()
    # Then the command fails, and the ledger is as good as it was
    assert answer == (2, "avow.file.error")
    assert _contents(recorded) == before
    _assert_usable()


def test_should_take_the_entry_out_even_if_the_temporary_file_cannot_be_deleted(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given a disk that neither renames the new head into place nor deletes it
    before = Path("ledger.jsonl").read_bytes()
    refuse = Mock(side_effect=OSError(errno.EIO, "Input/output error"))
    # When the receipt is appended
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", refuse)
        patch.setattr(os, "unlink", refuse)
        answer = _append()
    # Then the command fails, and the ledger is as good as it was
    assert answer == (2, "avow.file.error")
    assert Path("ledger.jsonl").read_bytes() == before
    _assert_usable()


def test_should_keep_no_entry_when_the_disk_with_the_head_is_pulled_out(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given a head file on a stick, which is pulled out just before the new head is in place
    stick, pulled_out = Path("stick"), Path("pulled out")
    stick.mkdir()
    Path("ledger.head").rename(stick / "ledger.head")
    before = Path("ledger.jsonl").read_bytes()
    rename = os.replace

    def pull_out_and_rename(staged: Path, head: Path) -> None:
        stick.rename(pulled_out)
        rename(staged, head)

    # When the receipt is appended
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", pull_out_and_rename)
        answer = _append(head="stick/ledger.head")
    # Then the command fails, and the ledger still fits the head on the stick
    assert answer == (2, "avow.file.error")
    assert Path("ledger.jsonl").read_bytes() == before
    (pulled_out / "ledger.head").rename("ledger.head")
    _assert_usable()


def test_should_ask_for_recovery_when_the_entry_cannot_be_taken_out(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given a disk that breaks after it has stored the new head, and flushes nothing any more
    flush = Mock(side_effect=chain([None], repeat(OSError(errno.EIO, "Input/output error"))))
    # When the receipt is appended
    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", flush)
        answer = _append()
    # Then the command doesn't claim that the ledger is as it was
    assert answer == (3, "avow.ledger_recovery_required")


def _is_locked() -> bool:
    """Whether another program has to wait before it can append."""
    with Path("ledger.jsonl").open("rb") as other:
        try:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


@pytest.mark.parametrize(
    ("append_one", "flushes"),
    [
        pytest.param(_append, 3, id="new head, entry, shortened ledger"),
        pytest.param(_append_in_python, 2, id="entry, shortened ledger"),
    ],
)
def test_should_let_no_other_program_append_until_the_entry_is_out_again(
    recorded: Path, monkeypatch: pytest.MonkeyPatch, append_one: Callable[[], object], flushes: int
) -> None:
    # Given a disk that refuses to flush the new entry
    locked: list[bool] = []

    def flush(_descriptor: int) -> None:
        locked.append(_is_locked())
        if len(locked) == flushes - 1:
            raise OSError(errno.ENOSPC, "No space left on device")

    # When the receipt is appended
    with monkeypatch.context() as patch, suppress(OSError):
        patch.setattr(os, "fsync", flush)
        append_one()
    # Then the ledger was locked all the time, so nobody else's entry was cut off
    assert locked == [True] * flushes


def test_should_not_add_an_entry_whose_head_cannot_be_written(recorded: Path) -> None:
    # Given a new ledger, and a head file in a folder that doesn't exist yet
    # When the first receipt is appended
    answer = _append("new.jsonl", "missing/new.head")
    # Then the command fails before the ledger grows, and it works once the folder is there
    assert answer == (2, "avow.file.error")
    assert Path("new.jsonl").read_bytes() == b""
    Path("missing").mkdir()
    assert _append("new.jsonl", "missing/new.head") == (0, "avow.ledger.append.ok")


def test_should_change_nothing_on_a_disk_that_cannot_lock_files(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given a disk, such as some network disks, that refuses the lock
    before = _contents(recorded)
    refuse = Mock(side_effect=OSError(errno.ENOLCK, "No locks available"))
    # When the receipt is appended
    with monkeypatch.context() as patch:
        patch.setattr(fcntl, "flock", refuse)
        answer = _append()
    # Then the command fails, and the ledger is as good as it was
    assert answer == (2, "avow.file.error")
    assert _contents(recorded) == before
    _assert_usable()


@pytest.mark.parametrize("earlier", [0, 1, 2], ids=["new head", "entry", "folder"])
def test_should_change_nothing_when_ctrl_c_comes_before_the_new_head_is_in_place(
    recorded: Path, monkeypatch: pytest.MonkeyPatch, earlier: int
) -> None:
    # Given someone who presses Ctrl-C while one of the three is being flushed to the disk
    before = _contents(recorded)
    flush = Mock(side_effect=chain(repeat(None, earlier), [KeyboardInterrupt], repeat(None)))
    # When the receipt is appended
    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", flush)
        _append()
    # Then every file is as it was, and no temporary one is left
    assert _contents(recorded) == before
    _assert_usable()


def test_should_keep_the_entry_when_ctrl_c_comes_right_after_the_new_head(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given someone who presses Ctrl-C while the new head is being renamed into place
    rename = os.replace

    def rename_and_interrupt(staged: Path, head: Path) -> None:
        rename(staged, head)
        raise KeyboardInterrupt

    # When the receipt is appended
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", rename_and_interrupt)
        _append()
    # Then the entry that the new head counts is still there
    _assert_usable()
