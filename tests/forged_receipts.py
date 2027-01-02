"""Receipts that pass the arithmetic of a signature check, although they must be refused.

An Ed25519 signature is a point R, called the nonce, and a number S. It fits a public key A if
``S*B == R + k*A``, where B is the curve's base point and k is a hash of R, A and the record.
Honest keys and nonces are multiples of B.

The curve also has eight small points, which become zero when multiplied by eight. If A is one of
them and k is a multiple of eight, ``k*A`` is zero. The key then plays no part, and anyone can make
a fitting signature without a private key. Only a look at the key itself can tell.

A signer can also add a small point to an honest key or nonce. Some checkers multiply the whole
equation by eight, so they don't notice, and others refuse. Two people would then get different
answers about the same receipt."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha512
from itertools import count
from typing import Final

from nacl.bindings import crypto_core_ed25519_add, crypto_scalarmult_ed25519_base_noclamp

from avow import canonical_bytes, content_hash
from avow.canonical import JsonValue

_FIELD: Final = 2**255 - 19
_BASE_ORDER: Final = 2**252 + 27742317777372353535851937790883648493
_SMALL_ORDER: Final = 8
# A point is written as its y, with the sign of x in the top bit.
_TOP_BIT: Final = 2**255
_Y_OF_ORDER_8: Final = 0x05FC536D880238B13933C6D305ACDFD5F098EFF289F4C345B027B2C28F95E826
# Every way to write a small point. A y of 0 or 1 also fits in 255 bits with the field size added.
_SMALL_Y: Final = {
    "order_1": 1,
    "order_2": _FIELD - 1,
    "order_4": 0,
    "order_8": _Y_OF_ORDER_8,
    "order_8_mirrored": _FIELD - _Y_OF_ORDER_8,
    "order_1_written_as_p_plus_1": _FIELD + 1,
    "order_4_written_as_p": _FIELD,
}


@dataclass(frozen=True)
class _Point:
    """A point as its 32 bytes, and how many times it holds the base point."""

    encoded: bytes
    multiple: int


def _encode(number: int) -> bytes:
    return number.to_bytes(32, "little")


def _honest(multiple: int) -> _Point:
    return _Point(crypto_scalarmult_ed25519_base_noclamp(_encode(multiple)), multiple)


def _odd(point: _Point, small: str) -> _Point:
    """The same point with a small one added."""
    added = crypto_core_ed25519_add(point.encoded, _encode(_SMALL_Y[small]))
    return _Point(added, point.multiple)


_ZERO: Final = _Point(_encode(1), 0)
# Made-up secrets, published on purpose like the seed of the other vectors.
_KEY: Final = _honest(1_000_003)
_NONCE: Final = _honest(2_000_003)


def receipt_by_hand(payload: JsonValue, public_key: bytes, signature: bytes) -> str:
    """A receipt's text, for a record or a signature that Avow itself refuses."""
    receipt: JsonValue = {
        "schema": "avow.receipt/v1",
        "payload": payload,
        "payload_hash": content_hash(payload),
        "public_key": public_key.hex(),
        "signature": signature.hex(),
    }
    return canonical_bytes(receipt).decode()


def _challenge(nonce: _Point, key: _Point, message: bytes) -> int:
    """The hash k that ties a signature to its nonce, its key and its record."""
    digest = sha512(nonce.encoded + key.encoded + message).digest()
    return int.from_bytes(digest, "little") % _BASE_ORDER


def _forged(key: _Point, nonce: _Point) -> str:
    """The first numbered record whose challenge hides a small part of the key, as a receipt."""
    for number in count():
        payload: JsonValue = {"approved_by": "mallory", "number": number}
        challenge = _challenge(nonce, key, canonical_bytes(payload))
        if challenge % _SMALL_ORDER == 0:
            break
    solution = (nonce.multiple + challenge * key.multiple) % _BASE_ORDER
    return receipt_by_hand(payload, key.encoded, nonce.encoded + _encode(solution))


def forged_receipts() -> dict[str, str]:
    """Every receipt by name. Its reader trusts the public key that is written in it."""
    weak_keys = {
        f"weak_key_of_{name}{suffix}": _Point(_encode(y + top_bit), 0)
        for name, y in _SMALL_Y.items()
        for suffix, top_bit in (("", 0), ("_with_the_top_bit", _TOP_BIT))
    }
    orders = ("order_2", "order_4", "order_8")
    return (
        {name: _forged(key, _NONCE) for name, key in weak_keys.items()}
        | {f"odd_key_plus_{small}": _forged(_odd(_KEY, small), _NONCE) for small in orders}
        | {f"odd_nonce_plus_{small}": _forged(_KEY, _odd(_NONCE, small)) for small in orders}
        | {"zero_nonce": _forged(_KEY, _ZERO)}
    )
