import io
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from minio.commonconfig import CopySource
from minio.error import S3Error
from pypdf import PdfWriter

from app.services.minio_service import MinIOService

BASE_CONFIG = dict(
    max_file_size=1024,
    allowed_file_types_list=["pdf", "jpg"],
    minio_endpoint="",
    minio_access_key="",
    minio_secret_key="",
    minio_secure=False,
    minio_bucket="test-bucket",
    roster_minio_bucket="test-roster-bucket",
    testing=True,
)


def _make_settings(**overrides):
    data = BASE_CONFIG.copy()
    data.update(overrides)
    return SimpleNamespace(**data)


def _tiny_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


# Upload content is validated (issue #1514), so .pdf uploads need real PDF bytes.
PDF = _tiny_pdf()


def _build_upload_file(filename: str, content: bytes, content_type: str = "application/pdf"):
    class FakeUploadFile:
        def __init__(self):
            self.filename = filename
            self._content = content
            self.content_type = content_type

        async def read(self):
            return self._content

    return FakeUploadFile()


@pytest.fixture
def minio_service(monkeypatch):
    # Mock the settings first
    monkeypatch.setattr("app.services.minio_service.settings", SimpleNamespace(**BASE_CONFIG))

    # Create service instance
    service = MinIOService()

    # Since client is now a property, we need to mock it differently
    mock_client = MagicMock()
    service._client = mock_client

    return service


@pytest.mark.asyncio
async def test_upload_file_success(minio_service, monkeypatch):
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings())

    upload = _build_upload_file("transcript.pdf", PDF)
    minio_service.client.put_object.return_value = None

    object_name, size = await MinIOService.upload_file(minio_service, upload, application_id=1, file_type="doc")

    assert object_name.startswith("applications/1/documents/")
    assert object_name.endswith(".pdf")
    assert size == len(PDF)
    minio_service.client.put_object.assert_called_once()


@pytest.mark.asyncio
async def test_upload_file_rejects_large_file(minio_service, monkeypatch):
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings(max_file_size=5))

    upload = _build_upload_file("large.pdf", b"too-large-bytes")

    with pytest.raises(HTTPException) as exc:
        await MinIOService.upload_file(minio_service, upload, application_id=1, file_type="doc")

    assert exc.value.status_code == 413  # too large -> Request Entity Too Large
    minio_service.client.put_object.assert_not_called()


@pytest.mark.asyncio
async def test_upload_file_invalid_extension(minio_service, monkeypatch):
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings(allowed_file_types_list=["pdf"]))

    upload = _build_upload_file("image.bmp", b"data")

    with pytest.raises(HTTPException) as exc:
        await MinIOService.upload_file(minio_service, upload, application_id=1, file_type="doc")

    assert exc.value.status_code == 415  # unsupported media type
    minio_service.client.put_object.assert_not_called()


@pytest.mark.asyncio
async def test_upload_file_double_extension_bypass_blocked(minio_service, monkeypatch):
    """A double-extension payload (report.pdf.exe) must be rejected by the
    final-extension check, not silently accepted as a PDF."""
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings(allowed_file_types_list=["pdf"]))

    upload = _build_upload_file("report.pdf.exe", b"data")

    with pytest.raises(HTTPException) as exc:
        await MinIOService.upload_file(minio_service, upload, application_id=1, file_type="doc")

    assert exc.value.status_code == 415
    minio_service.client.put_object.assert_not_called()


@pytest.mark.asyncio
async def test_upload_file_chinese_filename_keeps_extension(minio_service, monkeypatch):
    """A fully non-ASCII filename (勞保加保證明.pdf) must pass extension
    validation and keep .pdf on the stored object name — sanitizing before
    the extension check used to strip it to "pdf" and 415 the upload."""
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings())

    upload = _build_upload_file("勞保加保證明.pdf", PDF)
    minio_service.client.put_object.return_value = None

    object_name, size = await MinIOService.upload_file(minio_service, upload, application_id=1, file_type="doc")

    assert object_name.startswith("applications/1/documents/")
    assert object_name.endswith("unnamed_file.pdf")
    assert size == len(PDF)
    minio_service.client.put_object.assert_called_once()


@pytest.mark.asyncio
async def test_upload_file_trailing_space_in_filename_accepted(minio_service, monkeypatch):
    """Trailing whitespace/dots after the extension ("report.pdf ") must not
    fail extension validation — the pre-fix code tolerated them via
    sanitize-first, so the fix must not regress that."""
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings())

    upload = _build_upload_file("report.pdf ", PDF)
    minio_service.client.put_object.return_value = None

    object_name, _ = await MinIOService.upload_file(minio_service, upload, application_id=1, file_type="doc")

    assert object_name.endswith("report.pdf")


