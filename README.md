# Avow

A Python and TypeScript library that signs a JSON record, such as an approval, so anyone can check offline that it's exactly what you signed.

[![CI](https://github.com/gainratio/avow/actions/workflows/ci.yml/badge.svg)](https://github.com/gainratio/avow/actions/workflows/ci.yml)
[![License](https://img.shields.io/github/license/gainratio/avow)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/avow)](https://pypi.org/project/avow/)

**[Website](https://avow.gainratio.com/)** · **[Examples](https://avow.gainratio.com/examples/)** · **[Quickstart](QUICKSTART.md)** · **[How it works](docs/ARCHITECTURE.md)**

You approve a release and send the approval to a customer. It gets forwarded, copied into
tickets, and saved in someone else's system. Three months later there is an argument about what
you approved.

With Avow, you sign the approval when you make it. The customer gets one small file, the receipt,
and your public key. They can check on their own computer, with no internet, that this is exactly
what you signed. If one word was changed along the way, the check fails.

In 0.6.0 and older, someone can [add a second, false `approved_by`](SECURITY.md#known-problems), and
the check still passes. From 0.7.0 on, Avow refuses such a file.

Use it from the command line, Python, or TypeScript.

## Try it

You need Python 3.12 or newer.

1. Install it:

```bash
pip install "avow[cli]>=0.6.0"
```

2. In an empty folder, make a key pair, write a record, sign it, and check it:

```bash
avow keygen --out signing.key
echo '{"release": "checkout-api 2.4.1", "approved_by": "dana", "tests_passed": true}' > decision.json
avow sign --payload decision.json --key signing.key --out receipt.json
avow verify --receipt receipt.json --public-key signing.key.pub
```

You should see:

```text
avow.keygen.ok
avow.sign.ok
avow.verify.ok
```

3. Now change who approved it, and check again:

```bash
sed 's/dana/mallory/' receipt.json > tampered.json
avow verify --receipt tampered.json --public-key signing.key.pub
echo "exit code: $?"
```

This time it refuses:

```text
avow.payload_hash_mismatch
exit code: 2
```

`signing.key` is your private key, so keep it to yourself. `signing.key.pub` is your public key.
Give it to the people who will check your receipts, but not in the same message as the receipt, or
someone could swap both.

Now put your own record in `decision.json`.
[Almost any JSON](QUICKSTART.md#supported-json-values) works. To sign from code, see the
[Python example](QUICKSTART.md#use-it-from-python) or the
[TypeScript package](ts/README.md) (`npm install @gainratio/avow`, Node.js 22.13 or newer).

## When to use it

Use Avow when you send someone a record, such as an approval or a test result, and they may need
to check later that it is still what you signed.

Use something else if you need:

- **To catch accidental damage to a file:** a plain checksum such as `sha256sum` is enough.
- **To sign files for people who already use GPG or minisign:** stay with those.
- **Public, time-stamped signing of software releases:** use Sigstore.
- **Login or API tokens:** use a JWT library.

## What it does not do

- Whoever holds the private key can sign a different version later, and a receipt doesn't show
  when it was signed. If people need to know that you didn't change the record yourself, give them
  the receipt on the day you sign it.
- It shows which key signed the record, not whether the record is true. In the example above, it
  doesn't prove that Dana really approved the release.
- Someone can show you an old receipt again, and it still passes.
  [Here is how to handle that](docs/OPERATIONS.md#replay-protection-is-caller-owned).
- A receipt is not encrypted. Anyone who has the file can read the record.
- Your private key is a plain file, protected only by file permissions. Anyone who copies it
  can sign as you. You can't keep it in a cloud key service (KMS) or a hardware key (HSM) yet.
- We don't test on Windows.

## Learn more

- [How it works](docs/ARCHITECTURE.md): the receipt format, the security model, and a longer
  comparison with other tools, and an
  [interactive architecture map](docs/architecture/index.html).
- [Quickstart](QUICKSTART.md): every command, and which JSON values are accepted.
- [Operations](docs/OPERATIONS.md): sharing and replacing keys, and keeping many receipts in a
  ledger.
- [React components](ts/packages/receipt-ui/README.md) that show whether a receipt checks out.
- [Work on Avow itself](docs/GETTING_STARTED.md), [contribute](CONTRIBUTING.md), or read the
  [changelog](CHANGELOG.md) and [where the code came from](PROVENANCE.md).
- [Report a security problem](SECURITY.md) or [ask a question](https://github.com/gainratio/avow/issues).

MIT licensed. See [LICENSE](LICENSE).
