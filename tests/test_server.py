#  test_server.py
#
#  Copyright (c) 2025-2026 Junpei Kawamoto
#
#  This software is released under the MIT License.
#
#  http://opensource.org/licenses/mit-license.php
from typing import Any, TypeGuard

import pytest
from mcp import Client
from mcp.types import TextContent
from pytest_mock import MockerFixture
from youtube_transcript_api import FetchedTranscriptSnippet
from youtube_transcript_api.proxies import GenericProxyConfig, WebshareProxyConfig

from mcp_youtube_transcript import (
    SCRAPINGANT_PROXY_URL,
    AppContext,
    TimedTranscript,
    Transcript,
    TranscriptSnippet,
    VideoInfo,
    _parse_video_id,
    server,
)


def is_webshare_proxy_config(obj: Any) -> TypeGuard[WebshareProxyConfig]:
    return isinstance(obj, WebshareProxyConfig)


def is_generic_proxy_config(obj: Any) -> TypeGuard[GenericProxyConfig]:
    return isinstance(obj, GenericProxyConfig)


@pytest.mark.anyio
async def test_new_server() -> None:
    mcp = server()

    app_ctx: AppContext
    async with mcp.settings.lifespan(mcp) as app_ctx:  # type: ignore
        assert app_ctx.ytt_api._fetcher._http_client.verify
        assert not app_ctx.ytt_api._fetcher._http_client.proxies
        assert not app_ctx.ytt_api._fetcher._proxy_config
        assert not app_ctx.dlp.params.get("proxy")
        assert not app_ctx.dlp.params.get("nocheckcertificate")


@pytest.mark.anyio
async def test_new_server_with_webshare_proxy() -> None:
    webshare_proxy_username = "test_user"
    webshare_proxy_password = "test_pass"
    proxy_config = WebshareProxyConfig(webshare_proxy_username, webshare_proxy_password)

    mcp = server(
        webshare_proxy_username=webshare_proxy_username,
        webshare_proxy_password=webshare_proxy_password,
    )

    app_ctx: AppContext
    async with mcp.settings.lifespan(mcp) as app_ctx:  # type: ignore
        assert is_webshare_proxy_config(app_ctx.ytt_api._fetcher._proxy_config)
        assert app_ctx.ytt_api._fetcher._http_client.verify
        assert app_ctx.ytt_api._fetcher._proxy_config.proxy_username == webshare_proxy_username
        assert app_ctx.ytt_api._fetcher._proxy_config.proxy_password == webshare_proxy_password
        assert app_ctx.dlp.params.get("proxy") == proxy_config.to_requests_dict()["https"]
        assert not app_ctx.dlp.params.get("nocheckcertificate")


@pytest.mark.anyio
async def test_new_server_with_only_webshare_proxy_user() -> None:
    webshare_proxy_username = "test_user"

    mcp = server(
        webshare_proxy_username=webshare_proxy_username,
    )

    app_ctx: AppContext
    async with mcp.settings.lifespan(mcp) as app_ctx:  # type: ignore
        assert app_ctx.ytt_api._fetcher._http_client.verify
        assert not app_ctx.ytt_api._fetcher._http_client.proxies
        assert not app_ctx.ytt_api._fetcher._proxy_config
        assert not app_ctx.dlp.params.get("proxy")
        assert not app_ctx.dlp.params.get("nocheckcertificate")


@pytest.mark.anyio
async def test_new_server_with_only_webshare_proxy_password() -> None:
    webshare_proxy_password = "test_pass"

    mcp = server(
        webshare_proxy_password=webshare_proxy_password,
    )

    app_ctx: AppContext
    async with mcp.settings.lifespan(mcp) as app_ctx:  # type: ignore
        assert app_ctx.ytt_api._fetcher._http_client.verify
        assert not app_ctx.ytt_api._fetcher._http_client.proxies
        assert not app_ctx.ytt_api._fetcher._proxy_config
        assert not app_ctx.dlp.params.get("proxy")
        assert not app_ctx.dlp.params.get("nocheckcertificate")


