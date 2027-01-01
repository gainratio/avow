# Avow

Avow signs a JSON record and gives you a receipt, a file anyone can check offline to see that nobody changed it and who signed it.

[![CI](https://github.com/gainratio/avow/actions/workflows/ci.yml/badge.svg)](https://github.com/gainratio/avow/actions/workflows/ci.yml)
[![License](https://img.shields.io/github/license/gainratio/avow)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/avow)](https://pypi.org/project/avow/)

**[Website](https://avow.gainratio.com/)** · **[Examples](https://avow.gainratio.com/examples/)** · **[Quickstart](QUICKSTART.md)** · **[How it works](docs/ARCHITECTURE.md)**

Say your team approves a release. Three months later an auditor asks you to prove it. All you
have is a row in your own database, and the auditor knows you could have edited that row
yesterday.

With Avow, you sign the approval when it happens. You keep a private key, and you give the
auditor the matching public key ahead of time. The receipt is one small file that holds the
record and your signature. The auditor checks it on their own machine, with no server and no
internet. If one word of the record was changed, the check fails.

You can use it from the command line, from Python, or from TypeScript.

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

`signing.key` is your private key, so keep it to yourself. `signing.key.pub` is the public key
you give to whoever will check your receipts.

To use it in your own code, see [the Python example](QUICKSTART.md#use-it-from-python) or the
[TypeScript package](ts/README.md) (`npm install @gainratio/avow`, Node.js 22.22.2 or newer).

## When to use it

Use Avow when someone outside your team needs to check a record later, such as an approval, a
test result, or a setting, and you don't want to run a service for it.

Use something else if you need:

- **To catch accidental damage to a file:** a plain checksum such as `sha256sum` is enough.
- **To sign files for people who already use GPG or minisign:** stay with those.
- **Public, time-stamped signing of software releases:** use Sigstore.
- **Login or API tokens:** use a JWT library.

## What it does not do

- It can't tell whether the record is true. It shows who signed it and that nobody changed it
  since. It doesn't show when it was signed.
- A receipt is not encrypted. Anyone who has the file can read the record, so keep secrets out.
- It doesn't stop replay: someone can show an old receipt again, and it still checks out.
  [Here is how to handle that](docs/OPERATIONS.md#replay-protection-is-caller-owned).
- Your private key is a plain file, protected only by file permissions. Anyone who copies it
  can sign as you. There is no KMS or HSM support yet.

## Learn more

- [How it works](docs/ARCHITECTURE.md): the receipt format, the security model, and a longer
  comparison with other tools. There is also an
  [interactive architecture map](docs/architecture/index.html).
- [Quickstart](QUICKSTART.md): every command, and which JSON values are accepted.
- [Operations](docs/OPERATIONS.md): sharing and replacing keys, error codes, and keeping many
  receipts in a ledger.
- [React components](ts/packages/receipt-ui/README.md) that show whether a receipt checks out.
- [Work on Avow itself](docs/GETTING_STARTED.md), the [changelog](CHANGELOG.md), and
  [where the code came from](PROVENANCE.md).
- [Report a security problem](SECURITY.md) or [ask a question](https://github.com/gainratio/avow/issues).

MIT licensed. See [LICENSE](LICENSE).
