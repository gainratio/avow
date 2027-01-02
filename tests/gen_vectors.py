"""Generate the cross-language golden vectors.

Run:  uv run python tests/gen_vectors.py

Emits four deterministic files replayed byte-for-byte by both the Python kernel tests
(``tests/test_vectors.py``) and P1's TypeScript ``@gainratio/avow`` conformance suite:

* ``testdata/vectors/canonical.json`` — RFC 8785 canonical bytes + ``sha256:`` hashes
  for a payload set that deliberately stresses the number-serialization hazard
  (safe integer endpoints, 0.5, -0.0, 1e-7), unicode, nesting, and primitives.
* ``testdata/vectors/receipts.json`` — receipts signed with a FIXED, TEST-ONLY seed
  (``b"\\x01" * 32`` — non-secret, published on purpose) so a TS signer with the same
  seed reproduces byte-identical signatures (Ed25519 is deterministic).
* ``testdata/vectors/invalid.json`` — values both kernels must reject rather than
  silently canonicalize differently.
* ``testdata/vectors/receipt_texts.json`` — whole receipts as text, each with the code that
  ``avow verify`` prints for it. Both kernels must give that code. When a signed field is
  repeated, the signed copy is the last one, so no other check can catch it.
"""

from __future__ import annotations

import json
from pathlib import Path

from nacl.signing import SigningKey

from avow import canonical_bytes, content_hash, public_key_hex, sign_payload
from avow.canonical import JsonValue

_VECTORS_DIR = Path(__file__).resolve().parent.parent / "testdata" / "vectors"
# NON-SECRET, TEST-ONLY seed. Published deliberately so any language binding can
# reproduce byte-identical signatures. Never used to sign anything real.
_TEST_SEED = b"\x01" * 32
_APPROVAL: dict[str, JsonValue] = {
    "approved_by": "dana",
    "checks": [{"name": "unit"}, {"name": "e2e"}],
    "release": "checkout-api 2.4.1",
}


def _float_payload() -> dict[str, JsonValue]:
    return {
        "half": 0.5,
        "tenth": 0.1,
        "neg_zero": -0.0,
        "tiny": 1e-7,
        "fraction_exponent": 1.25e-5,
    }


def _nested_payload() -> dict[str, JsonValue]:
    return {
        "arr": [1, [2, 3], {"k": "v"}],
        "obj": {"x": {"y": [True, False, None]}},
    }


def _canonical_payloads() -> dict[str, JsonValue]:
    objects: dict[str, JsonValue] = {
        "empty_object": {},
        "key_shuffle": {"b": 2, "a": 1, "c": 3},
        "unicode": {"text": "hélloé"},
        "floats": _float_payload(),
        "ints": {"zero": 0, "neg": -42, "big": 1000000},
        "safe_endpoints": {
            "positive": 9007199254740991,
            "negative": -9007199254740991,
        },
        "nested": _nested_payload(),
        "primitives": {"t": True, "f": False, "n": None},
    }
    top_level: dict[str, JsonValue] = {
        "array_top": [1, 2, 3, "a", None],
        "string_top": "just a string",
        "unicode_pair_top": "😀",
        "number_top": 42.5,
        "boolean_top": True,
        "null_top": None,
    }
    return objects | top_level


def _canonical_vector(name: str, payload: JsonValue) -> dict[str, JsonValue]:
    return {
        "name": name,
        "payload": payload,
        "canonical_hex": canonical_bytes(payload).hex(),
        "content_hash": content_hash(payload),
    }


def _receipt_subjects() -> tuple[JsonValue, ...]:
    return (
        {"kind": "score", "score": 0.5, "tags": ["a", "b"]},
        {"kind": "effect", "score": 0.1, "tags": []},
        {"kind": "edge", "score": 1e-7, "tags": ["x"]},
        [1, "two", None],
        "sealed evidence",
        42.5,
        True,
        None,
    )


def _receipt_vector(subject: JsonValue) -> dict[str, JsonValue]:
    key = SigningKey(_TEST_SEED)
    receipt = sign_payload(subject, key)
    return {
        "schema": receipt.receipt_schema,
        "payload": receipt.payload,
        "payload_hash": receipt.payload_hash,
        "signature": receipt.signature,
    }