@pytest.mark.anyio
async def test_new_server_with_scrapingant_api_token() -> None:
    scrapingant_api_token = "abcdefg"
    proxy_url = SCRAPINGANT_PROXY_URL.format(api_token=scrapingant_api_token)

    mcp = server(
        scrapingant_api_token=scrapingant_api_token,
    )

    app_ctx: AppContext
    async with mcp.settings.lifespan(mcp) as app_ctx:  # type: ignore
        assert is_generic_proxy_config(app_ctx.ytt_api._fetcher._proxy_config)
        assert not app_ctx.ytt_api._fetcher._http_client.verify
        assert app_ctx.ytt_api._fetcher._proxy_config.https_url == proxy_url
        assert app_ctx.ytt_api._fetcher._proxy_config.http_url is None
        assert app_ctx.dlp.params.get("proxy") == proxy_url
        assert app_ctx.dlp.params.get("nocheckcertificate")


@pytest.mark.anyio
async def test_new_server_with_generic_proxy() -> None:
    http_proxy = "http://localhost:8080"
    https_proxy = "https://localhost:8080"
    proxy_config = GenericProxyConfig(http_proxy, https_proxy)

    mcp = server(
        http_proxy=http_proxy,
        https_proxy=https_proxy,
    )

    app_ctx: AppContext
    async with mcp.settings.lifespan(mcp) as app_ctx:  # type: ignore
        assert is_generic_proxy_config(app_ctx.ytt_api._fetcher._proxy_config)
        assert app_ctx.ytt_api._fetcher._http_client.verify
        assert app_ctx.ytt_api._fetcher._proxy_config.http_url == http_proxy
        assert app_ctx.ytt_api._fetcher._proxy_config.https_url == https_proxy
        assert app_ctx.dlp.params.get("proxy") == proxy_config.to_requests_dict()["https"]
        assert not app_ctx.dlp.params.get("nocheckcertificate")


@pytest.mark.anyio
async def test_new_server_with_http_proxy() -> None:
    http_proxy = "http://localhost:8080"
    proxy_config = GenericProxyConfig(http_proxy)

    mcp = server(
        http_proxy=http_proxy,
    )

    app_ctx: AppContext
    async with mcp.settings.lifespan(mcp) as app_ctx:  # type: ignore
        assert is_generic_proxy_config(app_ctx.ytt_api._fetcher._proxy_config)
        assert app_ctx.ytt_api._fetcher._http_client.verify
        assert app_ctx.ytt_api._fetcher._proxy_config.http_url == http_proxy
        assert app_ctx.ytt_api._fetcher._proxy_config.https_url is None
        assert app_ctx.dlp.params.get("proxy") == proxy_config.to_requests_dict()["http"]
        assert not app_ctx.dlp.params.get("nocheckcertificate")


@pytest.mark.anyio
async def test_new_server_with_https_proxy() -> None:
    https_proxy = "https://localhost:8080"
    proxy_config = GenericProxyConfig(https_url=https_proxy)

    mcp = server(
        https_proxy=https_proxy,
    )

    app_ctx: AppContext
    async with mcp.settings.lifespan(mcp) as app_ctx:  # type: ignore
        assert is_generic_proxy_config(app_ctx.ytt_api._fetcher._proxy_config)
        assert app_ctx.ytt_api._fetcher._http_client.verify
        assert app_ctx.ytt_api._fetcher._proxy_config.http_url is None
        assert app_ctx.ytt_api._fetcher._proxy_config.https_url == https_proxy
        assert app_ctx.dlp.params.get("proxy") == proxy_config.to_requests_dict()["https"]
        assert not app_ctx.dlp.params.get("nocheckcertificate")


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://www.youtube.com/watch?v=tACfRW2f8ao", "tACfRW2f8ao"),
        ("https://youtu.be/tACfRW2f8ao", "tACfRW2f8ao"),
        ("https://www.youtube.com/shorts/tACfRW2f8ao", "tACfRW2f8ao"),
        ("https://www.youtube.com/embed/tACfRW2f8ao", "tACfRW2f8ao"),
        ("https://www.youtube.com/live/tACfRW2f8ao", "tACfRW2f8ao"),
    ],
)
def test_parse_video_id(url: str, expected: str) -> None:
    assert _parse_video_id(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch",
        "https://www.youtube.com/live",
    ],
)
def test_parse_video_id_invalid(url: str) -> None:
    with pytest.raises(ValueError):
        _parse_video_id(url)


