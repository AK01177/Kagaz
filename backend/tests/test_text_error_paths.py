"""Check malformed policy files and OCR resource limits."""
from pathlib import Path

import pytest

from services import ocr, policy_text


def test_policy_validation_rejects_unsupported_text_encoding(tmp_path):
    path = tmp_path / "policy.txt"
    path.write_bytes(b"\x81")  # Invalid in both UTF-8 and Windows-1252.

    with pytest.raises(policy_text.PolicyFileError, match="unsupported encoding"):
        policy_text.validate_policy_file(path, ".txt")


def test_policy_extraction_hides_underlying_read_error(tmp_path):
    missing = tmp_path / "missing.txt"

    with pytest.raises(policy_text.PolicyTextError, match="Policy text extraction failed"):
        policy_text.extract_policy_pages(missing)


def test_policy_validation_reports_corrupt_pdf_without_leaking_library_error(tmp_path):
    path = tmp_path / "policy.pdf"
    path.write_bytes(b"%PDF-not a valid document")

    with pytest.raises(policy_text.PolicyFileError, match="unreadable or corrupt"):
        policy_text.validate_policy_file(path, ".pdf")


def test_ocr_uses_explicit_positive_thread_limit(monkeypatch):
    monkeypatch.setenv("OCR_THREADS", "7")

    assert ocr._onnx_thread_count() == 7


@pytest.mark.parametrize("quota, expected", [("150000 100000", 2), ("max 100000", 4), ("bad data", 4)])
def test_ocr_thread_limit_respects_container_quota(monkeypatch, quota, expected):
    monkeypatch.delenv("OCR_THREADS", raising=False)
    monkeypatch.setattr(ocr.os, "sched_getaffinity", lambda _: set(range(8)), raising=False)
    monkeypatch.setattr(Path, "read_text", lambda self: quota)

    assert ocr._onnx_thread_count() == expected
