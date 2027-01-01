#  __init__.py
#
#  Copyright (c) 2025-2026 Junpei Kawamoto
#
#  This software is released under the MIT License.
#
#  http://opensource.org/licenses/mit-license.php
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from functools import lru_cache, partial
from itertools import islice
from typing import Any, Final
from urllib.parse import parse_qs, urlparse

import humanize
import requests
from mcp import ServerSession
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import AwareDatetime, BaseModel, Field
from youtube_transcript_api import (
    FetchedTranscriptSnippet,
    NoTranscriptFound,
    TranscriptList,
    YouTubeTranscriptApi,
    YouTubeTranscriptApiException,
)
from youtube_transcript_api.proxies import GenericProxyConfig, ProxyConfig, WebshareProxyConfig
from yt_dlp import YoutubeDL
from yt_dlp.extractor.youtube import YoutubeIE
from yt_dlp.utils import DownloadError

from mcp_youtube_transcript import apify_fallback

SCRAPINGANT_PROXY_URL = (
    "https://scrapingant&browser=false&forward_headers=true&proxy_type=residential:{api_token}@proxy.scrapingant.com"
)


@dataclass(frozen=True)
class AppContext:
    ytt_api: YouTubeTranscriptApi
    dlp: YoutubeDL
    apify_api_token: str | None = None


@asynccontextmanager
async def _app_lifespan(
    _server: MCPServer,
    webshare_proxy_username: str | None = None,
    webshare_proxy_password: str | None = None,
    scrapingant_api_token: str | None = None,
    http_proxy: str | None = None,
    https_proxy: str | None = None,
    apify_api_token: str | None = None,
) -> AsyncIterator[AppContext]:
    proxy_config: ProxyConfig | None = None
    ytdlp_params: dict[str, Any] = {
        "skip_download": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "extractor_args": {
            "youtube": {
                "player_client": ["visionos"],
                "skip": ["hls", "dash", "translated_subs"],
            },
        },
    }
    if webshare_proxy_username and webshare_proxy_password:
        proxy_config = WebshareProxyConfig(webshare_proxy_username, webshare_proxy_password)
    elif scrapingant_api_token:
        proxy_config = GenericProxyConfig(https_url=SCRAPINGANT_PROXY_URL.format(api_token=scrapingant_api_token))
        ytdlp_params["nocheckcertificate"] = True
    elif http_proxy or https_proxy:
        proxy_config = GenericProxyConfig(http_proxy, https_proxy)
    ytdlp_params.update(_proxy_config_to_ytdlp_params(proxy_config))

    with requests.Session() as http_client, YoutubeDL(params=ytdlp_params, auto_init=False) as dlp:
        if scrapingant_api_token:
            http_client.verify = False

        ytt_api = YouTubeTranscriptApi(http_client=http_client, proxy_config=proxy_config)
        dlp.add_info_extractor(YoutubeIE())
        yield AppContext(ytt_api=ytt_api, dlp=dlp, apify_api_token=apify_api_token or None)


class Transcript(BaseModel):
    """Transcript of a YouTube video."""

    title: str = Field(description="Title of the video")
    transcript: str = Field(description="Transcript of the video")
    next_cursor: int | None = Field(description="Cursor to retrieve the next page of the transcript", default=None)


class TranscriptSnippet(BaseModel):
    """Transcript snippet of a YouTube video."""

    text: str = Field(description="Text of the transcript snippet")
    start: float = Field(description="The timestamp at which this transcript snippet appears on screen in seconds.")
    duration: float = Field(description="The duration of how long the snippet in seconds.")

    def __len__(self) -> int:
        return len(self.model_dump_json())

    @classmethod
    def from_fetched_transcript_snippet(
        cls: type[TranscriptSnippet], snippet: FetchedTranscriptSnippet
    ) -> TranscriptSnippet:
        return cls(text=snippet.text, start=snippet.start, duration=snippet.duration)


class TimedTranscript(BaseModel):
    """Transcript of a YouTube video with timestamps."""

    title: str = Field(description="Title of the video")
    snippets: list[TranscriptSnippet] = Field(description="Transcript snippets of the video")
    next_cursor: int | None = Field(description="Cursor to retrieve the next page of the transcript", default=None)


