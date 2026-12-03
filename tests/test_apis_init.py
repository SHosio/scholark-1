import pytest
import httpx
from unittest.mock import AsyncMock, patch
from apis import make_request, make_request_text


@pytest.mark.asyncio
async def test_make_request_success():
    """make_request returns parsed JSON on success."""
    mock_response = AsyncMock()
    mock_response.status_code = 200
    mock_response.raise_for_status = lambda: None
    mock_response.json = lambda: {"data": "test"}

    with patch("apis.httpx.AsyncClient") as mock_client:
        instance = AsyncMock()
        instance.get.return_value = mock_response
        instance.__aenter__ = AsyncMock(return_value=instance)
        instance.__aexit__ = AsyncMock(return_value=False)
        mock_client.return_value = instance

        result = await make_request("https://example.com/api")
        assert result == {"data": "test"}


@pytest.mark.asyncio
async def test_make_request_http_error_raises():
    """make_request raises httpx.HTTPStatusError on HTTP errors."""
    mock_response = AsyncMock()
    mock_response.status_code = 429
    mock_response.headers = {}
    with patch("apis.httpx.AsyncClient") as mock_client, \
         patch("apis.asyncio.sleep", new_callable=AsyncMock):
        instance = AsyncMock()
        instance.get.side_effect = httpx.HTTPStatusError(
            "429", request=AsyncMock(), response=mock_response
        )
        instance.__aenter__ = AsyncMock(return_value=instance)
        instance.__aexit__ = AsyncMock(return_value=False)
        mock_client.return_value = instance

        with pytest.raises(httpx.HTTPStatusError):
            await make_request("https://example.com/api")


@pytest.mark.asyncio
async def test_make_request_connection_error_returns_none():
    """make_request returns None on connection failures."""
    with patch("apis.httpx.AsyncClient") as mock_client:
        instance = AsyncMock()
        instance.get.side_effect = httpx.ConnectError("connection refused")
        instance.__aenter__ = AsyncMock(return_value=instance)
        instance.__aexit__ = AsyncMock(return_value=False)
        mock_client.return_value = instance

        result = await make_request("https://example.com/api")
        assert result is None


@pytest.mark.asyncio
async def test_make_request_text_success():
    """make_request_text returns raw text on success."""
    mock_response = AsyncMock()
    mock_response.status_code = 200
    mock_response.raise_for_status = lambda: None
    mock_response.text = "@article{Smith2021, title={Test}}"

    with patch("apis.httpx.AsyncClient") as mock_client:
        instance = AsyncMock()
        instance.get.return_value = mock_response
        instance.__aenter__ = AsyncMock(return_value=instance)
        instance.__aexit__ = AsyncMock(return_value=False)
        mock_client.return_value = instance

        result = await make_request_text("https://doi.org/10.1234/test")
        assert "@article" in result


@pytest.mark.asyncio
async def test_make_request_text_failure_returns_none():
    """make_request_text returns None on connection error."""
    with patch("apis.httpx.AsyncClient") as mock_client:
        instance = AsyncMock()
        instance.get.side_effect = httpx.ConnectError("fail")
        instance.__aenter__ = AsyncMock(return_value=instance)
        instance.__aexit__ = AsyncMock(return_value=False)
        mock_client.return_value = instance

        result = await make_request_text("https://doi.org/10.1234/bad")
        assert result is None


@pytest.mark.asyncio
async def test_make_request_text_http_error_raises():
    """make_request_text raises httpx.HTTPStatusError on HTTP errors."""
    mock_response = AsyncMock()
    mock_response.status_code = 429
    mock_response.headers = {}
    with patch("apis.httpx.AsyncClient") as mock_client, \
         patch("apis.asyncio.sleep", new_callable=AsyncMock):
        instance = AsyncMock()
        instance.get.side_effect = httpx.HTTPStatusError(
            "429", request=AsyncMock(), response=mock_response
        )
        instance.__aenter__ = AsyncMock(return_value=instance)
        instance.__aexit__ = AsyncMock(return_value=False)
        mock_client.return_value = instance

        with pytest.raises(httpx.HTTPStatusError):
            await make_request_text("https://doi.org/10.1234/test")


# --- contact_email fallback chain ---

def test_contact_email_specific_var_wins(monkeypatch):
    from apis import contact_email
    monkeypatch.setenv("CROSSREF_MAILTO", "specific@example.com")
    monkeypatch.setenv("SCHOLARK_CONTACT_EMAIL", "shared@example.com")
    assert contact_email("CROSSREF_MAILTO") == "specific@example.com"


