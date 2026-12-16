"""HTTP-level checks for upload content validation (issue #1514).

The service tests pin the validator; these pin what the student actually
sees: a 400 whose body carries the zh-TW reason, and nothing stored.
"""

import io
from typing import AsyncGenerator
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from httpx import AsyncClient
from pypdf import PdfWriter

from app.core.security import get_current_user
from app.main import app
from app.models.application import Application
from app.models.user import User
from app.services.attachment_validation import MSG_NOT_PDF, MSG_PDF_PASSWORD
from app.services.minio_service import minio_service


def _password_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt(user_password="secret")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest_asyncio.fixture
async def student_client(client: AsyncClient, test_user: User) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_current_user():
        return test_user

    app.dependency_overrides[get_current_user] = override_get_current_user
    yield client


@pytest.fixture
def fake_minio_client():
    fake = MagicMock()
    with patch.object(minio_service, "_client", fake):
        yield fake


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "filename,content,expected_message",
    [
        ("投退保紀錄.pdf", _password_pdf(), MSG_PDF_PASSWORD),
        ("博班獎學金證明文件.pdf", b"PK\x03\x04 a docx saved as pdf", MSG_NOT_PDF),
    ],
)
async def test_application_file_upload_rejects_unreadable_content(
    student_client: AsyncClient,
    test_application: Application,
    fake_minio_client,
    filename,
    content,
    expected_message,
):
    response = await student_client.post(
        f"/api/v1/applications/{test_application.id}/files/upload",
        params={"file_type": "transcript"},
        files={"file": (filename, io.BytesIO(content), "application/pdf")},
    )

    assert response.status_code == 400, response.text
    assert expected_message in response.text
    fake_minio_client.put_object.assert_not_called()


@pytest.mark.asyncio
async def test_bank_document_file_upload_rejects_password_pdf(student_client: AsyncClient, fake_minio_client):
    response = await student_client.post(
        "/api/v1/user-profiles/me/bank-document/file",
        files={"file": ("存摺封面.pdf", io.BytesIO(_password_pdf()), "application/pdf")},
    )

    assert response.status_code == 400, response.text
    assert MSG_PDF_PASSWORD in response.text
    fake_minio_client.put_object.assert_not_called()
