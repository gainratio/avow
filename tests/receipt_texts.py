"""Whole receipts as text, each with the code that ``avow verify`` prints for it.

``gen_vectors.py`` writes them to ``testdata/vectors/receipt_texts.json``. Every language must give
the same code for the same text. When a signed field is repeated, the signed copy is the last one,
so no other check can catch it."""

from __future__ import annotations

import json

from forged_receipts import forged_receipts, receipt_by_hand
from nacl.signing import SigningKey

from avow import canonical_bytes, public_key_hex, sign_payload
from avow.canonical import JsonValue

# NON-SECRET, TEST-ONLY seed. Published deliberately so any language binding can
# reproduce byte-identical signatures. Never used to sign anything real.
TEST_SEED = b"\x01" * 32
_APPROVAL: dict[str, JsonValue] = {
    "approved_by": "dana",
    "checks": [{"name": "unit"}, {"name": "e2e"}],
    "release": "checkout-api 2.4.1",
}


def _receipt_text(subject: JsonValue) -> str:
    """One genuine receipt, exactly as ``avow sign`` writes it."""
    receipt = sign_payload(subject, SigningKey(TEST_SEED))
    return canonical_bytes(receipt.model_dump(mode="json")).decode()


def _nested(innermost: JsonValue, *, levels: int) -> JsonValue:
    """A value inside this many objects and lists, in turn."""
    for level in range(levels):
        innermost = [innermost] if level % 2 else {"approved_by": innermost}
    return innermost


def _signed_anyway(record: JsonValue) -> str:
    """A genuine signature over a record that Avow won't sign, because it is nested too deep."""
    key = SigningKey(TEST_SEED)
    signature = key.sign(canonical_bytes(record)).signature
    return receipt_by_hand(record, bytes(key.verify_key), signature)


def _insert(extra: str, *, before: str, text: str) -> str:
    """Put ``extra`` in front of the one place where ``before`` occurs."""
    assert text.count(before) == 1, f"{before} must occur exactly once"
    return text.replace(before, extra + before)


def _before_schema() -> str:
    """A genuine receipt in the form of Avow 0.4.x and older."""
    return _receipt_text(_APPROVAL).replace('"schema":"avow.receipt/v1",', "")


def _escaped_colon_text() -> str:
    """A genuine receipt that writes a colon as an escape, so counting plain colons misleads."""
    receipt = _receipt_text({"approved_by": "dana", "note": "approver: dana"})
    return receipt.replace("approver:", "approver\\u003a")


def _genuine_texts() -> dict[str, str]:
    """Genuine receipts that repeat no field, even when they look as if they did."""
    genuine = _receipt_text(_APPROVAL)
    signature = json.loads(genuine)["signature"]
    subjects: dict[str, JsonValue] = {
        "colon_inside_a_string": {"approved_by": "dana", "note": "approved_by: mallory"},
        "field_inside_a_string": {"approved_by": "dana", "note": '"approved_by":"mallory",'},
        "string_ending_in_a_backslash": {"approved_by": "dana", "path": "C:\\"},
        "receipt_inside_a_string": genuine,
        "same_name_in_two_objects": {"build": {"id": 1}, "deploy": {"id": 2}},
        "same_name_in_two_list_items": [{"id": 1}, {"id": 2}],
        "same_name_at_every_depth": {"payload": {"payload": {"payload": None}}},
        "names_that_differ_in_case": {"id": 1, "ID": 2},
        "names_that_differ_in_unicode_form": {"caf\u00e9": 1, "cafe\u0301": 2},
        "proto_as_a_name": {"__proto__": {"id": 1}, "id": 2},
        "nested_199_levels_deep": _nested("dana", levels=199),
        "empty_list_199_levels_deep": _nested([], levels=199),
    }
    return {
        "untouched": genuine,
        "spread_over_lines": json.dumps(json.loads(genuine), indent=2, separators=(",", " : ")),
        "sealed_before_schema": _before_schema(),
        "signature_in_capitals": genuine.replace(signature, signature.upper()),
        "colon_written_as_an_escape": _escaped_colon_text(),
        **{name: _receipt_text(subject) for name, subject in subjects.items()},
    }


