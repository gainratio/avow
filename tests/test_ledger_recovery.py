"""Claim: the recovery steps in docs/OPERATIONS.md mend a ledger, and never throw a good one away.

Each test damages a ledger, looks up in the document what the two commands print for it, and then
runs the commands of the steps, exactly as the document prints them."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from avow import append_and_save_head, generate_signing_key, save_public_key, sign_payload
from avow.cli import app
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
    """Do what the steps say. Return what their last command prints, or nothing to start again."""
    if not _HEAD.exists() or not _HEAD.read_bytes():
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
    _leave(ledger[: len(ledger) - cut_off], b"" if counted is None else after[counted][1])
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
    _leave(after[2][0] if damage == "the last line is lost" else changed, head)
    # When somebody follows the steps, then the last command doesn't say that all is well
    assert _follow_the_steps(newest_copy_of_the_head=head) == "avow.ledger_integrity"
