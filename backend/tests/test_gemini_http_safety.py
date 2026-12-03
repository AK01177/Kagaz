"""Provider retries and error messages must not expose request data."""
from unittest.mock import Mock

import httpx
import pytest

from services import gemini_http


class ProviderError(Exception):
    pass


def test_network_errors_are_retried_then_reported_without_private_details(monkeypatch):
    post = Mock(side_effect=httpx.ConnectError("private document text"))
    sleep = Mock()
    monkeypatch.setattr(gemini_http.httpx, "post", post)
    monkeypatch.setattr(gemini_http, "_sleep", sleep)

    with pytest.raises(ProviderError) as error:
        gemini_http.post_json("https://example.invalid", {"content": "private"}, {}, attempts=2, error_cls=ProviderError)

    assert str(error.value) == "The request failed"
    assert post.call_count == 2
    sleep.assert_called_once_with(2.0)


@pytest.mark.parametrize("header, expected", [("invalid", 4.0), ("1000", 30.0), ("-2", 0.0)])
def test_retry_after_is_validated_and_bounded(header, expected):
    assert gemini_http.backoff_seconds(2, header) == expected
