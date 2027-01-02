"""The signed-receipt envelope: schema + Ed25519 sign/verify, subject-agnostic.

The envelope signs the *canonical JSON of a frozen subject model* without ever
inspecting the subject's fields. Because the signed content is a pure function of the
subject — no timestamps — identical subjects yield an identical payload-hash and (Ed25519
being deterministic) an identical signature. Verification recomputes the hash (catching
tampered content) and checks the detached signature under a **pinned** key (catching a
forged or swapped key).

``sign_payload`` and ``verify_signature`` operate on a generic ``SignedReceipt``. The
subject may be a frozen Pydantic model or a JSON-compatible mapping; the envelope never
branches on its keys or meaning."""

from __future__ import annotations

import copy
from binascii import unhexlify
from collections.abc import Mapping
from typing import Final, Literal, overload

from nacl.bindings import crypto_core_ed25519_BYTES, crypto_core_ed25519_is_valid_point
from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey, VerifyKey
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    TypeAdapter,
    ValidationError,
    ValidationInfo,
    ValidatorFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic import JsonValue as PydanticJsonValue
from pydantic_core import PydanticCustomError

from avow._json_text import JsonTextModel
from avow.canonical import JsonValue, canonical_bytes, content_hash
from avow.errors import (
    CanonicalizationFailed,
    PayloadHashMismatch,
    ReceiptSchemaMismatch,
    SignatureBytesInvalid,
    SignerMismatch,
    SubjectInvalid,
    SubjectNotFrozen,
)


type Subject = BaseModel | JsonValue
type SubjectInput = BaseModel | JsonValue | Mapping[str, JsonValue]
_JSON_ADAPTER: TypeAdapter[JsonValue] = TypeAdapter(JsonValue)
RECEIPT_SCHEMA: Final = "avow.receipt/v1"
# A receipt sealed by avow <= 0.4.x has no ``schema`` field at all. ``None`` is how the
# model records that absence; it is never accepted as a value someone wrote.
LEGACY_RECEIPT_SCHEMA: Final = None
_ACCEPTED_SCHEMAS: Final = (RECEIPT_SCHEMA, LEGACY_RECEIPT_SCHEMA)
_SCHEMA_KEYS: Final = ("schema", "receipt_schema")
_MISSING: Final = object()
# The two names for "any JSON". Pydantic hands such a record over exactly as it arrived.
_ANY_RECORD: Final = (JsonValue, PydanticJsonValue)
# How many lists and objects a value in a record may sit inside. Pydantic refuses to read JSON
# text with more than 200, and the receipt around a record is one of them.
MAX_RECORD_DEPTH: Final = 199


class SignedReceipt[SubjectT: Subject](JsonTextModel):
    """A signed subject: the subject plus its content-hash, public key and signature.

    The envelope is generic over ``SubjectT`` and never inspects subject fields. It
    signs canonical JSON, so unrelated applications share the same receipt contract.

    ``schema`` is an unsigned label. New receipts carry ``avow.receipt/v1``; receipts
    sealed by avow <= 0.4.x carry no ``schema`` key and parse with
    ``receipt_schema=None``. Both forms sign the same bytes, so the label selects no
    different verification rule. A ``schema`` key that is present must be exactly v1."""

    model_config = ConfigDict(frozen=True, extra="forbid", serialize_by_alias=True)

    receipt_schema: Literal["avow.receipt/v1"] | None = Field(default=None, alias="schema")
    payload: SubjectT
    payload_hash: str
    public_key: str
    signature: str

    @model_validator(mode="before")
    @staticmethod
    def require_supported_schema(value: object) -> object:
        """Accept v1 or an absent schema (legacy); reject any other present value."""
        if isinstance(value, Mapping) and "schema" in value and value["schema"] != RECEIPT_SCHEMA:
            raise ReceiptSchemaMismatch("receipt schema is missing or unsupported")
        return value

    @field_validator("payload", mode="wrap")
    @classmethod
    def require_unchanged_record(
        cls, arrived: JsonValue, handler: ValidatorFunctionWrapHandler, info: ValidationInfo
    ) -> Subject:
        """Refuse JSON text that the payload's own type would change before it is checked."""
        if info.mode != "json" or cls.model_fields["payload"].annotation in _ANY_RECORD:
            return handler(arrived)  # type: ignore[no-any-return]
        payload: Subject = handler(copy.deepcopy(arrived))  # its validators may edit their input
        _require_same_record(arrived, payload)
        return payload

    @model_serializer(mode="wrap")
    def omit_legacy_schema(self, handler: SerializerFunctionWrapHandler) -> object:
        """Write a legacy receipt back without a schema key, exactly as 0.4.x sealed it."""
        data = handler(self)
        if self.receipt_schema is LEGACY_RECEIPT_SCHEMA and isinstance(data, dict):
            for key in _SCHEMA_KEYS:
                data.pop(key, None)
        return data


