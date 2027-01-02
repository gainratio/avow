"""README contract: short and plain, in a fixed order, with examples backed by a real run."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from avow import generate_signing_key, save_public_key, sign_payload

_ROOT = Path(__file__).resolve().parents[1]
_README = _ROOT / "README.md"
_TS_README = _ROOT / "ts" / "README.md"
_QUICKSTART = _ROOT / "QUICKSTART.md"
_TRY = "## Try it"
_MORE = "## Learn more"
_SECTIONS = (_TRY, "## When to use it", "## What it does not do", _MORE)
_MAX_PROSE_WORDS = 600
_MAP_TEXT = "interactive architecture map"
_MAP_PAGE = "docs/architecture/index.html"
_MAP_SOURCE = _ROOT / "docs" / "architecture" / "runtime.architecture.json"
# What Avow is, in the same words wherever somebody first meets it.
_SENTENCE = (
    "A Python and TypeScript library that signs a JSON record, such as an approval, "
    "so anyone can check offline that it's exactly what you signed."
)
_MAX_BADGES = 3
_BANNED = (
    "northstar",
    "seam",
    "lego",
    "trust envelope",
    "receipt-speak",
    "gate",
    "fleet",
    "portfolio",
    "production-ready",
    "robust",
    "blazing",
    "enterprise-grade",
    "seamless",
    "at a glance",
    "try it in 60 seconds",
    "below the fold",
)
_LINK_TARGET = re.compile(r"\]\(([^)\s]+)\)")
_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
_RUN_AND_OUTPUT = re.compile(
    r"^```bash\n([^`]*?)^```\n+[^`\n]*\n+^```text\n([^`]*?)^```$", re.MULTILINE | re.DOTALL
)


def _readme() -> str:
    return _README.read_text(encoding="utf-8")


def _section(heading: str, markdown: str | None = None) -> str:
    text = _readme() if markdown is None else markdown
    return text.split(f"\n{heading}\n", maxsplit=1)[1].split("\n## ", maxsplit=1)[0]


def _intro() -> str:
    return _readme().split(f"\n{_TRY}\n", maxsplit=1)[0]


def _tagline(readme: str) -> str:
    lines = readme.splitlines()
    return next(line for line in lines[1:] if line.strip() and not line.startswith("[!["))


def _prose(markdown: str) -> str:
    without_blocks = re.sub(r"^```.*?^```$", "", markdown, flags=re.MULTILINE | re.DOTALL)
    without_code = re.sub(r"`[^`\n]+`", "", without_blocks)
    return re.sub(r"\]\([^)]*\)", "]", without_code)


def _fenced(text: str, language: str) -> str:
    block = re.search(rf"^```{language}\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    assert block is not None, language
    return block.group(1)


def test_should_say_what_avow_is_in_the_same_words_everywhere() -> None:
    # Given both package manifests
    project = tomllib.loads((_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    package = json.loads((_ROOT / "ts" / "package.json").read_text(encoding="utf-8"))
    # Then both descriptions, and the first line of both READMEs, are the same sentence
    assert _readme().splitlines()[0] == "# Avow"
    assert _tagline(_readme()) == _SENTENCE
    assert _tagline(_TS_README.read_text(encoding="utf-8")) == _SENTENCE
    assert project["project"]["description"] == package["description"] == _SENTENCE


def test_should_stay_short_enough_to_read_in_one_go() -> None:
    # Given the README without its code blocks
    prose = re.sub(r"^```.*?^```$", "", _readme(), flags=re.MULTILINE | re.DOTALL)
    # Then detail stays in docs/ instead of growing the front page again
    assert len(prose.split()) <= _MAX_PROSE_WORDS


def test_should_keep_badges_to_ci_license_and_version() -> None:
    # Given the lines above the first section
    # Then at most CI, license, and version badges compete with the tagline
    assert _intro().count("[![") <= _MAX_BADGES


def test_should_have_only_the_four_standard_sections_in_order() -> None:
    # Given the README's second-level headings
    headings = tuple(re.findall(r"^## .+$", _readme(), re.MULTILINE))
    # Then they are exactly the standard ones, so no second pitch creeps in
    assert headings == _SECTIONS


def test_should_keep_internal_jargon_out_of_readme_prose() -> None:
    # Given the README prose, with commands and link targets removed
    prose = _prose(_readme()).lower()
    # Then none of the banned internal or hype words appear
    found = tuple(word for word in _BANNED if re.search(rf"\b{re.escape(word)}\b", prose))
    assert found == ()


def test_should_link_every_doc_from_learn_more() -> None:
    # Given every doc a reader could need
    docs = sorted(path.relative_to(_ROOT).as_posix() for path in (_ROOT / "docs").glob("*.md"))
    root_docs = ("QUICKSTART.md", "CHANGELOG.md", "SECURITY.md", "PROVENANCE.md", "LICENSE")
    # Then Learn more links each one
    more = _section(_MORE)
    assert tuple(doc for doc in (*docs, *root_docs) if f"]({doc}" not in more) == ()


def test_should_link_the_interactive_architecture_map_and_its_source() -> None:
    # Given every link labelled as the architecture map
    targets = re.findall(rf"\[{re.escape(_MAP_TEXT)}\]\(([^)\s]+)\)", _readme())
    # Then it points at the generated page, whose source exists on disk
    assert targets
    assert all(target.endswith(_MAP_PAGE) for target in targets)
    assert (_ROOT / _MAP_PAGE).is_file()
    assert _MAP_SOURCE.is_file()


def test_should_resolve_every_relative_link() -> None:
    # Given every link destination without a URL scheme or pure anchor
    targets = (target.split("#", maxsplit=1)[0] for target in _LINK_TARGET.findall(_readme()))
    relative = tuple(target for target in targets if target and not _SCHEME.match(target))
    # Then each one names a file or directory in this checkout
    assert tuple(target for target in relative if not (_ROOT / target).exists()) == ()


def _run_in(directory: Path, commands: str) -> str:
    path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"
    result = subprocess.run(
        ["bash", "-c", f"exec 2>&1\n{commands}"],
        cwd=directory,
        env=dict(os.environ) | {"PATH": path},
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout


def test_should_print_exactly_the_documented_cli_output(tmp_path: Path) -> None:
    # Given each Try it command block and the output printed under it
    pairs = _RUN_AND_OUTPUT.findall(_section(_TRY))
    # When the blocks run in order, in one empty directory, against this checkout
    printed = tuple(_run_in(tmp_path, commands) for commands, _documented in pairs)
    # Then the README shows the real output, including the refused tampered copy
    assert len(pairs) >= 2
    assert printed == tuple(documented for _commands, documented in pairs)
    assert "avow.payload_hash_mismatch" in printed[-1]


def test_should_print_exactly_the_documented_python_output_with_network_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given the quickstart's Python example, its documented output, and no network
    section = _section("## Use it from Python", _QUICKSTART.read_text(encoding="utf-8"))
    source, documented = _fenced(section, "python"), _fenced(section, "text")

    def refuse_socket(*_args: object, **_kwargs: object) -> socket.socket:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", refuse_socket)
    # When the example runs against this checkout
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        exec(compile(source, "QUICKSTART.md", "exec"), {})  # noqa: S102 - the example is the subject
    # Then the quickstart shows the real output
    assert printed.getvalue() == documented


def test_should_read_a_receipt_file_the_way_the_quickstart_shows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Given a receipt file and its signer's public key, where the quickstart's commands put them
    monkeypatch.chdir(tmp_path)
    key = generate_signing_key()
    save_public_key(key, path=Path("signing.key.pub"))
    receipt = sign_payload({"decision": "approved"}, key)
    Path("receipt.json").write_text(receipt.model_dump_json(), encoding="utf-8")
    # When the example for a receipt file, the second one, runs beside them
    section = _section("## Use it from Python", _QUICKSTART.read_text(encoding="utf-8"))
    _, source = re.findall(r"^```python\n(.*?)^```$", section, re.MULTILINE | re.DOTALL)
    exec(compile(source, "QUICKSTART.md", "exec"), {})  # noqa: S102 - the example is the subject
    # Then it prints the record that was signed
    assert capsys.readouterr().out == "{'decision': 'approved'}\n"
