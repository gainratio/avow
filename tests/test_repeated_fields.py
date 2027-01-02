"""Claim: no command accepts a file that gives the same field twice.

JSON readers keep the last copy and drop the others without a word, so a copy put in front
of a signed field used to pass every check while a person read the wrong value."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from avow import SignedReceipt
from avow.canonical import JsonValue
from avow.cli import app

_RUNNER = CliRunner()
_LEDGER_FILES = ("--ledger", "ledger.jsonl", "--head", "ledger.head")
_KEYGEN = ("keygen", "--out", "signing.key")
_SIGN = ("sign", "--payload", "decision.json", "--key", "signing.key", "--out", "receipt.json")
_VERIFY = ("verify", "--receipt", "receipt.json", "--public-key", "signing.key.pub")
_APPEND = ("ledger", "append", "--receipt", "receipt.json", *_LEDGER_FILES)
_VERIFY_LEDGER = ("ledger", "verify", "--public-key", "signing.key.pub", *_LEDGER_FILES)
_FALSE_APPROVER = '"approved_by":"mallory"'
_FALSE_COUNT = '"count":9'


@pytest.fixture
def signed_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder where the real commands signed a decision and recorded its receipt."""
    monkeypatch.chdir(tmp_path)
    Path("decision.json").write_text('{"approved_by": "dana"}', encoding="utf-8")
    for command in (_KEYGEN, _SIGN, _APPEND):
        assert _RUNNER.invoke(app, command).exit_code == 0
    return tmp_path


def _put_in_front(path: Path, false_copy: str) -> None:
    """Repeat one field, leaving the genuine copy last, which is the one readers keep."""
    name, _ = false_copy.split(":")
    text = path.read_text(encoding="utf-8")
    assert text.count(name) == 1
    path.write_text(text.replace(name, f"{false_copy},{name}"), encoding="utf-8")


def _contents(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


@pytest.mark.parametrize(
    ("command", "file", "false_copy", "answer"),
    [
        (_SIGN, "decision.json", _FALSE_APPROVER, (2, "avow.input.invalid")),
        (_VERIFY, "receipt.json", _FALSE_APPROVER, (2, "avow.input.invalid")),
        (_APPEND, "receipt.json", _FALSE_APPROVER, (2, "avow.input.invalid")),
        (_APPEND, "ledger.jsonl", _FALSE_APPROVER, (2, "avow.ledger_entry_malformed")),
        (_APPEND, "ledger.head", _FALSE_COUNT, (3, "avow.ledger_recovery_required")),
        (_VERIFY_LEDGER, "ledger.jsonl", _FALSE_APPROVER, (2, "avow.ledger_entry_malformed")),
        (_VERIFY_LEDGER, "ledger.head", _FALSE_COUNT, (2, "avow.ledger_head_unreadable")),
    ],
)
def test_should_refuse_a_repeated_field_in_every_file_a_command_reads(
    signed_folder: Path,
    command: tuple[str, ...],
    file: str,
    false_copy: str,
    answer: tuple[int, str],
) -> None:
    # Given one genuine file with a second copy of a field put in front of the real one
    _put_in_front(signed_folder / file, false_copy)
    before = _contents(signed_folder)
    # When the command reads it
    result = _RUNNER.invoke(app, command)
    # Then it answers as it does for any other damage to that file, and no file changes
    assert (result.exit_code, result.stderr.strip()) == answer
    assert result.stdout == ""
    assert _contents(signed_folder) == before


def test_should_raise_the_usual_validation_error_for_code_that_reads_a_receipt(
    signed_folder: Path,
) -> None:
    # Given a receipt with a false approver put in front of the real one
    receipt = signed_folder / "receipt.json"
    _put_in_front(receipt, _FALSE_APPROVER)
    # When a program reads it with the library
    with pytest.raises(ValidationError) as caught:
        SignedReceipt[JsonValue].model_validate_json(receipt.read_bytes())
    # Then it gets the error it handles for any other text that isn't a receipt
    [problem] = caught.value.errors()
    assert problem["type"] == "field_repeated"
    # And the error names the field, however large the receipt is
    assert problem["msg"] == "The field 'approved_by' appears twice in one object"


def test_should_not_let_pythons_integer_limit_hide_why_a_receipt_is_refused(
    signed_folder: Path,
) -> None:
    # Given an integer longer than a hardened Python agrees to convert
    receipt = signed_folder / "receipt.json"
    receipt.write_text(receipt.read_text().replace('"dana"', "9" * 1000), encoding="utf-8")
    previous = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(640)
    # When the receipt is verified
    try:
        result = _RUNNER.invoke(app, _VERIFY)
    finally:
        sys.set_int_max_str_digits(previous)
    # Then the code still names the number, as it did before repeated fields were checked
    assert (result.exit_code, result.stderr) == (2, "avow.canonicalization_failed\n")
