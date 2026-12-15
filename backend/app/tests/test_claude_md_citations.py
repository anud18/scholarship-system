"""Code may cite ``CLAUDE.md`` only as ``CLAUDE.md §<n>`` where ``§<n>`` exists in ``.claude/CLAUDE.md``.

Pointers into prose rot when the prose is pruned (several comments once cited sections
that no longer existed). State the rule in the comment, or cite a guard test; cite a
``CLAUDE.md`` section only for a rule no check can enforce.
"""

import pathlib
import re

import pytest

REPO = pathlib.Path(__file__).resolve().parents[3]
ROOT_INSTRUCTIONS = REPO / ".claude" / "CLAUDE.md"
SCAN_DIRS = ("backend", "frontend", "scripts")
SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".sh"}
SKIP_PARTS = {"node_modules", ".next", "__pycache__", ".venv", "coverage"}
SELF = pathlib.Path(__file__).name
CITATION = re.compile(r"CLAUDE\.md(\s*§\s*(\d+))?")

pytestmark = pytest.mark.skipif(not ROOT_INSTRUCTIONS.exists(), reason="repo root not mounted (backend-only container)")


def _sections():
    return set(re.findall(r"^#+\s*§(\d+)\b", ROOT_INSTRUCTIONS.read_text(encoding="utf-8"), re.M))


def _source_files():
    for top in SCAN_DIRS:
        for path in (REPO / top).rglob("*"):
            if path.suffix not in SUFFIXES or SKIP_PARTS.intersection(path.parts) or path.name == SELF:
                continue
            if path.is_file():
                yield path


def test_root_instructions_have_numbered_sections():
    assert _sections()


def test_code_cites_only_existing_claude_md_sections():
    sections = _sections()
    offenders = []
    for path in _source_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for match in CITATION.finditer(text):
            if match.group(2) not in sections:
                line = text.count("\n", 0, match.start()) + 1
                offenders.append(f"{path.relative_to(REPO)}:{line}")
    assert (
        not offenders
    ), f"Cite an existing CLAUDE.md §<n> or state the rule inline (see module docstring): {offenders}"