@pytest.mark.asyncio
async def test_upload_file_object_names_unique_within_same_second(minio_service, monkeypatch):
    """Two non-ASCII filenames both sanitize to "unnamed_file"; uploads in the
    same second must still get distinct object names (no silent overwrite)."""
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings())
    minio_service.client.put_object.return_value = None

    name1, _ = await MinIOService.upload_file(
        minio_service, _build_upload_file("勞保加保證明.pdf", PDF), application_id=1, file_type="doc"
    )
    name2, _ = await MinIOService.upload_file(
        minio_service, _build_upload_file("存摺封面.pdf", PDF), application_id=1, file_type="doc"
    )

    assert name1 != name2


@pytest.mark.asyncio
async def test_upload_file_no_extension_rejected(minio_service, monkeypatch):
    """A filename without any extension must still be rejected."""
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings())

    upload = _build_upload_file("README", b"data")

    with pytest.raises(HTTPException) as exc:
        await MinIOService.upload_file(minio_service, upload, application_id=1, file_type="doc")

    assert exc.value.status_code == 415
    minio_service.client.put_object.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "filename,content,expected_detail",
    [
        ("proof.pdf", b"not a pdf at all", "內容不是 PDF"),
        ("scan.jpg", b"\xff\xd8\xff\xe0 truncated", "圖片檔案損毀"),
    ],
)
async def test_upload_file_rejects_unreadable_content(minio_service, monkeypatch, filename, content, expected_detail):
    """Issue #1514: content that doesn't match its extension is a 400 with a
    zh-TW message, and nothing is written to MinIO."""
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings())

    with pytest.raises(HTTPException) as exc:
        await MinIOService.upload_file(
            minio_service, _build_upload_file(filename, content), application_id=1, file_type="doc"
        )

    assert exc.value.status_code == 400
    assert expected_detail in exc.value.detail
    minio_service.client.put_object.assert_not_called()


@pytest.mark.asyncio
async def test_upload_file_password_pdf_rejected(minio_service, monkeypatch):
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings())
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt(user_password="secret")
    buf = io.BytesIO()
    writer.write(buf)

    with pytest.raises(HTTPException) as exc:
        await MinIOService.upload_file(
            minio_service, _build_upload_file("投退保紀錄.pdf", buf.getvalue()), application_id=1, file_type="doc"
        )

    assert exc.value.status_code == 400
    assert exc.value.detail == "PDF 有設定開啟密碼，請移除密碼後再上傳"
    minio_service.client.put_object.assert_not_called()


@pytest.mark.asyncio
async def test_upload_file_s3_error(minio_service, monkeypatch):
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings())

    upload = _build_upload_file("doc.pdf", PDF)
    minio_service.client.put_object.side_effect = S3Error(
        "code", "msg", "resource", "request_id", "host_id", "response"
    )

    with pytest.raises(HTTPException) as exc:
        await MinIOService.upload_file(minio_service, upload, application_id=2, file_type="doc")

    assert exc.value.status_code == 500


def test_get_file_stream_success(minio_service):
    response = minio_service.get_file_stream("path/to/file")
    minio_service.client.get_object.assert_called_once_with("test-bucket", "path/to/file")
    assert response == minio_service.client.get_object.return_value


def test_get_file_stream_not_found(minio_service):
    minio_service.client.get_object.side_effect = S3Error(
        "code", "msg", "resource", "request_id", "host_id", "response"
    )

    with pytest.raises(HTTPException) as exc:
        minio_service.get_file_stream("missing")

    assert exc.value.status_code == 404


def test_delete_file_success(minio_service):
    assert minio_service.delete_file("file") is True
    minio_service.client.remove_object.assert_called_once_with("test-bucket", "file")


def test_delete_file_failure(minio_service):
    minio_service.client.remove_object.side_effect = S3Error(
        "code", "msg", "resource", "request_id", "host_id", "response"
    )

    assert minio_service.delete_file("file") is False