def _repeated_texts() -> dict[str, str]:
    """Genuine receipts that give one field more than once."""
    genuine, approver = _receipt_text(_APPROVAL), '"approved_by":"dana"'
    forged = '"approved_by":"mallory",'
    return {
        "payload_field_twice": _insert(forged, before=approver, text=genuine),
        "payload_field_three_times": _insert(forged * 2, before=approver, text=genuine),
        "other_fields_between_the_copies": _insert('"release":"x",', before=approver, text=genuine),
        "same_value_twice": _insert(f"{approver},", before=approver, text=genuine),
        "repeat_behind_an_escaped_colon": _insert(
            forged, before=approver, text=_escaped_colon_text()
        ),
        # A reader that gets this quote or this last backslash wrong takes the repeat for a string.
        "repeat_behind_a_quote_and_a_backslash": _insert(
            forged, before=approver, text=_receipt_text({"agent": '"C:\\', "approved_by": "dana"})
        ),
        "escaped_name": _insert('"approved\\u005fby":"eve",', before=approver, text=genuine),
        "field_deep_in_a_list": _insert('"name":"x",', before='"name":"e2e"', text=genuine),
        "whole_payload_twice": _insert('"payload":{"id":1},', before='"payload":', text=genuine),
        "signature_twice": _insert('"signature":"00",', before='"signature":', text=genuine),
        "schema_twice": _insert('"schema":"avow.receipt/v2",', before='"signature":', text=genuine),
        "proto_twice": _insert(
            '"__proto__":1,', before='"__proto__":2', text=_receipt_text({"__proto__": 2})
        ),
    }


def _malformed_texts() -> dict[str, str]:
    """Texts that hold less or more than exactly one receipt."""
    genuine, note = _receipt_text(_APPROVAL), '"note":"approved by the board",'
    payload = f'"payload":{canonical_bytes(_APPROVAL).decode()},'
    deep_in_a_later_item: JsonValue = {"a": 1, "b": [2, _nested("dana", levels=198)]}
    return {
        "no_receipt_at_all": "null",
        "payload_removed": genuine.replace(payload, ""),
        "signature_removed": genuine.split(',"signature"')[0] + "}",
        "unknown_field_beside_payload": _insert(note, before='"payload":', text=genuine),
        "unknown_field_and_no_schema": _insert(note, before='"payload":', text=_before_schema()),
        "lookalike_payload_name": _insert(
            '"p\u0430yload":{"approved_by":"mallory"},', before='"payload":', text=genuine
        ),
        "nested_200_levels_deep": _signed_anyway(_nested("dana", levels=200)),
        "nested_200_levels_deep_in_a_later_item": _signed_anyway(deep_in_a_later_item),
        "second_receipt_after_the_first": genuine + genuine,
        "byte_order_mark": "\ufeff" + genuine,
    }


def _spaced_texts() -> dict[str, str]:
    """Genuine receipts with white space in the signature, which some hex readers skip."""
    genuine, signature = _receipt_text(_APPROVAL), '"signature":"'
    return {
        "space_in_the_signature": genuine.replace(signature, f"{signature} "),
        "line_break_in_the_signature": genuine.replace(signature, f"{signature}\\n"),
        "space_after_the_signature": genuine.removesuffix('"}') + ' "}',
    }


def _texts_by_code() -> dict[str, dict[str, str]]:
    """Every receipt text by name, under the code that ``avow verify`` prints for it."""
    genuine, key = _receipt_text(_APPROVAL), '"public_key":"'
    return {
        "avow.verify.ok": _genuine_texts(),
        "avow.payload_hash_mismatch": {"one_word_changed": genuine.replace("dana", "mallory")},
        "avow.receipt_schema_mismatch": {"unknown_schema": genuine.replace("/v1", "/v2")},
        "avow.signer_mismatch": {"space_in_the_public_key": genuine.replace(key, f"{key} ")},
        "avow.signature_invalid": _spaced_texts(),
        "avow.input.invalid": _repeated_texts() | _malformed_texts(),
    }


def _vector(name: str, code: str, public_key: str, text: str) -> dict[str, str]:
    return {"name": name, "code": code, "public_key": public_key, "text": text}


def receipt_texts() -> list[dict[str, str]]:
    """Every text with its name, its code, and the public key that its reader trusts."""
    test_key = public_key_hex(SigningKey(TEST_SEED))
    by_the_test_key = [
        _vector(name, code, test_key, text)
        for code, texts in _texts_by_code().items()
        for name, text in texts.items()
    ]
    return by_the_test_key + [
        _vector(name, "avow.signature_invalid", json.loads(text)["public_key"], text)
        for name, text in forged_receipts().items()
    ]
