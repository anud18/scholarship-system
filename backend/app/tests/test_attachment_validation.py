"""Unit tests for `app.services.attachment_validation` (issue #1514).

Pins the upload-time content contract: an accepted PDF/JPG/PNG is one the
申請資料合併檔 can render, so the three production failure types — non-PDF
bytes named .pdf, PDFs with an open password, truncated JPGs — are rejected
with a zh-TW message at upload instead of becoming placeholder pages later.
"""

import io

import pytest
from PIL import Image
from pypdf import PdfWriter

from app.services.attachment_validation import (
    MSG_EMPTY,
    MSG_IMAGE_INVALID,
    MSG_IMAGE_TOO_LARGE,
    MSG_NOT_PDF,
    MSG_PDF_CORRUPT,
    MSG_PDF_PASSWORD,
    MSG_WORD_INVALID,
    AttachmentContentError,
    validate_attachment_content,
    validate_image,
)


def _pdf(user_password=None, owner_password=None):
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    if user_password is not None:
        writer.encrypt(user_password=user_password, owner_password=owner_password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _image(fmt, size=(60, 90)):
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 10, 10)).save(buf, fmt)
    return buf.getvalue()


def _rejection(content, extension):
    with pytest.raises(AttachmentContentError) as exc_info:
        validate_attachment_content(content, extension)
    return str(exc_info.value)


class TestPdf:
    def test_plain_pdf_accepted(self):
        validate_attachment_content(_pdf(), "pdf")

    def test_extension_is_case_insensitive(self):
        validate_attachment_content(_pdf(), "PDF")

    def test_owner_password_only_pdf_accepted(self):
        # Permissions-only encryption opens with the empty user password and
        # merges fine — it must not be rejected.
        validate_attachment_content(_pdf(user_password="", owner_password="owner-pass"), "pdf")

    def test_open_password_pdf_rejected(self):
        assert _rejection(_pdf(user_password="secret"), "pdf") == MSG_PDF_PASSWORD

    def test_image_named_pdf_rejected(self):
        assert _rejection(_image("JPEG"), "pdf") == MSG_NOT_PDF

    def test_text_named_pdf_rejected(self):
        assert _rejection(b"list of publications\n" * 10, "pdf") == MSG_NOT_PDF

    def test_pdf_header_with_garbage_body_rejected(self):
        assert _rejection(b"%PDF-1.7\n" + b"\x00garbage" * 50, "pdf") == MSG_PDF_CORRUPT


class TestImage:
    @pytest.mark.parametrize("extension,fmt", [("jpg", "JPEG"), ("jpeg", "JPEG"), ("png", "PNG")])
    def test_valid_image_accepted(self, extension, fmt):
        validate_attachment_content(_image(fmt), extension)

    def test_truncated_jpg_rejected(self):
        jpg = _image("JPEG", size=(400, 400))
        assert _rejection(jpg[: len(jpg) // 2], "jpg") == MSG_IMAGE_INVALID

    def test_non_image_named_jpg_rejected(self):
        assert _rejection(_pdf(), "jpg") == MSG_IMAGE_INVALID

    def test_disallowed_real_format_rejected(self):
        # A GIF renamed .png decodes, but only JPEG/PNG are accepted as images.
        assert _rejection(_image("GIF"), "png") == MSG_IMAGE_INVALID

    @pytest.mark.parametrize("fmt,extension", [("JPEG", "png"), ("PNG", "jpg")])
    def test_format_must_match_extension(self, fmt, extension):
        assert _rejection(_image(fmt), extension) == MSG_IMAGE_INVALID

    def test_multi_picture_phone_jpeg_accepted(self):
        # Pillow reports multi-picture camera JPEGs as MPO, not JPEG.
        buf = io.BytesIO()
        first, second = Image.new("RGB", (50, 50)), Image.new("RGB", (50, 50), (9, 9, 9))
        first.save(buf, "MPO", save_all=True, append_images=[second])
        validate_attachment_content(buf.getvalue(), "jpg")

    def test_oversized_image_rejected(self, monkeypatch):
        monkeypatch.setattr("app.services.pdf_merge._MAX_IMAGE_PIXELS", 1000)
        assert _rejection(_image("PNG", size=(100, 100)), "png") == MSG_IMAGE_TOO_LARGE

    def test_validate_image_returns_detected_format(self):
        webp = _image("WEBP")
        assert validate_image(webp, frozenset({"WEBP"})) == "WEBP"


class TestWord:
    def test_docx_zip_signature_accepted(self):
        validate_attachment_content(b"PK\x03\x04" + b"\x00" * 100, "docx")

    def test_doc_ole_signature_accepted(self):
        validate_attachment_content(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100, "doc")

    def test_pdf_named_docx_rejected(self):
        assert _rejection(_pdf(), "docx") == MSG_WORD_INVALID


def test_empty_content_rejected():
    assert _rejection(b"", "pdf") == MSG_EMPTY


def test_extension_without_rule_raises_config_error():
    # A type added to allowed_file_types without a content rule must fail
    # loudly, not be accepted unchecked.
    with pytest.raises(ValueError, match="no content validation rule"):
        validate_attachment_content(b"data", "xlsx")


def test_rejection_is_a_value_error():
    # Endpoints that map ValueError to 400 surface the zh-TW message as is.
    assert issubclass(AttachmentContentError, ValueError)
