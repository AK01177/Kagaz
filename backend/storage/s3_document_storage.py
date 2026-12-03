import os

from storage.document_storage import DocumentStorage
from storage.s3_policy_storage import S3PolicyStorage

DOCUMENT_PREFIX = "documents/"


class S3DocumentStorage(S3PolicyStorage):
    """S3-backed storage for user-uploaded documents (objects live under documents/)."""

    prefix = DOCUMENT_PREFIX

    def open_stream(self, document_id: str):
        """Return (extension, streaming body) so large files are not buffered in memory."""
        key = self._find_key(document_id)
        if key is None:
            return None
        body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
        return os.path.splitext(key)[1], body


def get_document_storage() -> "S3DocumentStorage | DocumentStorage":
    """S3 when S3_DOCUMENT_BUCKET is set; otherwise the local DOCUMENT_STORAGE_DIR folder.

    In production (ENVIRONMENT=production) a missing bucket is a configuration error,
    because local disk is ephemeral and would silently lose uploaded documents.
    """
    bucket = os.environ.get("S3_DOCUMENT_BUCKET", "").strip()
    if bucket:
        return S3DocumentStorage(bucket)
    if os.environ.get("ENVIRONMENT", "development").strip().lower() == "production":
        raise RuntimeError(
            "S3_DOCUMENT_BUCKET must be set when ENVIRONMENT=production; "
            "refusing to fall back to local disk storage."
        )
    return DocumentStorage()
