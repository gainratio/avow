"""Claim: the recovery steps in docs/OPERATIONS.md mend a ledger, and never throw a good one away.

Each test damages a ledger, looks up in the document what the two commands print for it, and then
runs the commands of the steps, exactly as the document prints them."""

from __future__ import annotations

import errno
import os
import re
import subprocess
import sys
from itertools import chain, repeat
from pathlib import Path
from unittest.mock import Mock

import pytest
from full_disk import room_in_a_file
from typer.testing import CliRunner

from avow import append_and_save_head, generate_signing_key, save_public_key, sign_payload
from avow.cli import app
from avow.errors import LedgerHeadUnreadable
from avow.ledger import read_head

_DOCUMENT = Path("docs/OPERATIONS.md").read_text(encoding="utf-8")
_STEPS = _DOCUMENT.partition("\n## Ledger recovery\n")[2].partition("\n## ")[0]
_LEDGER, _HEAD = Path("ledger.jsonl"), Path("ledger.head")
_FILES = ("--ledger", str(_LEDGER), "--head", str(_HEAD))
_APPEND = ("ledger", "append", "--receipt", "receipt.json", *_FILES)
_VERIFY = ("ledger", "verify", "--public-key", "signing.key.pub", *_FILES)

type Files = tuple[bytes, bytes | None]


