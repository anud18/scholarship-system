"""Content validation for uploaded attachments (issue #1514).

Uploads used to be checked by filename extension only, so password-protected
PDFs, non-PDF files named ``.pdf`` and truncated JPGs were accepted and only
surfaced as placeholder pages in the 申請資料合併檔 — after the deadline.

The PDF and image checks run the routines ``pdf_merge`` renders with
(PDF normalization, image decode within the pixel budget), so an accepted
PDF/JPG/PNG is one the merged PDF can include. Word files are never rendered
inline, so their content is not checked.

Validation inspects bytes only — the client-sent Content-Type is never trusted.
"""

import asyncio
import io
import logging
from functools import partial
from typing import Callable, Dict, FrozenSet, TypeVar

from PIL import Image
from pypdf import PasswordType, PdfReader

from app.services.pdf_merge import ImageTooLargeError, decode_image, looks_like_pdf, normalize_pdf

logger = logging.getLogger(__name__)

MSG_EMPTY = "檔案內容為空，請重新上傳"
MSG_NOT_PDF = "檔案副檔名為 .pdf，但內容不是 PDF 檔案，請確認檔案格式後重新上傳"
MSG_PDF_PASSWORD = "PDF 有設定開啟密碼，請移除密碼後再上傳"
MSG_PDF_CORRUPT = "PDF 檔案損毀或無法讀取，請重新產生 PDF 後再上傳"
MSG_IMAGE_INVALID = "圖片檔案損毀或格式不符，請重新上傳"
MSG_IMAGE_TOO_LARGE = "圖片尺寸過大，請縮小解析度後再上傳"

# Pillow reports multi-picture phone/camera JPEGs as MPO; they are JPEG files.
JPEG_FORMATS: FrozenSet[str] = frozenset({"JPEG", "MPO"})
PNG_FORMATS: FrozenSet[str] = frozenset({"PNG"})

# Each check fully parses/decodes the upload — an image near the pixel budget
# is ~150 MB decoded, a large PDF seconds of GIL-bound pypdf work. Capping
# concurrent checks bounds memory and keeps the default thread pool free for
# other requests when many students upload right before a deadline.
MAX_CONCURRENT_VALIDATIONS = 2
_validation_slots = asyncio.Semaphore(MAX_CONCURRENT_VALIDATIONS)

T = TypeVar("T")


class AttachmentContentError(ValueError):
    """Upload content is unreadable or does not match its extension.

    ``user_message`` is always one of the static zh-TW MSG_* strings above,
    never library error text, so it is safe to return to the uploader.
    Subclasses ValueError so callers that map ValueError to HTTP 400 surface
    it as is.
    """

    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


def validate_pdf(content: bytes) -> None:
    """Accept a PDF only if pdf_merge can normalize it into the merged file."""
    if not looks_like_pdf(content):
        raise AttachmentContentError(MSG_NOT_PDF)
    try:
        reader = PdfReader(io.BytesIO(content))
        is_locked = reader.is_encrypted and reader.decrypt("") == PasswordType.NOT_DECRYPTED
    except Exception as exc:
        logger.info("attachment rejected: unparseable PDF (%s)", type(exc).__name__)
        raise AttachmentContentError(MSG_PDF_CORRUPT) from exc
    if is_locked:
        # Owner-password-only ("permissions") encryption opens with the empty
        # user password and is accepted; a real open password is not.
        raise AttachmentContentError(MSG_PDF_PASSWORD)
    try:
        normalize_pdf(content)
    except Exception as exc:
        logger.info("attachment rejected: PDF failed merge normalization (%s)", type(exc).__name__)
        raise AttachmentContentError(MSG_PDF_CORRUPT) from exc


def validate_image(content: bytes, allowed_formats: FrozenSet[str]) -> str:
    """Accept an image only if its real format is allowed and it fully decodes
    within pdf_merge's pixel budget. Returns the detected PIL format name."""
    try:
        with Image.open(io.BytesIO(content)) as probe:
            detected_format = probe.format
    except Exception as exc:
        logger.info("attachment rejected: unidentifiable image (%s)", type(exc).__name__)
        raise AttachmentContentError(MSG_IMAGE_INVALID) from exc
    if detected_format not in allowed_formats:
        raise AttachmentContentError(MSG_IMAGE_INVALID)
    try:
        decode_image(content)
    except ImageTooLargeError as exc:
        raise AttachmentContentError(MSG_IMAGE_TOO_LARGE) from exc
    except Exception as exc:
        logger.info("attachment rejected: undecodable image (%s)", type(exc).__name__)
        raise AttachmentContentError(MSG_IMAGE_INVALID) from exc
    return detected_format


def _accept_without_content_check(content: bytes) -> None:
    """Word files never go into the merged PDF and come in several real-world
    containers (OLE2, OOXML, RTF/HTML saved as .doc), so nothing is checked."""


_VALIDATORS: Dict[str, Callable[[bytes], object]] = {
    "pdf": validate_pdf,
    "jpg": partial(validate_image, allowed_formats=JPEG_FORMATS),
    "jpeg": partial(validate_image, allowed_formats=JPEG_FORMATS),
    "png": partial(validate_image, allowed_formats=PNG_FORMATS),
    "doc": _accept_without_content_check,
    "docx": _accept_without_content_check,
}


def validate_attachment_content(content: bytes, extension: str) -> None:
    """Raise AttachmentContentError if ``content`` is not a readable file of
    the type its (already whitelisted) ``extension`` claims.

    An extension with no content rule raises too: a new type added to
    ``allowed_file_types`` must get a rule here rather than pass unchecked.
    """
    if not content:
        raise AttachmentContentError(MSG_EMPTY)
    validator = _VALIDATORS.get(extension.lower())
    if validator is None:
        raise ValueError(f"no content validation rule for extension {extension!r}")
    validator(content)


async def run_validation(func: Callable[..., T], *args) -> T:
    """Run a CPU-bound validation off the event loop, at most
    MAX_CONCURRENT_VALIDATIONS at a time."""
    async with _validation_slots:
        return await asyncio.to_thread(func, *args)
