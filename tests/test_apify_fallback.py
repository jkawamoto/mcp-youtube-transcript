#  test_apify_fallback.py
#
#  This software is released under the MIT License.
#
#  http://opensource.org/licenses/mit-license.php
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests
from mcp.server.mcpserver.exceptions import ToolError
from pytest_mock import MockerFixture
from youtube_transcript_api import NoTranscriptFound, RequestBlocked
from yt_dlp.utils import DownloadError

from mcp_youtube_transcript import AppContext, _get_transcript_snippets, apify_fallback, server

OK_ITEM = {
    "status": "ok",
    "videoId": "dQw4w9WgXcQ",
    "title": "Rick Astley - Never Gonna Give You Up (Official Video)",
    "segments": [
        {"start": 18.0, "end": 22.5, "text": "We're no strangers to love"},
        {"start": 22.5, "end": 26.96, "text": "You know the rules and so do I"},
    ],
}


def _ctx(
    token: str | None,
    *,
    info_error: Exception | None = None,
    list_error: Exception | None = None,
    find_error: Exception | None = None,
) -> AppContext:
    dlp = MagicMock()
    if info_error:
        dlp.extract_info.side_effect = info_error
    else:
        dlp.extract_info.return_value = {
            "title": "Direct title",
            "description": "",
            "uploader": "",
            "upload_date": 20091025,
            "timestamp": 0,
            "duration": 213,
        }
    ytt_api = MagicMock()
    if list_error:
        ytt_api.list.side_effect = list_error
    if find_error:
        ytt_api.list.return_value.find_transcript.side_effect = find_error
    return AppContext(ytt_api=ytt_api, dlp=dlp, apify_api_token=token)


def _response(items: Any, status: int = 200) -> MagicMock:
    res = MagicMock()
    res.json.return_value = items
    res.raise_for_status.side_effect = requests.HTTPError(f"HTTP {status}") if status >= 400 else None
    return res


@pytest.fixture(autouse=True)
def clear_caches() -> None:
    _get_transcript_snippets.cache_clear()


def test_without_token_nothing_changes(mocker: MockerFixture) -> None:
    post = mocker.patch("mcp_youtube_transcript.apify_fallback.requests.post")
    ctx = _ctx(None, info_error=DownloadError("Sign in to confirm you're not a bot"))

    with pytest.raises(ToolError, match="not a bot"):
        _get_transcript_snippets(ctx, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "en")
    post.assert_not_called()


def test_refused_by_yt_dlp_falls_back(mocker: MockerFixture) -> None:
    post = mocker.patch("mcp_youtube_transcript.apify_fallback.requests.post", return_value=_response([OK_ITEM]))
    ctx = _ctx("apify-token", info_error=DownloadError("Sign in to confirm you're not a bot"))

    title, snippets = _get_transcript_snippets(ctx, "https://youtu.be/dQw4w9WgXcQ", "ja")

    assert title == OK_ITEM["title"]
    assert [(s.text, s.start, s.duration) for s in snippets] == [
        ("We're no strangers to love", 18.0, 4.5),
        ("You know the rules and so do I", 22.5, 4.46),
    ]
    post.assert_called_once()
    assert post.call_args.kwargs["headers"] == {"Authorization": "Bearer apify-token"}
    assert post.call_args.kwargs["json"]["videos"] == ["dQw4w9WgXcQ"]
    assert post.call_args.kwargs["json"]["language"] == "ja, en"
    assert post.call_args.kwargs["json"]["fallbackToDefault"] is False


def test_refused_transcript_request_falls_back(mocker: MockerFixture) -> None:
    mocker.patch("mcp_youtube_transcript.apify_fallback.requests.post", return_value=_response([OK_ITEM]))
    ctx = _ctx("apify-token", list_error=RequestBlocked("dQw4w9WgXcQ"))

    title, snippets = _get_transcript_snippets(ctx, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "en")

    assert title == OK_ITEM["title"]
    assert len(snippets) == 2


def test_missing_language_does_not_fall_back(mocker: MockerFixture) -> None:
    post = mocker.patch("mcp_youtube_transcript.apify_fallback.requests.post")
    ctx = _ctx("apify-token", find_error=NoTranscriptFound("dQw4w9WgXcQ", ["fr", "en"], MagicMock()))

    with pytest.raises(ToolError):
        _get_transcript_snippets(ctx, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "fr")
    post.assert_not_called()


def test_fallback_finds_no_captions(mocker: MockerFixture) -> None:
    item = {"status": "no_transcript", "videoId": "aaaaaaaaaaa", "error": "no captions"}
    mocker.patch("mcp_youtube_transcript.apify_fallback.requests.post", return_value=_response([item]))
    ctx = _ctx("apify-token", info_error=DownloadError("Sign in to confirm you're not a bot"))

    with pytest.raises(ToolError, match="has no captions"):
        _get_transcript_snippets(ctx, "https://www.youtube.com/watch?v=aaaaaaaaaaa", "en")


def test_fallback_reports_the_default_language(mocker: MockerFixture) -> None:
    item = {"status": "no_transcript", "videoId": "dQw4w9WgXcQ", "availableDefaultLanguage": "de"}
    mocker.patch("mcp_youtube_transcript.apify_fallback.requests.post", return_value=_response([item]))
    ctx = _ctx("apify-token", info_error=DownloadError("Sign in to confirm you're not a bot"))

    with pytest.raises(ToolError, match="default transcript is in de"):
        _get_transcript_snippets(ctx, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "ja")


@pytest.mark.parametrize(
    "response",
    [_response({"error": {"message": "invalid token"}}, 401), _response([]), _response([{"status": "error"}])],
)
def test_original_error_when_fallback_fails(mocker: MockerFixture, response: MagicMock) -> None:
    mocker.patch("mcp_youtube_transcript.apify_fallback.requests.post", return_value=response)
    ctx = _ctx("apify-token", info_error=DownloadError("Sign in to confirm you're not a bot"))

    with pytest.raises(ToolError, match="not a bot"):
        _get_transcript_snippets(ctx, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "en")


def test_fallback_timeout_raises_original_error(mocker: MockerFixture) -> None:
    mocker.patch("mcp_youtube_transcript.apify_fallback.requests.post", side_effect=requests.Timeout("timed out"))
    ctx = _ctx("apify-token", info_error=DownloadError("Sign in to confirm you're not a bot"))

    with pytest.raises(ToolError, match="not a bot"):
        _get_transcript_snippets(ctx, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "en")


@pytest.mark.anyio
async def test_empty_apify_api_token_is_off() -> None:
    mcp = server(apify_api_token="")

    app_ctx: AppContext
    async with mcp.settings.lifespan(mcp) as app_ctx:  # type: ignore
        assert app_ctx.apify_api_token is None


@pytest.mark.anyio
async def test_new_server_with_apify_api_token() -> None:
    mcp = server(apify_api_token="apify-token")

    app_ctx: AppContext
    async with mcp.settings.lifespan(mcp) as app_ctx:  # type: ignore
        assert app_ctx.apify_api_token == "apify-token"
        assert not app_ctx.ytt_api._fetcher._proxy_config


def test_actor_id() -> None:
    assert apify_fallback.APIFY_RUN_URL == (
        "https://api.apify.com/v2/acts/stonebridgeapi~youtube-transcript-api/run-sync-get-dataset-items"
    )