def test_clone_file_to_application_success(minio_service, monkeypatch):
    monkeypatch.setattr(
        "app.services.minio_service.uuid", SimpleNamespace(uuid4=lambda: SimpleNamespace(hex="abcd1234"))
    )

    new_name = minio_service.clone_file_to_application("user-profiles/1/file.pdf", application_id="APP-1")

    # Must use the minio 7.x API: copy_object(..., source=CopySource(bucket, object)).
    # A Mock client swallows wrong kwargs, so assert the real signature here — this is
    # exactly the regression that produced 19-byte placeholder bank documents in prod.
    minio_service.client.copy_object.assert_called_once()
    _, kwargs = minio_service.client.copy_object.call_args
    source = kwargs["source"]
    assert isinstance(source, CopySource)
    assert source.bucket_name == minio_service.default_bucket
    assert source.object_name == "user-profiles/1/file.pdf"
    # No placeholder must ever be written on the success path.
    minio_service.client.put_object.assert_not_called()
    assert new_name.startswith("applications/APP-1/documents/")
    assert new_name.endswith(".pdf")


def test_clone_file_to_application_raises_on_copy_failure(minio_service, monkeypatch):
    """A failed copy must raise (HTTP 500), never fabricate a placeholder file."""
    monkeypatch.setattr("app.services.minio_service.uuid", SimpleNamespace(uuid4=lambda: SimpleNamespace(hex="xyz987")))

    minio_service.client.copy_object.side_effect = Exception("not found")

    with pytest.raises(HTTPException) as exc:
        minio_service.clone_file_to_application("user-profiles/1/missing.jpg", application_id="APP-2")

    assert exc.value.status_code == 500
    # Never write fallback/mock data when the real copy fails.
    minio_service.client.put_object.assert_not_called()


@pytest.mark.asyncio
async def test_upload_file_unexpected_error(minio_service, monkeypatch):
    monkeypatch.setattr("app.services.minio_service.settings", _make_settings())

    upload = _build_upload_file("doc.pdf", PDF)
    minio_service.client.put_object.side_effect = ValueError("boom")

    with pytest.raises(HTTPException) as exc:
        await MinIOService.upload_file(minio_service, upload, application_id=3, file_type="doc")

    assert exc.value.status_code == 500


def test_extract_object_name_from_url_variants(minio_service):
    service = minio_service

    extracted = service.extract_object_name_from_url(
        "/api/v1/user-profiles/files/bank_documents/bankbook.pdf?token=abc"
    )
    assert extracted.endswith("bankbook.pdf")

    assert service.extract_object_name_from_url("/some/other/path.pdf") is None


def test_minio_service_bucket_creation(monkeypatch):
    events = []

    class FakeMinio:
        def __init__(self, *args, **kwargs):
            pass

        def bucket_exists(self, bucket):
            events.append("exists")
            return False

        def make_bucket(self, bucket):
            events.append(f"create:{bucket}")

    monkeypatch.setattr("app.services.minio_service.settings", _make_settings(testing=False))
    monkeypatch.setattr("app.services.minio_service.Minio", FakeMinio)

    service = MinIOService()
    # Trigger client initialization which will call bucket creation
    _ = service.client
    assert service.default_bucket == BASE_CONFIG["minio_bucket"]
    assert service.roster_bucket == BASE_CONFIG["roster_minio_bucket"]
    # Should check existence for both buckets and create them
    expected_events = [
        "exists",
        f"create:{BASE_CONFIG['roster_minio_bucket']}",
        "exists",
        f"create:{BASE_CONFIG['minio_bucket']}",
    ]
    assert events == expected_events


def test_minio_service_bucket_exists(monkeypatch):
    class FakeMinio:
        def __init__(self, *args, **kwargs):
            pass

        def bucket_exists(self, bucket):
            return True

        def make_bucket(self, bucket):
            raise AssertionError("should not create bucket")

    monkeypatch.setattr("app.services.minio_service.settings", _make_settings(testing=False))
    monkeypatch.setattr("app.services.minio_service.Minio", FakeMinio)

    service = MinIOService()
    # Trigger client initialization
    _ = service.client
    assert service.default_bucket == BASE_CONFIG["minio_bucket"]


def test_minio_service_bucket_error(monkeypatch):
    class FakeMinio:
        def __init__(self, *args, **kwargs):
            pass

        def bucket_exists(self, bucket):
            raise S3Error("code", "msg", "resource", "request", "host", "response")

    monkeypatch.setattr("app.services.minio_service.settings", _make_settings(testing=False))
    monkeypatch.setattr("app.services.minio_service.Minio", FakeMinio)

    with pytest.raises(HTTPException) as exc:
        MinIOService()

    assert exc.value.status_code == 500
