# Avow quickstart

Avow signs a JSON record and gives you a receipt, one small file that anyone with your public
key can check on their own machine. This page runs it from a clone of the repository, using a
made-up deployment decision as the record. To just install it, start with the
[README](README.md#try-it).

You need Bash, Python 3.12 or newer, and [`uv`](https://docs.astral.sh/uv/).

## Run from the source checkout

```bash
bash examples/run_evidence_loop.sh
```

The script signs the decision, checks the receipt, then changes the record and shows the check
failing. In a clone it always runs the code in the clone, even if you have another `avow`
installed. If you copy only the `examples/` folder somewhere else, it uses the installed
`avow`. Either way it uses local files only and contacts no service.

Expected output:

```text
Receipt schema: avow.receipt/v1
Original receipt: avow.verify.ok
Altered receipt: avow.payload_hash_mismatch (expected)
```

- `Receipt schema: avow.receipt/v1` is the format version written into the receipt.
- `Original receipt: avow.verify.ok` means the record is unchanged and was signed by the key
  you said you trust.
- `Altered receipt: avow.payload_hash_mismatch (expected)` means the changed record was
  caught, because it no longer matches its fingerprint.

Set `AVOW_DEMO_DIR` to an empty folder to keep the files it makes:

```bash
AVOW_DEMO_DIR="$PWD/demo-output" bash examples/run_evidence_loop.sh
```

## Prove the wheel, outside the repository

The steps above run the source code. To test the `0.6.0` Python package the way a user would
get it, build it and install it with its `cli` extra. Plain `avow` is the library only; the
`avow` command needs `avow[cli]`:

```bash
uv build --wheel
tmp="$(mktemp -d)"
uv venv --python 3.13 "$tmp/venv"
uv pip install --python "$tmp/venv/bin/python" "dist/avow-0.6.0-py3-none-any.whl[cli]"
cp -R examples "$tmp/examples"
PATH="$tmp/venv/bin:$PATH" bash "$tmp/examples/run_evidence_loop.sh"
```

The copied folder has only `examples/` in it, so nothing can come from `src/` by accident.

## Use the CLI directly

```bash
uv run avow keygen --out signing.key
uv run avow sign --payload examples/evidence.json --key signing.key --out receipt.json
uv run avow verify --receipt receipt.json --public-key signing.key.pub
uv run avow ledger append --receipt receipt.json --ledger evidence.jsonl --head evidence.head
uv run avow ledger verify --ledger evidence.jsonl --head evidence.head --public-key signing.key.pub
```

Successful commands print, in order, `avow.keygen.ok`, `avow.sign.ok`,
`avow.verify.ok`, `avow.ledger.append.ok`, and `avow.ledger.verify.ok`. `signing.key` is the
private key, so keep it to yourself. `signing.key.pub` is the public key you can share. The
ledger is a file that chains receipts together. Keep a copy of the head file somewhere else, and you
will notice if a receipt is removed or moved.

## Use it from Python

This needs only `pip install avow`, without the `cli` extra. Save it as `example.py` and run
`python example.py`:

```python
from avow import generate_signing_key, public_key_hex, sign_payload, verify_receipt
from avow.errors import AvowError

private_key = generate_signing_key()  # stays with whoever signs
public_key = public_key_hex(private_key)  # handed to whoever checks, ahead of time
receipt = sign_payload({"service": "checkout-api", "decision": "approved"}, private_key)
verify_receipt(receipt, expected_public_key=public_key)
print("original:", receipt.payload, "-> verified")

altered = receipt.model_copy(
    update={"payload": {"service": "checkout-api", "decision": "rejected"}}
)
try:
    verify_receipt(altered, expected_public_key=public_key)
except AvowError as error:
    print("altered: ", altered.payload, "-> refused:", error.code)
```

It prints:

```text
original: {'service': 'checkout-api', 'decision': 'approved'} -> verified
altered:  {'service': 'checkout-api', 'decision': 'rejected'} -> refused: avow.payload_hash_mismatch
```

To check a receipt file that someone sent you, let Avow read the text. This uses the files made by
the commands above:

```python
from pathlib import Path

from avow import SignedReceipt, read_public_key, verify_receipt
from avow.canonical import JsonValue

text = Path("receipt.json").read_bytes()
receipt = SignedReceipt[JsonValue].model_validate_json(text)
verify_receipt(receipt, expected_public_key=read_public_key(Path("signing.key.pub")))
print(receipt.payload)
```

If the file isn't exactly one receipt, you get Pydantic's `ValidationError`. If the receipt doesn't
check out, you get an `AvowError`, as above.

Don't call `json.loads` first. If a field appears twice, it drops a copy without telling you, and Avow
never sees it. If you use your own Pydantic model in place of `JsonValue`, set `extra="forbid"` and
`strict=True` on it. Otherwise Pydantic drops fields it doesn't know and converts types, and the
check covers the result, not the file.

## Supported JSON values

A record can be any JSON value: an object, array, string, number, boolean, or `null`. A few
things are refused before signing, because Python and TypeScript would not write them the
same way:

- whole numbers below `-(2^53 - 1)` or above `2^53 - 1` (write larger ones as strings);
- `NaN` and infinities;
- broken Unicode (a lone UTF-16 surrogate) in a string or key;
- object keys that are not strings.

The next version also refuses a file in which a field appears twice, because programs don't agree
on which copy counts. And it refuses a record nested more than 199 levels deep, because Python can't
read the receipt for one.

From Python you can also sign a frozen Pydantic model. A model that can still be changed is
refused. Avow makes its own copy before signing, so later changes to your object don't matter.

## Read failures safely

When something fails, the command prints one fixed code. It never prints your record, your key,
or a file path. Most failures exit with `2`.

The ledger and its head file (the record of the last entry) can stop agreeing, for example after a
crash halfway through an append. Then `avow ledger verify` prints `avow.ledger_integrity` and exits
with `2`, and `avow ledger append` prints `avow.ledger_recovery_required` and exits with `3`. Don't
just try again. Follow [ledger recovery](docs/OPERATIONS.md#ledger-recovery).

## What this proves

Checking a receipt proves the record is unchanged and was signed by the key you supplied.
In `0.6.0` and older, [a field that appears twice](SECURITY.md#a-field-that-appears-twice) can slip
through: the check uses the last copy. The next version refuses such a file.

Checking a ledger also proves that every entry is signed, and that the entries and their order are
the same as when the head file you supplied was written.

## What this does not prove

Whoever holds the private key can sign a different version of the same record later. Both
receipts pass the check, and neither shows when it was signed. If people need to know that the
signer didn't change the record, give them the receipt on the day it is signed.

Avow does not check that the record is true or that the signer was honest. It does not encrypt
the record, and it does not stop someone from showing an old receipt again. Keep sensitive data
out of receipts and ledgers unless you mean to store it as plain text.