@pytest.fixture
def after(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[Files]:
    """The ledger and its head file after no, one, two and three appends."""
    monkeypatch.chdir(tmp_path)
    key = generate_signing_key()
    save_public_key(key, path=Path("signing.key.pub"))
    receipt = sign_payload({"approved_by": "dana"}, key)
    Path("receipt.json").write_text(receipt.model_dump_json(), encoding="utf-8")
    files: list[Files] = [(b"", None)]
    for _ in range(3):
        append_and_save_head(receipt, path=_LEDGER, head_path=_HEAD)
        files.append((_LEDGER.read_bytes(), _HEAD.read_bytes()))
    return files


def _leave(ledger: bytes, head: bytes | None) -> None:
    _LEDGER.write_bytes(ledger)
    _HEAD.unlink(missing_ok=True)
    if head is not None:
        _HEAD.write_bytes(head)


def _says(command: tuple[str, ...]) -> str:
    """What a command does, in the words of the table."""
    result = CliRunner().invoke(app, command)
    return f"prints `{(result.stdout + result.stderr).strip()}`, exit `{result.exit_code}`"


def _follow_the_steps(newest_copy_of_the_head: bytes | None) -> str:
    """Do what the steps say. Return what their commands print, or nothing to start again."""
    try:
        return _run_the_printed_commands(read_head(_HEAD).count)
    except LedgerHeadUnreadable:
        if len(_LEDGER.read_bytes().splitlines()) < 2:
            _leave(b"", None)
            return ""
    assert "With more lines, don't start again" in _STEPS
    _leave(_LEDGER.read_bytes(), newest_copy_of_the_head)
    return _run_the_printed_commands(read_head(_HEAD).count)


def _run_the_printed_commands(count: int) -> str:
    (printed,) = re.findall(r"```bash\n(.*?)```", _STEPS, re.DOTALL)
    assert printed.count("-n 12 ") == 1
    commands = printed.replace("-n 12 ", f"-n {count} ")
    path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"
    environment = os.environ | {"PATH": path}
    answer = subprocess.run(
        ["bash", "-c", commands], env=environment, check=False, capture_output=True, text=True
    )
    return (answer.stdout + answer.stderr).strip()


@pytest.mark.parametrize(
    ("entries", "cut_off", "counted", "finished"),
    [
        pytest.param(3, 0, 2, 2, id="the head doesn't count the last entry"),
        pytest.param(3, 20, 2, 2, id="half a last entry"),
        pytest.param(1, 0, 0, 0, id="a first entry and no head yet"),
        pytest.param(1, 20, 0, 0, id="half a first entry and no head yet"),
        pytest.param(3, 0, 0, 3, id="the head file is lost"),
        pytest.param(3, 0, None, 3, id="the head file is damaged"),
    ],
)
def test_should_mend_a_ledger_and_keep_every_finished_entry(
    after: list[Files], entries: int, cut_off: int, counted: int | None, finished: int
) -> None:
    # Given a ledger and a head file that don't fit together
    ledger = after[entries][0]
    _leave(ledger[: len(ledger) - cut_off], b"\xff\xfe" if counted is None else after[counted][1])
    # When somebody finds the two answers in the table, and follows the steps
    assert f"| {_says(_APPEND)} | {_says(_VERIFY)} |" in _STEPS
    assert _follow_the_steps(newest_copy_of_the_head=after[3][1]) in ("", "avow.ledger.verify.ok")
    # Then every finished entry is still there, and the ledger takes the receipt again
    assert _LEDGER.read_bytes() == after[finished][0]
    assert _says(_APPEND) == "prints `avow.ledger.append.ok`, exit `0`"
    assert _says(_VERIFY) == "prints `avow.ledger.verify.ok`, exit `0`"


@pytest.mark.parametrize("damage", ["the last line is lost", "an older line was changed"])
def test_should_not_call_a_ledger_mended_when_only_a_backup_helps(
    after: list[Files], damage: str
) -> None:
    # Given a ledger that no longer holds what its head counts
    ledger, head = after[3]
    changed = ledger.replace(b"dana", b"noor", 1)
    damaged = after[2][0] if damage == "the last line is lost" else changed
    _leave(damaged, head)
    # When somebody follows the steps
    answer = _follow_the_steps(newest_copy_of_the_head=head)
    # Then the commands don't say that all is well, and they have changed nothing
    assert answer == "avow.ledger_integrity"
    assert _LEDGER.read_bytes() == damaged


def test_should_lose_no_entry_when_somebody_takes_the_wrong_count_first(
    after: list[Files],
) -> None:
    # Given a ledger whose head doesn't count the last entry
    _leave(after[3][0], after[2][1])
    # When somebody runs the commands with the wrong count, and then with the right one
    assert _run_the_printed_commands(1) == "avow.ledger_integrity"
    assert _run_the_printed_commands(2) == "avow.ledger.verify.ok"
    # Then the finished entries are still there, and the copy still has the whole ledger
    assert _LEDGER.read_bytes() == after[2][0]
    assert Path("damaged.jsonl").read_bytes() == after[3][0]


@pytest.mark.parametrize("missing", [1, 800], ids=["for the whole ledger", "for the new file"])
def test_should_leave_the_ledger_alone_when_there_is_no_room(
    after: list[Files], missing: int
) -> None:
    # Given a ledger whose head doesn't count the last entry, and a disk that is nearly full
    ledger = after[3][0]
    _leave(ledger, after[2][1])
    # When somebody runs the commands
    with room_in_a_file(len(ledger) - missing):
        answer = _run_the_printed_commands(2)
    # Then something else than "all is well" is printed, and the ledger is as it was
    assert answer != "avow.ledger.verify.ok"
    assert _LEDGER.read_bytes() == ledger


@pytest.mark.parametrize(
    ("good_flushes", "entries"),
    [
        pytest.param(3, 3, id="the new head is in place"),
        pytest.param(1, 2, id="the entry was taken out again"),
    ],
)
def test_should_send_somebody_to_the_last_line_when_only_a_flush_failed(
    after: list[Files], monkeypatch: pytest.MonkeyPatch, good_flushes: int, entries: int
) -> None:
    # Given an append that failed because the disk stopped flushing
    _leave(*after[2])
    broken = repeat(OSError(errno.EIO, "Input/output error"))
    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", Mock(side_effect=chain(repeat(None, good_flushes), broken)))
        said = _says(_APPEND)
    # When somebody looks up the two answers
    answers = f"| {said} | {_says(_VERIFY)} |"
    (row,) = [line for line in _STEPS.splitlines() if line.startswith(answers)]
    # Then the table sends them to the last line, because the receipt may be there, or not
    assert "Nothing is damaged" in row
    assert "Look at the last line" in row
    assert _LEDGER.read_bytes() == after[entries][0]
