"""Claim: an append that fails leaves the ledger as it was, so the next one works.

Nothing takes an entry out of a ledger. So one bad receipt, or half a line, used to stop
``avow ledger verify`` for good."""

from __future__ import annotations

import errno
import fcntl
import os
import resource
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from itertools import chain, repeat
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from avow import SignedReceipt, append, generate_signing_key, sign_payload
from avow.canonical import JsonValue
from avow.cli import app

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


@contextmanager
def _room_in_a_file(size: int) -> Iterator[None]:
    """Let the kernel cut a write off at ``size`` bytes and refuse the rest, like a full disk."""
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (size, hard))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))


def test_should_leave_no_half_line_when_the_disk_is_full(recorded: Path) -> None:
    # Given room for only half of the next line
    before = _contents(recorded)
    room = len(before["ledger.jsonl"]) * 3 // 2
    # When the receipt is appended
    with _room_in_a_file(room):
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
    with _room_in_a_file(room), pytest.raises(OSError, match="too large"):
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