class VideoInfo(BaseModel):
    """Video information."""

    title: str = Field(description="Title of the video")
    description: str = Field(description="Description of the video")
    uploader: str = Field(description="Uploader of the video")
    upload_date: AwareDatetime | None = Field(description="Upload date of the video")
    duration: str = Field(description="Duration of the video")


def _parse_time_info(date: int | str | None, timestamp: int, duration: int | None) -> tuple[datetime | None, str]:
    upload_date = None
    if date:
        parsed_date = datetime.strptime(str(date), "%Y%m%d").date()
        try:
            parsed_time = datetime.strptime(str(timestamp), "%H%M%S%f").time()
        except ValueError:
            # yt-dlp returns 0 when the upload time is unavailable.
            parsed_time = time(0, 0)
        upload_date = datetime.combine(parsed_date, parsed_time, UTC)
    duration_str = humanize.naturaldelta(timedelta(seconds=duration)) if duration is not None else ""
    return upload_date, duration_str


def _proxy_config_to_ytdlp_params(proxy_config: ProxyConfig | None) -> dict[str, str]:
    """
    Convert ProxyConfig to yt-dlp params format.

    Args:
        proxy_config: ProxyConfig object from youtube_transcript_api.proxies

    Returns:
        Dictionary with 'proxy' key if proxy is configured, empty dict otherwise.
    """
    if proxy_config is None:
        return {}

    # Get the requests-format proxy dict (format: {'http': '...', 'https': '...'})
    proxy_dict = proxy_config.to_requests_dict()

    # yt-dlp accepts a single 'proxy' parameter
    # Prefer HTTPS over HTTP since YouTube uses HTTPS
    if proxy_dict.get("https"):
        return {"proxy": proxy_dict["https"]}
    elif proxy_dict.get("http"):
        return {"proxy": proxy_dict["http"]}

    return {}


def _parse_video_id(url: str) -> str:
    parsed_url = urlparse(url)
    if parsed_url.hostname == "youtu.be":
        return parsed_url.path.lstrip("/")
    elif parsed_url.path.startswith(("/shorts/", "/embed/", "/live/")):
        return parsed_url.path.split("/")[2]
    else:
        q = parse_qs(parsed_url.query).get("v")
        if q is None:
            raise ValueError(f"couldn't find a video ID from the provided URL: {url}.")
        return q[0]


@lru_cache
def _get_transcript_list(ctx: AppContext, video_id: str) -> TranscriptList:
    return ctx.ytt_api.list(video_id)


@lru_cache
def _get_transcript_snippets(ctx: AppContext, video_url: str, lang: str) -> tuple[str, list[FetchedTranscriptSnippet]]:
    if lang == "en":
        languages = ["en"]
    else:
        languages = [lang, "en"]

    try:
        info = _get_video_info(ctx, video_url)
        try:
            transcripts = _get_transcript_list(ctx, _parse_video_id(video_url)).find_transcript(languages).fetch()
        except YouTubeTranscriptApiException as exc:
            raise ToolError(str(exc)) from exc
    except ToolError as exc:
        # YouTube answered and the language isn't there: a hosted fetch won't change that.
        if ctx.apify_api_token is None or isinstance(exc.__cause__, NoTranscriptFound):
            raise
        try:
            video_id = _parse_video_id(video_url)
        except ValueError:
            raise exc from None
        return _get_transcript_snippets_via_apify(ctx.apify_api_token, video_id, languages, exc)
    return info.title, transcripts.snippets


def _get_transcript_snippets_via_apify(
    api_token: str, video_id: str, languages: list[str], original: ToolError
) -> tuple[str, list[FetchedTranscriptSnippet]]:
    """Retries a refused fetch once through the Apify Actor. Raises the original error if that fails too."""
    try:
        return apify_fallback.fetch_transcript(api_token, video_id, languages)
    except apify_fallback.NoTranscriptError as exc:
        raise ToolError(str(exc)) from exc
    except (requests.RequestException, ValueError) as exc:
        raise original from exc


