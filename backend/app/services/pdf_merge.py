"""Merge a student's application documents into a single PDF.

The college export package ships each student's files individually inside the
ZIP; reviewers additionally get one 申請資料合併檔 PDF per student that stitches
the generated 學生資料彙整 summary and the admin-configured dynamic documents
together so they can be read in a single pass.

Only PDF and JPG/PNG content is rendered inline: PDF pages are appended
(owner-password-only encryption is unlocked with the empty user password,
and page-level JavaScript actions are stripped); images are placed on an A4
page scaled to fit. Anything else — Word files, oversized images, unreadable
or user-password-encrypted PDFs, failed downloads — yields a placeholder
page pointing the reviewer at the original file shipped alongside the
merged PDF.
"""

import io
import logging
from dataclasses import dataclass

# Pure string-escaping helper for reportlab Paragraph markup (see the
# matching nosec in export_package_service) — no XML parsing happens here.
from xml.sax.saxutils import escape as xml_escape  # nosec B406
from typing import List, Optional

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, NameObject
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from app.services.pdf_fonts import CJK_FONT_NAME, ensure_cjk_font

logger = logging.getLogger(__name__)

_PAGE_MARGIN = 15 * mm

# Decompression-bomb budget: a tiny PNG can declare huge dimensions (files
# uploaded before attachment_validation existed were never decoded), so refuse
# to decode anything
# above this many pixels (~A4 at 600dpi is ~35M). Deliberately below Pillow's
# own warning threshold so we fail deterministically, not via warnings.
_MAX_IMAGE_PIXELS = 50_000_000


class ImageTooLargeError(Exception):
    """Image declares more pixels than the merge is willing to decode."""


@dataclass
class MergeItem:
    """One document to merge: display label + original filename + raw bytes.

    ``content=None`` means the document could not be included — it failed to
    download, or the export generated it and that generation failed. ``error``
    carries the ready-to-render zh-TW reason (the caller knows which case it
    is); the merged PDF shows it on a placeholder page so the document list
    stays complete.
    """

    label: str
    filename: str
    content: Optional[bytes]
    error: Optional[str] = None


def build_merged_pdf(title: str, subtitle_lines: List[str], items: List[MergeItem]) -> bytes:
    """Build one PDF: a cover page listing every document, then per document
    a separator page followed by its pages (or a placeholder page)."""
    if not items:
        raise ValueError("no documents to merge")
    ensure_cjk_font()

    writer = PdfWriter()
    _append_pdf(writer, _cover_page(title, subtitle_lines, items))

    for index, item in enumerate(items, start=1):
        heading = f"文件 {index}／{len(items)}：{item.label}"
        _append_pdf(writer, _text_page(heading, [f"原始檔名：{item.filename}"]))
        _append_pdf(writer, _render_item(item, heading))

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _render_item(item: MergeItem, heading: str) -> bytes:
    """Render one document's own pages as PDF bytes, degrading to a
    placeholder page on any unreadable/unsupported content.

    Content detection is magic-bytes-first: files uploaded before
    attachment_validation existed were only extension-checked, so an image
    saved under a .pdf name must still land in the image path instead of a
    misleading unreadable-PDF placeholder.
    """
    if item.content is None:
        return _placeholder_page(heading, item.error or "此文件無法納入合併檔（未知錯誤）")

    if looks_like_pdf(item.content):
        try:
            return normalize_pdf(item.content)
        except Exception:
            logger.warning("merged-pdf: unreadable PDF %s", item.filename, exc_info=True)
            return _placeholder_page(heading, "PDF 檔案無法讀取（可能已加密或損毀），請開啟資料夾內的原始檔案。")

    try:
        return image_page(item.content)
    except ImageTooLargeError:
        logger.warning("merged-pdf: image too large to merge %s", item.filename)
        return _placeholder_page(heading, "圖片尺寸過大，無法合併，請開啟資料夾內的原始檔案。")
    except Exception:
        logger.warning("merged-pdf: unsupported or unreadable file %s", item.filename, exc_info=True)
        return _placeholder_page(
            heading, "此檔案格式無法合併（僅支援 PDF 與 JPG/PNG 圖片），請開啟資料夾內的原始檔案。"
        )


def looks_like_pdf(content: bytes) -> bool:
    """PDF magic within the first KB (readers tolerate leading junk); bounded
    slice so a 10MB upload is never copied just to inspect its header."""
    return b"%PDF-" in content[:1024]


def normalize_pdf(content: bytes) -> bytes:
    """Re-serialize an uploaded PDF so the outer merge only ever appends PDFs
    pypdf fully parsed: unlocks owner-password-only encryption, keeps the
    document /AcroForm (filled form fields stay visible), and strips
    JavaScript actions so student uploads cannot plant active content in the
    merged file reviewers open."""
    reader = PdfReader(io.BytesIO(content))
    if reader.is_encrypted:
        # Empty-string succeeds for owner-password-only ("permissions")
        # encryption. A real user password leaves the reader locked and the
        # pages iteration below raises — caught by _render_item's except.
        reader.decrypt("")
    inner = PdfWriter()
    # append() (not per-page add_page) so the document-level /AcroForm
    # survives — otherwise NeedAppearances form fields render blank.
    inner.append(reader)
    _strip_active_content(inner)
    buf = io.BytesIO()
    inner.write(buf)
    return buf.getvalue()


