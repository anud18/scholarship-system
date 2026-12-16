"""Property regressions for user-supplied file names.

- PR #1217: a fully non-ASCII upload name (勞保證明.pdf) was sanitised down to
  "pdf" (no dot) BEFORE the extension check, so valid uploads failed with 415.
- PR #1353: Chinese names were put raw into Content-Disposition; HTTP headers
  are latin-1, so building the response raised UnicodeEncodeError (500).
  Pinned on the shared `xlsx_attachment_response` helper only — the two
  endpoints that #1353 fixed inline are not driven.
- PR #781 (#62): files inside the export ZIP lacked the 學號_姓名_ prefix.
- PR #1206 (1ca481f8 / 1ee69336): duplicate ZIP entry names made
  extractors silently keep only the last file.
"""

import asyncio
import io
import os
import zipfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import unquote

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from pypdf import PdfWriter

from app.services.export_package_service import _sanitize_filename, _unique_zip_path, _uploaded_file_name
from app.services.minio_service import MinIOService
from app.utils.export_download import xlsx_attachment_response

pytestmark = [pytest.mark.unit, pytest.mark.slow]

ALLOWED = ["pdf", "jpg", "png"]
UPLOAD_SETTINGS = SimpleNamespace(
    max_file_size=1024,
    allowed_file_types_list=ALLOWED,
    minio_bucket="test-bucket",
    roster_minio_bucket="test-roster-bucket",
    testing=True,
)

CJK = st.characters(min_codepoint=0x4E00, max_codepoint=0x9FFF)
# No "/": browsers send only the basename, and "<dir>/.pdf" is a dotfile to splitext.
STEM_CHARS = st.one_of(CJK, st.sampled_from(list("abcXYZ019 _-.()（）[]\\:*?\"<>|'")))
STEMS = st.text(alphabet=STEM_CHARS, min_size=1, max_size=20).filter(lambda s: s.strip(". "))
EXT_CASE = st.sampled_from(ALLOWED).flatmap(lambda e: st.sampled_from([e, e.upper(), e.capitalize()]))
TRAILING = st.sampled_from(["", " ", ".", ". ", "  "])


def _pdf_bytes():
    writer = PdfWriter()
    writer.add_blank_page(width=10, height=10)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _image_bytes(fmt):
    buf = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buf, fmt)
    return buf.getvalue()


# Upload content is validated against the extension (#1514); these properties
# are about names, so each allowed extension gets real, matching bytes.
CONTENT_BY_EXT = {"pdf": _pdf_bytes(), "jpg": _image_bytes("JPEG"), "png": _image_bytes("PNG")}


class _Upload:
    def __init__(self, filename):
        self.filename = filename
        self.content_type = "application/octet-stream"
        ext = os.path.splitext(filename.strip().rstrip(". "))[1][1:].lower()
        self._content = CONTENT_BY_EXT.get(ext, b"bytes")

    async def read(self):
        return self._content


def _upload(filename):
    service = MinIOService.__new__(MinIOService)
    service._client = MagicMock()
    service.default_bucket = UPLOAD_SETTINGS.minio_bucket
    with patch("app.services.minio_service.settings", UPLOAD_SETTINGS):
        object_name, _ = asyncio.run(MinIOService.upload_file(service, _Upload(filename), 7, "doc"))
    return object_name


@settings(max_examples=150, deadline=None)
@given(stem=STEMS, ext=EXT_CASE, trailing=TRAILING)
def test_any_stem_with_an_allowed_extension_uploads_to_a_safe_object_name(stem, ext, trailing):
    object_name = _upload(f"{stem}.{ext}{trailing}")

    prefix = "applications/7/documents/"
    assert object_name.startswith(prefix)
    basename = object_name[len(prefix) :]
    assert "/" not in basename and "\\" not in basename and ".." not in basename.split("_", 2)[-1].split(".")
    assert basename.endswith(f".{ext.lower()}")


@settings(max_examples=50, deadline=None)
@given(stem=STEMS, ext=EXT_CASE)
def test_repeated_uploads_of_one_name_never_share_an_object(stem, ext):
    name = f"{stem}.{ext}"
    assert _upload(name) != _upload(name)


@settings(max_examples=100, deadline=None)
@given(stem=STEMS, ext=st.sampled_from(["exe", "html", "svg", "js", "pdf.exe", ""]))
def test_disallowed_final_extension_is_always_415(stem, ext):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        _upload(f"{stem}.{ext}" if ext else stem.rstrip(". ") + "_noext")
    assert exc.value.status_code == 415


@settings(max_examples=200, deadline=None)
@given(name=st.text(min_size=1, max_size=40))
def test_download_header_is_latin1_and_round_trips_the_name(name):
    response = xlsx_attachment_response(b"x", name)
    header = response.headers["content-disposition"]

    header.encode("latin-1")
    assert header.startswith("attachment; filename*=UTF-8''")
    assert unquote(header.split("''", 1)[1], encoding="utf-8") == name


@settings(max_examples=200, deadline=None)
@given(names=st.lists(st.text(alphabet=st.sampled_from(list("ab./_2")), min_size=1, max_size=6), max_size=12))
def test_zip_never_holds_two_entries_with_one_name(names):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in names:
            zf.writestr(_unique_zip_path(zf, f"dept/{name}"), b"")
        written = zf.namelist()
    assert len(written) == len(set(written))


@settings(max_examples=200, deadline=None)
@given(
    std_code=st.text(max_size=10),
    std_name=st.text(max_size=10),
    label=st.text(min_size=1, max_size=8),
    original=st.one_of(st.none(), st.text(max_size=15)),
    total=st.integers(min_value=1, max_value=4),
)
def test_every_zip_file_name_carries_the_student_prefix(std_code, std_name, label, original, total):
    prefix = f"{_sanitize_filename(std_code)}_{_sanitize_filename(std_name)}"
    af = SimpleNamespace(original_filename=original, mime_type="application/pdf")
    names = {_uploaded_file_name(af, prefix, label, n, total) for n in range(1, total + 1)}

    assert len(names) == total
    assert all(n.startswith(f"{prefix}_") for n in names)
