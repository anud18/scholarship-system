"""存摺封面 upload content validation (issue #1514).

`upload_bank_document_to_minio` used to trust the client Content-Type when
PIL could not open the bytes, so password-protected or corrupt PDFs — and
garbage labelled image/jpeg — were stored. The type now comes from the bytes,
and the zh-TW reason must survive the method's generic error wrapper.
"""

import base64
import io
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User, UserRole, UserType
from app.schemas.user_profile import BankDocumentPhotoUpload
from app.services.attachment_validation import MSG_IMAGE_INVALID, MSG_PDF_PASSWORD, AttachmentContentError
from app.services.user_profile_service import UserProfileService


def _pdf(user_password=None):
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    if user_password is not None:
        writer.encrypt(user_password=user_password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _png():
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (10, 200, 10)).save(buf, "PNG")
    return buf.getvalue()


def _upload(content: bytes, filename: str, content_type: str) -> BankDocumentPhotoUpload:
    return BankDocumentPhotoUpload(
        photo_data=base64.b64encode(content).decode("ascii"),
        filename=filename,
        content_type=content_type,
    )


async def _student(db: AsyncSession) -> User:
    user = User(
        nycu_id="stu_bankdoc_upload",
        name="Test Bankdoc Upload",
        email="stu_bankdoc_upload@university.edu",
        user_type=UserType.student,
        role=UserRole.student,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content,filename,client_type,expected_message",
    [
        (_pdf(user_password="secret"), "存摺封面.pdf", "application/pdf", MSG_PDF_PASSWORD),
        (b"\xff\xd8\xff\xe0 not really a jpeg", "存摺封面.jpg", "image/jpeg", MSG_IMAGE_INVALID),
    ],
)
async def test_unreadable_bank_document_rejected_with_zh_message(
    db: AsyncSession, content, filename, client_type, expected_message
):
    user = await _student(db)
    service = UserProfileService(db)

    with patch("app.services.user_profile_service.minio_service") as mock_minio:
        with pytest.raises(AttachmentContentError) as exc_info:
            await service.upload_bank_document_to_minio(user.id, _upload(content, filename, client_type))

    # The zh-TW reason reaches the endpoint (ValueError → 400 detail) instead
    # of the generic "Failed to upload bank document".
    assert str(exc_info.value) == expected_message
    mock_minio.client.put_object.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content,filename,client_type,stored_type",
    [
        (_pdf(), "存摺封面.pdf", "image/jpeg", "application/pdf"),
        (_png(), "存摺封面.png", "application/octet-stream", "image/png"),
    ],
)
async def test_valid_bank_document_stored_with_detected_type(
    db: AsyncSession, content, filename, client_type, stored_type
):
    user = await _student(db)
    service = UserProfileService(db)

    with patch("app.services.user_profile_service.minio_service") as mock_minio:
        mock_minio.client.put_object = MagicMock(return_value=None)
        mock_minio.default_bucket = "test-bucket"
        url = await service.upload_bank_document_to_minio(user.id, _upload(content, filename, client_type))

    assert url
    assert mock_minio.client.put_object.call_args.kwargs["content_type"] == stored_type