def _json_forms(payload: Subject) -> list[JsonValue]:
    """A payload as JSON: as it is signed, and with a model's aliases, as FastAPI writes it."""
    if isinstance(payload, BaseModel):
        return [payload.model_dump(mode="json", by_alias=by_alias) for by_alias in (None, True)]
    return [payload]


def _fields(record: JsonValue) -> set[tuple[str, bytes]]:
    """Each field of a record in canonical form. A record without fields counts as one."""
    named = record if isinstance(record, dict) else {"payload": record}
    return {(name, canonical_bytes(value)) for name, value in named.items()}


def _require_same_record(arrived: JsonValue, payload: Subject) -> None:
    """Refuse a payload that dropped, filled in or converted something while it was read.

    The signature is checked against the payload, so nobody would notice such a change."""
    changes = min((_fields(arrived) ^ _fields(form) for form in _json_forms(payload)), key=len)
    if changes:
        fields = ", ".join(sorted({repr(name) for name, _ in changes}))
        raise PydanticCustomError(
            "record_changed",
            "Reading this record as {type} changes {fields}. Check it as "
            "SignedReceipt[JsonValue], then build {type} from receipt.payload",
            {"type": type(payload).__name__, "fields": fields},
        )


def _require_frozen(payload: BaseModel) -> None:
    """Reject models whose fields may be rebound after sealing."""
    if payload.model_config.get("frozen") is not True:
        raise SubjectNotFrozen("Pydantic subjects must set model_config frozen=True")


def _is_deeper_than(levels: int, value: object) -> bool:
    """Whether anything in ``value`` sits inside more than ``levels`` lists and objects."""
    if levels < 0:
        return True
    if isinstance(value, dict):
        value = list(value.values())
    return isinstance(value, list) and any(_is_deeper_than(levels - 1, item) for item in value)


def _validated_json(payload: object) -> JsonValue:
    """Validate and detach one value in the closed JSON data model."""
    candidate = dict(payload) if isinstance(payload, Mapping) else payload
    if _is_deeper_than(MAX_RECORD_DEPTH, candidate):
        raise CanonicalizationFailed(f"payload is nested more than {MAX_RECORD_DEPTH} levels deep")
    try:
        validated = _JSON_ADAPTER.validate_python(candidate, strict=True)
    except ValidationError as exc:
        raise SubjectInvalid("subject must contain only JSON-compatible values") from exc
    return copy.deepcopy(validated)


def _subject_json(payload: SubjectInput) -> JsonValue:
    """Convert either supported subject boundary to canonicalizable JSON."""
    if isinstance(payload, BaseModel):
        _require_frozen(payload)
        return _validated_json(payload.model_dump(mode="json"))
    return _validated_json(payload)


def _snapshot_subject(payload: SubjectInput) -> tuple[Subject, JsonValue]:
    """Detach validated state, then derive its one canonical JSON snapshot."""
    if isinstance(payload, BaseModel):
        _require_frozen(payload)
        stored_model = payload.model_copy(deep=True)
        snapshot = _validated_json(stored_model.model_dump(mode="json"))
        return stored_model, snapshot
    snapshot = _validated_json(payload)
    return snapshot, snapshot


def payload_digest(payload: SubjectInput) -> str:
    """Content-hash of a canonical subject (any frozen model)."""
    return content_hash(_subject_json(payload))


