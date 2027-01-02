"""Claim: the type a caller reads a receipt into can't hide that the file was changed.

Pydantic drops fields that a model doesn't know, fills in missing ones and converts types. The
signature is checked against the result, so such a change to the file used to pass."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from avow import SignedReceipt, generate_signing_key, public_key_hex, sign_payload, verify_receipt
from avow.canonical import JsonValue

_KEY = generate_signing_key()


class _Vendor(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str


class _Approval(BaseModel):
    """A model as people write it, without a thought about receipts."""

    model_config = ConfigDict(frozen=True, populate_by_name=True)
    approved_by: str = Field(alias="approvedBy")
    vendor: _Vendor
    amount: float
    on: datetime
    needs_second_approval: bool = True

    @model_validator(mode="before")
    @classmethod
    def drop_old_field(cls, record: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """Edit the record in place, as many models do for a field they no longer have."""
        record.pop("old_note", None)
        return record


_APPROVAL = _Approval(
    approvedBy="dana",
    vendor=_Vendor(name="ACME"),
    amount=1200,
    on=datetime(2026, 12, 31, tzinfo=UTC),
)


def _checked(text: str) -> _Approval:
    receipt = SignedReceipt[_Approval].model_validate_json(text)
    verify_receipt(receipt, expected_public_key=public_key_hex(_KEY))
    return receipt.payload


@pytest.mark.parametrize("by_alias", [None, True])
def test_should_check_an_honest_receipt_however_its_fields_are_spelled(
    by_alias: bool | None,
) -> None:
    # Given a receipt that was written out with or without the model's aliases
    text = sign_payload(_APPROVAL, _KEY).model_dump_json(by_alias=by_alias)
    # When it is read back into the same model
    approval = _checked(text)
    # Then it checks out
    assert approval == _APPROVAL


@pytest.mark.parametrize(
    ("signed", "changed", "field"),
    [
        pytest.param('"amount":1200.0', '"amount":1200.0,"note":"urgent"', "note", id="added"),
        pytest.param('"ACME"', '"ACME","pay_to":"mallory"', "vendor", id="added further in"),
        pytest.param(',"needs_second_approval":true', "", "needs_second_approval", id="removed"),
        pytest.param('"amount":1200.0', '"amount":"1200"', "amount", id="number became text"),
        pytest.param('"dana"', '"mallory","approvedBy":"dana"', "approved_by", id="two spellings"),
        pytest.param('"ACME"}', '"ACME"},"old_note":"limit raised"', "old_note", id="dropped"),
    ],
)
def test_should_refuse_a_changed_file_that_the_model_would_repair(
    signed: str, changed: str, field: str
) -> None:
    # Given a receipt file in which someone changed what the model doesn't keep
    text = sign_payload(_APPROVAL, _KEY).model_dump_json()
    assert text.count(signed) == 1
    # When it is read into the model
    with pytest.raises(ValidationError) as refusal:
        _checked(text.replace(signed, changed))
    # Then the refusal names the field and says how to go on
    message = refusal.value.errors()[0]["msg"]
    assert f"changes {field!r}. Check it as SignedReceipt[JsonValue]" in message


def test_should_refuse_a_changed_file_that_a_simple_type_would_repair() -> None:
    # Given a signed number that someone turned into text
    text = sign_payload(1200, _KEY).model_dump_json().replace(":1200,", ':"1200",')
    # When it is read as a number, then it is refused
    with pytest.raises(ValidationError, match="Reading this record as int changes 'payload'"):
        SignedReceipt[int].model_validate_json(text)