def _invalid_payloads() -> dict[str, JsonValue]:
    return {
        "unsafe_integer": 9007199254740992,
        "unsafe_negative_integer": -9007199254740992,
        "unsafe_integer_float": 1e20,
        "lone_high_surrogate": "\ud800",
        "lone_low_surrogate": "\udc00",
        "nested_lone_surrogate": {"bad": "\ud800"},
        "lone_high_surrogate_key": {"\ud800": "bad"},
        "lone_low_surrogate_key": {"\udc00": "bad"},
        "nested_lone_high_surrogate_key": {"outer": {"\ud800": "bad"}},
        "nested_lone_low_surrogate_key": {"outer": {"\udc00": "bad"}},
    }


def _receipt_text(subject: JsonValue) -> str:
    """One genuine receipt, exactly as ``avow sign`` writes it."""
    receipt = sign_payload(subject, SigningKey(_TEST_SEED))
    return canonical_bytes(receipt.model_dump(mode="json")).decode()


def _insert(extra: str, *, before: str, text: str) -> str:
    """Put ``extra`` in front of the one place where ``before`` occurs."""
    assert text.count(before) == 1, f"{before} must occur exactly once"
    return text.replace(before, extra + before)


def _escaped_colon_text() -> str:
    """A genuine receipt that writes a colon as an escape, so counting plain colons misleads."""
    receipt = _receipt_text({"approved_by": "dana", "note": "approver: dana"})
    return receipt.replace("approver:", "approver\\u003a")


def _genuine_texts() -> dict[str, str]:
    """Genuine receipts that repeat no field, even when they look as if they did."""
    genuine = _receipt_text(_APPROVAL)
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
    }
    return {
        "untouched": genuine,
        "spread_over_lines": json.dumps(json.loads(genuine), indent=2, separators=(",", " : ")),
        "sealed_before_schema": genuine.replace('"schema":"avow.receipt/v1",', ""),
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
    genuine = _receipt_text(_APPROVAL)
    payload = f'"payload":{canonical_bytes(_APPROVAL).decode()},'
    return {
        "no_receipt_at_all": "null",
        "payload_removed": genuine.replace(payload, ""),
        "signature_removed": genuine.split(',"signature"')[0] + "}",
        "unknown_field_beside_payload": _insert(
            '"note":"approved by the board",', before='"payload":', text=genuine
        ),
        "lookalike_payload_name": _insert(
            '"p\u0430yload":{"approved_by":"mallory"},', before='"payload":', text=genuine
        ),
        "second_receipt_after_the_first": genuine + genuine,
        "byte_order_mark": "\ufeff" + genuine,
    }


def _receipt_texts() -> dict[str, dict[str, str]]:
    """Every receipt text by name, under the code that ``avow verify`` prints for it."""
    genuine = _receipt_text(_APPROVAL)
    return {
        "avow.verify.ok": _genuine_texts(),
        "avow.payload_hash_mismatch": {"one_word_changed": genuine.replace("dana", "mallory")},
        "avow.receipt_schema_mismatch": {"unknown_schema": genuine.replace("/v1", "/v2")},
        "avow.input.invalid": _repeated_texts() | _malformed_texts(),
    }


def _write(name: str, data: object, *, ensure_ascii: bool = False) -> None:
    path = _VECTORS_DIR / name
    encoded = json.dumps(data, indent=2, ensure_ascii=ensure_ascii) + "\n"
    path.write_text(encoded, encoding="utf-8")


def _receipt_document() -> dict[str, JsonValue]:
    key = SigningKey(_TEST_SEED)
    return {
        "seed_hex": _TEST_SEED.hex(),
        "public_key": public_key_hex(key),
        "receipts": [_receipt_vector(subject) for subject in _receipt_subjects()],
    }


def _receipt_text_document() -> dict[str, object]:
    return {
        "public_key": public_key_hex(SigningKey(_TEST_SEED)),
        "texts": [
            {"name": name, "code": code, "text": text}
            for code, texts in _receipt_texts().items()
            for name, text in texts.items()
        ],
    }


def _invalid_vectors() -> list[dict[str, JsonValue]]:
    return [{"name": name, "payload": payload} for name, payload in _invalid_payloads().items()]


def main() -> int:
    _VECTORS_DIR.mkdir(parents=True, exist_ok=True)
    canonical = [
        _canonical_vector(name, payload) for name, payload in _canonical_payloads().items()
    ]
    _write("canonical.json", canonical)
    _write("receipts.json", _receipt_document())
    _write("invalid.json", _invalid_vectors(), ensure_ascii=True)
    _write("receipt_texts.json", _receipt_text_document(), ensure_ascii=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