def _seal_snapshot(
    payload: Subject, snapshot: JsonValue, signing_key: SigningKey
) -> SignedReceipt[Subject]:
    """Derive one receipt entirely from a detached canonical snapshot."""
    message = canonical_bytes(snapshot)
    signature = signing_key.sign(message).signature
    return SignedReceipt(
        schema=RECEIPT_SCHEMA,
        payload=payload,
        payload_hash=content_hash(snapshot),
        public_key=bytes(signing_key.verify_key).hex(),
        signature=signature.hex(),
    )


@overload
def sign_payload[SubjectT: BaseModel](
    payload: SubjectT, signing_key: SigningKey
) -> SignedReceipt[SubjectT]: ...


@overload
def sign_payload(
    payload: JsonValue | Mapping[str, JsonValue], signing_key: SigningKey
) -> SignedReceipt[JsonValue]: ...


def sign_payload(  # type: ignore[misc]  # overloaded generic receipt is invariant
    payload: SubjectInput, signing_key: SigningKey
) -> SignedReceipt[Subject]:
    """Hash and Ed25519-sign any frozen subject into a verifiable receipt."""
    stored, snapshot = _snapshot_subject(payload)
    return _seal_snapshot(stored, snapshot, signing_key)


def _check_hash[SubjectT: Subject](receipt: SignedReceipt[SubjectT]) -> None:
    if payload_digest(receipt.payload) != receipt.payload_hash:
        raise PayloadHashMismatch("payload hash does not match payload content")


def _require_receipt_schema(receipt: object) -> None:
    """Re-check the label, since ``model_copy`` and ``model_construct`` skip validation."""
    if getattr(receipt, "receipt_schema", _MISSING) not in _ACCEPTED_SCHEMAS:
        raise ReceiptSchemaMismatch("receipt schema is missing or unsupported")


def _signed_message[SubjectT: Subject](receipt: SignedReceipt[SubjectT]) -> bytes:
    """The exact bytes the signer signed, for both accepted receipt forms.

    A legacy receipt (avow <= 0.4.x, no ``schema``) and a v1 receipt sign the same
    message: the RFC 8785 JCS bytes of the payload. ``schema`` is never part of it, so a
    v1 receipt with the label removed is byte-identical to the legacy receipt for the
    same payload and key. ``tests/test_legacy_receipts.py`` pins that identity against
    receipts sealed by the released 0.4.1."""
    return canonical_bytes(_subject_json(receipt.payload))


def _require_signer[SubjectT: Subject](
    receipt: SignedReceipt[SubjectT], expected_public_key: str
) -> None:
    """Require the caller-pinned signer, comparing hex by value."""
    if receipt.public_key.lower() != expected_public_key.lower():
        raise SignerMismatch("receipt public key is not the expected signer")


def _require_honest_points(signature: bytes, public_key: bytes) -> None:
    """Refuse a key or nonce that no honest signer makes, whatever libsodium thinks of it.

    The nonce is the first half of a signature. A signer can add a small point, one that
    becomes zero when multiplied by eight, to it or to the key. Some checkers accept the
    receipt and others refuse it. Released versions of libsodium catch most of these, and
    its development branch fewer."""
    nonce = signature[:crypto_core_ed25519_BYTES]
    if not all(crypto_core_ed25519_is_valid_point(point) for point in (public_key, nonce)):
        raise BadSignatureError("the key or the nonce is not a multiple of the base point")


def _check_signature_bytes(message: bytes, signature: str, public_key: str) -> None:
    """Translate malformed or invalid signature bytes to one coded failure."""
    try:
        # bytes.fromhex would skip white space, which the TypeScript half refuses.
        signed, key = unhexlify(signature), unhexlify(public_key)
        VerifyKey(key).verify(message, signed)
        _require_honest_points(signed, key)
    except (ValueError, BadSignatureError) as exc:
        raise SignatureBytesInvalid("signature does not match payload") from exc


def verify_signature[SubjectT: Subject](
    receipt: SignedReceipt[SubjectT], *, expected_public_key: str
) -> None:
    """Verify content and signer against a caller-pinned key, without freshness.

    The receipt's embedded key is not trusted. Replay defence requires external state;
    see ``docs/OPERATIONS.md`` for the complete boundary."""
    _require_receipt_schema(receipt)
    _check_hash(receipt)
    _require_signer(receipt, expected_public_key)
    _check_signature_bytes(_signed_message(receipt), receipt.signature, expected_public_key)