def test_contact_email_falls_back_to_shared(monkeypatch):
    from apis import contact_email
    monkeypatch.delenv("CROSSREF_MAILTO", raising=False)
    monkeypatch.setenv("SCHOLARK_CONTACT_EMAIL", "shared@example.com")
    assert contact_email("CROSSREF_MAILTO") == "shared@example.com"


def test_contact_email_empty_when_unset(monkeypatch):
    from apis import contact_email
    monkeypatch.delenv("CROSSREF_MAILTO", raising=False)
    monkeypatch.delenv("SCHOLARK_CONTACT_EMAIL", raising=False)
    assert contact_email("CROSSREF_MAILTO") == ""


# --- retries on HTTP 429 ---

def _status_response(status, headers=None, body=None):
    """A fake response whose raise_for_status behaves like httpx's."""
    response = AsyncMock()
    response.status_code = status
    response.headers = headers or {}
    response.json = lambda: body
    response.text = "" if body is None else str(body)

    def _raise():
        if status >= 400:
            raise httpx.HTTPStatusError(
                str(status), request=AsyncMock(), response=response
            )

    response.raise_for_status = _raise
    return response


def _client_returning(mock_client, responses):
    instance = AsyncMock()
    instance.get.side_effect = responses
    instance.__aenter__ = AsyncMock(return_value=instance)
    instance.__aexit__ = AsyncMock(return_value=False)
    mock_client.return_value = instance
    return instance


@pytest.mark.asyncio
async def test_make_request_retries_429_then_succeeds():
    with patch("apis.httpx.AsyncClient") as mock_client, \
         patch("apis.asyncio.sleep", new_callable=AsyncMock) as sleep:
        _client_returning(mock_client, [
            _status_response(429), _status_response(200, body={"ok": True}),
        ])
        result = await make_request("https://example.com/api")
        assert result == {"ok": True}
        sleep.assert_awaited_once_with(1.0)


@pytest.mark.asyncio
async def test_make_request_gives_up_after_two_retries():
    with patch("apis.httpx.AsyncClient") as mock_client, \
         patch("apis.asyncio.sleep", new_callable=AsyncMock) as sleep:
        instance = _client_returning(mock_client, [_status_response(429)] * 3)
        with pytest.raises(httpx.HTTPStatusError):
            await make_request("https://example.com/api")
        assert [c.args for c in sleep.await_args_list] == [(1.0,), (2.0,)]
        assert instance.get.await_count == 3


@pytest.mark.asyncio
async def test_make_request_honours_short_retry_after():
    with patch("apis.httpx.AsyncClient") as mock_client, \
         patch("apis.asyncio.sleep", new_callable=AsyncMock) as sleep:
        _client_returning(mock_client, [
            _status_response(429, headers={"Retry-After": "3"}),
            _status_response(200, body={"ok": True}),
        ])
        await make_request("https://example.com/api")
        sleep.assert_awaited_once_with(3.0)


@pytest.mark.asyncio
async def test_make_request_ignores_long_retry_after():
    with patch("apis.httpx.AsyncClient") as mock_client, \
         patch("apis.asyncio.sleep", new_callable=AsyncMock) as sleep:
        _client_returning(mock_client, [
            _status_response(429, headers={"Retry-After": "120"}),
            _status_response(200, body={"ok": True}),
        ])
        await make_request("https://example.com/api")
        sleep.assert_awaited_once_with(1.0)


@pytest.mark.asyncio
async def test_make_request_does_not_retry_500():
    with patch("apis.httpx.AsyncClient") as mock_client, \
         patch("apis.asyncio.sleep", new_callable=AsyncMock) as sleep:
        instance = _client_returning(mock_client, [_status_response(500)])
        with pytest.raises(httpx.HTTPStatusError):
            await make_request("https://example.com/api")
        sleep.assert_not_awaited()
        assert instance.get.await_count == 1


@pytest.mark.asyncio
async def test_make_request_text_retries_429_then_succeeds():
    with patch("apis.httpx.AsyncClient") as mock_client, \
         patch("apis.asyncio.sleep", new_callable=AsyncMock) as sleep:
        _client_returning(mock_client, [
            _status_response(429), _status_response(200, body="@article{x}"),
        ])
        result = await make_request_text("https://doi.org/10.1234/test")
        assert result == "@article{x}"
        sleep.assert_awaited_once_with(1.0)
