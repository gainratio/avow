"""Claim: an append that fails leaves the ledger as it was, so the next one works.

Nothing takes an entry out of a ledger. So one bad receipt, or half a line, used to stop
``avow ledger verify`` for good."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from avow import generate_signing_key, sign_payload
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