async def _read_pages(tool: str, model: type[Transcript | TimedTranscript], response_limit: int) -> list[Any]:
    pages: list[Any] = []
    cursor = None
    async with Client(server(response_limit=response_limit)) as client:
        # Bounded so that a cursor which stops advancing fails instead of hanging.
        for _ in range(20):
            res = await client.call_tool(tool, {"url": "https://youtu.be/video", "next_cursor": cursor})
            assert isinstance(res.content[0], TextContent)
            pages.append(model.model_validate_json(res.content[0].text))
            cursor = pages[-1].next_cursor
            if cursor is None:
                return pages
    raise AssertionError("pagination did not finish")


@pytest.mark.parametrize(
    "metadata", [{}, dict.fromkeys(("title", "description", "uploader", "upload_date", "timestamp", "duration"))]
)
@pytest.mark.anyio
async def test_tools_with_missing_video_metadata(mocker: MockerFixture, metadata: dict[str, Any]) -> None:
    mocker.patch("mcp_youtube_transcript.YoutubeDL.extract_info", return_value=metadata)
    transcripts = mocker.patch("mcp_youtube_transcript._get_transcript_list")
    transcripts.return_value.find_transcript.return_value.fetch.return_value.snippets = [
        FetchedTranscriptSnippet(text="hello", start=0.0, duration=1.0)
    ]

    async with Client(server()) as client:
        arguments = {"url": "https://youtu.be/video"}
        result = await client.call_tool("get_video_info", arguments)
        assert isinstance(result.content[0], TextContent)
        info = VideoInfo.model_validate_json(result.content[0].text)
        assert info.model_dump() == {
            "title": "",
            "description": "",
            "uploader": "",
            "upload_date": None,
            "duration": "",
        }

        for tool, model in (("get_transcript", Transcript), ("get_timed_transcript", TimedTranscript)):
            result = await client.call_tool(tool, arguments)
            assert isinstance(result.content[0], TextContent)
            transcript = model.model_validate_json(result.content[0].text)
            assert transcript.title == ""
            if isinstance(transcript, Transcript):
                assert transcript.transcript == "hello"
            else:
                assert transcript.snippets[0].text == "hello"


@pytest.mark.anyio
async def test_get_timed_transcript_pages_stay_within_response_limit(mocker: MockerFixture) -> None:
    snippets = [FetchedTranscriptSnippet(text=f"line {i}", start=float(i), duration=1.0) for i in range(10)]
    mocker.patch("mcp_youtube_transcript._get_transcript_snippets", return_value=("title", snippets))
    expect = [TranscriptSnippet.from_fetched_transcript_snippet(s) for s in snippets]
    # Room for the title and three snippets.
    response_limit = len("title") + 1 + sum(len(s) + 1 for s in expect[:3])

    pages = await _read_pages("get_timed_transcript", TimedTranscript, response_limit)

    assert [len(p.snippets) for p in pages] == [3, 3, 3, 1]
    assert [s for p in pages for s in p.snippets] == expect


@pytest.mark.parametrize(("tool", "model"), [("get_transcript", Transcript), ("get_timed_transcript", TimedTranscript)])
@pytest.mark.anyio
async def test_pagination_passes_entry_longer_than_response_limit(
    mocker: MockerFixture, tool: str, model: type[Transcript | TimedTranscript]
) -> None:
    texts = ["a", "b" * 500, "c"]
    snippets = [FetchedTranscriptSnippet(text=t, start=0.0, duration=1.0) for t in texts]
    mocker.patch("mcp_youtube_transcript._get_transcript_snippets", return_value=("title", snippets))

    pages = await _read_pages(tool, model, 100)

    if model is Transcript:
        assert [p.transcript for p in pages] == texts
    else:
        assert [[s.text for s in p.snippets] for p in pages] == [[t] for t in texts]