@lru_cache
def _get_video_info(ctx: AppContext, video_url: str) -> VideoInfo:
    try:
        res = ctx.dlp.extract_info(video_url, download=False)
    except DownloadError as exc:
        raise ToolError(str(exc)) from exc
    upload_date, duration = _parse_time_info(
        res.get("upload_date"), int(res.get("timestamp") or 0), res.get("duration")
    )
    return VideoInfo(
        title=res.get("title") or "",
        description=res.get("description") or "",
        uploader=res.get("uploader") or "",
        upload_date=upload_date,
        duration=duration,
    )


def server(
    response_limit: int | None = None,
    webshare_proxy_username: str | None = None,
    webshare_proxy_password: str | None = None,
    scrapingant_api_token: str | None = None,
    http_proxy: str | None = None,
    https_proxy: str | None = None,
    apify_api_token: str | None = None,
) -> MCPServer:
    """Initializes the MCP server."""
    mcp = MCPServer(
        "YouTube Transcript",
        lifespan=partial(
            _app_lifespan,
            webshare_proxy_username=webshare_proxy_username,
            webshare_proxy_password=webshare_proxy_password,
            scrapingant_api_token=scrapingant_api_token,
            http_proxy=http_proxy,
            https_proxy=https_proxy,
            apify_api_token=apify_api_token,
        ),
    )

    @mcp.tool()
    async def get_transcript(
        ctx: Context[ServerSession, AppContext],
        url: str = Field(description="The URL of the YouTube video"),
        lang: str = Field(description="The preferred language for the transcript", default="en"),
        next_cursor: int | None = Field(description="Cursor to retrieve the next page of the transcript", default=None),
    ) -> Transcript:
        """Retrieves the transcript of a YouTube video."""

        title, snippets = _get_transcript_snippets(ctx.request_context.lifespan_context, url, lang)
        transcripts = (item.text for item in snippets)

        if response_limit is None or response_limit <= 0:
            return Transcript(title=title, transcript="\n".join(transcripts))

        res = ""
        cursor = None
        for i, line in islice(enumerate(transcripts), int(next_cursor or 0), None):
            # A page takes at least one line, or the cursor would never move past a long one.
            if res and len(res) + len(line) + 1 > response_limit:
                cursor = i
                break
            res += f"{line}\n"

        return Transcript(title=title, transcript=res[:-1], next_cursor=cursor)

    @mcp.tool()
    async def get_timed_transcript(
        ctx: Context[ServerSession, AppContext],
        url: str = Field(description="The URL of the YouTube video"),
        lang: str = Field(description="The preferred language for the transcript", default="en"),
        next_cursor: int | None = Field(description="Cursor to retrieve the next page of the transcript", default=None),
    ) -> TimedTranscript:
        """Retrieves the transcript of a YouTube video with timestamps."""

        title, snippets = _get_transcript_snippets(ctx.request_context.lifespan_context, url, lang)

        if response_limit is None or response_limit <= 0:
            return TimedTranscript(
                title=title, snippets=[TranscriptSnippet.from_fetched_transcript_snippet(s) for s in snippets]
            )

        res: list[TranscriptSnippet] = []
        size = len(title) + 1
        cursor = None
        for i, s in islice(enumerate(snippets), int(next_cursor or 0), None):
            snippet = TranscriptSnippet.from_fetched_transcript_snippet(s)
            if res and size + len(snippet) + 1 > response_limit:
                cursor = i
                break
            res.append(snippet)
            size += len(snippet) + 1

        return TimedTranscript(title=title, snippets=res, next_cursor=cursor)

    @mcp.tool()
    def get_video_info(
        ctx: Context[ServerSession, AppContext],
        url: str = Field(description="The URL of the YouTube video"),
    ) -> VideoInfo:
        """Retrieves the video information."""
        return _get_video_info(ctx.request_context.lifespan_context, url)

    @mcp.tool()
    def get_available_languages(
        ctx: Context[ServerSession, AppContext],
        url: str = Field(description="The URL of the YouTube video"),
    ) -> list[str]:
        """Retrieves the available languages for the video."""
        return [str(t) for t in _get_transcript_list(ctx.request_context.lifespan_context, _parse_video_id(url))]

    return mcp


__all__: Final = ["TimedTranscript", "Transcript", "TranscriptSnippet", "VideoInfo", "server"]