def _strip_active_content(writer: PdfWriter) -> None:
    """Remove JavaScript/auto-run actions from a writer holding student pages.

    add_page/append never copy the source catalog's /OpenAction, but
    page- and annotation-level actions travel with the pages: a Link
    annotation carrying an /S /JavaScript action would execute in the
    reviewer's viewer. Strip document open-actions, page/annotation /AA
    event handlers, and JavaScript-action annotations outright.
    """
    root = writer.root_object
    for key in ("/OpenAction", "/AA"):
        if key in root:
            del root[key]
    names = root.get("/Names")
    if names is not None and "/JavaScript" in names.get_object():
        del names.get_object()["/JavaScript"]

    for page in writer.pages:
        if "/AA" in page:
            del page[NameObject("/AA")]
        annots = page.get("/Annots")
        if annots is None:
            continue
        # dict.get() does NOT dereference like __getitem__ does — /Annots may
        # be an IndirectObject pointing at the array, which is not iterable.
        annots = annots.get_object()
        if not annots:
            continue
        kept = ArrayObject()
        for ref in annots:
            annot = ref.get_object()
            action = annot.get("/A")
            if action is not None and action.get_object().get("/S") == "/JavaScript":
                continue
            if "/AA" in annot:
                del annot[NameObject("/AA")]
            kept.append(ref)
        page[NameObject("/Annots")] = kept


def decode_image(content: bytes) -> Image.Image:
    """Fully decode an image within the pixel budget; corrupt or truncated
    files raise here. Upload validation stops at this step — the A4 render
    below costs several more full-size copies and adds no readability check."""
    img = Image.open(io.BytesIO(content))
    if img.width * img.height > _MAX_IMAGE_PIXELS:
        # Header-declared dimensions; checked BEFORE load() so a small file
        # declaring enormous dimensions never allocates the decoded buffer.
        raise ImageTooLargeError(f"{img.width}x{img.height} exceeds {_MAX_IMAGE_PIXELS} pixels")
    img.load()
    return img


def image_page(content: bytes) -> bytes:
    """Place a JPEG/PNG on a single A4 page, scaled to fit, aspect kept."""
    img = decode_image(content)
    img = ImageOps.exif_transpose(img)  # honor phone-camera Orientation tags

    # Flatten transparency onto white; normalize exotic modes to RGB.
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        img = background
    elif img.mode not in ("RGB", "L"):
        img = img.convert("RGB")

    page_width, page_height = A4
    avail_width = page_width - 2 * _PAGE_MARGIN
    avail_height = page_height - 2 * _PAGE_MARGIN
    scale = min(avail_width / img.width, avail_height / img.height)
    draw_width = img.width * scale
    draw_height = img.height * scale

    buf = io.BytesIO()
    canvas = pdf_canvas.Canvas(buf, pagesize=A4)
    canvas.drawImage(
        ImageReader(img),
        (page_width - draw_width) / 2,
        (page_height - draw_height) / 2,
        width=draw_width,
        height=draw_height,
    )
    canvas.showPage()
    canvas.save()
    return buf.getvalue()


def _append_pdf(writer: PdfWriter, pdf_bytes: bytes) -> None:
    # append() (not per-page add_page) so document-level /AcroForm entries of
    # normalized student PDFs survive into the final merged output as well.
    writer.append(PdfReader(io.BytesIO(pdf_bytes)))


def _styles() -> dict:
    return {
        "title": ParagraphStyle("MergeTitle", fontName=CJK_FONT_NAME, fontSize=16, leading=22, alignment=1),
        "heading": ParagraphStyle("MergeHeading", fontName=CJK_FONT_NAME, fontSize=14, leading=20),
        "normal": ParagraphStyle("MergeNormal", fontName=CJK_FONT_NAME, fontSize=11, leading=16),
        "muted": ParagraphStyle(
            "MergeMuted",
            fontName=CJK_FONT_NAME,
            fontSize=10,
            leading=14,
            textColor=colors.Color(0.45, 0.45, 0.45),
        ),
    }


def _build_page(flowables: list) -> bytes:
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, topMargin=25 * mm, bottomMargin=20 * mm).build(flowables)
    return buf.getvalue()


def _cover_page(title: str, subtitle_lines: List[str], items: List[MergeItem]) -> bytes:
    styles = _styles()
    flowables = [Paragraph(xml_escape(title), styles["title"]), Spacer(1, 4 * mm)]
    for line in subtitle_lines:
        flowables.append(Paragraph(xml_escape(line), styles["muted"]))
    flowables.append(Spacer(1, 8 * mm))
    flowables.append(Paragraph("收錄文件", styles["heading"]))
    flowables.append(Spacer(1, 2 * mm))
    for index, item in enumerate(items, start=1):
        flowables.append(
            Paragraph(f"{index}. {xml_escape(item.label)}（{xml_escape(item.filename)}）", styles["normal"])
        )
    return _build_page(flowables)


def _text_page(heading: str, lines: List[str]) -> bytes:
    styles = _styles()
    flowables = [Paragraph(xml_escape(heading), styles["heading"]), Spacer(1, 3 * mm)]
    for line in lines:
        flowables.append(Paragraph(xml_escape(line), styles["muted"]))
    return _build_page(flowables)


def _placeholder_page(heading: str, reason: str) -> bytes:
    styles = _styles()
    return _build_page(
        [
            Paragraph(xml_escape(heading), styles["heading"]),
            Spacer(1, 4 * mm),
            Paragraph(xml_escape(reason), styles["normal"]),
        ]
    )
