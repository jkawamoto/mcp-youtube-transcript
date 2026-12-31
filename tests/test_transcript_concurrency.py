#  test_transcript_concurrency.py
#
#  Copyright (c) 2026 Junpei Kawamoto
#
#  This software is released under the MIT License.
#
#  http://opensource.org/licenses/mit-license.php
from threading import Barrier, BrokenBarrierError, Event
from typing import cast

import anyio
import pytest
from mcp import Client
from pytest_mock import MockerFixture
from requests import Session
from youtube_transcript_api import TranscriptList, YouTubeTranscriptApi

from mcp_youtube_transcript import server


@pytest.mark.anyio
async def test_transcript_tools_do_not_use_same_session_concurrently(mocker: MockerFixture) -> None:
    rendezvous = Barrier(2, timeout=2)
    concurrent_sessions: list[Session] = []
    transcripts = mocker.Mock(spec=TranscriptList)
    transcripts.find_transcript.return_value.fetch.return_value.snippets = []

    def list_transcripts(api: YouTubeTranscriptApi, _video_id: str) -> TranscriptList:
        try:
            # A serialized second call cannot enter until the first call returns.
            rendezvous.wait()
        except BrokenBarrierError:
            pass
        else:
            concurrent_sessions.append(api._fetcher._http_client)
        return cast(TranscriptList, transcripts)

    mocker.patch.object(YouTubeTranscriptApi, "list", autospec=True, side_effect=list_transcripts)
    mocker.patch("mcp_youtube_transcript._get_video_info", return_value=mocker.Mock(title="title"))

    async def call_tool(client: Client, tool: str, video_id: str) -> None:
        result = await client.call_tool(tool, {"url": f"https://www.youtube.com/watch?v={video_id}"})
        assert not result.is_error, result.content

    async with Client(server()) as client, anyio.create_task_group() as tasks:
        tasks.start_soon(call_tool, client, "get_transcript", "first")
        tasks.start_soon(call_tool, client, "get_timed_transcript", "second")

    assert len(set(concurrent_sessions)) == len(concurrent_sessions), "Concurrent transcript requests shared a Session"


@pytest.mark.anyio
async def test_concurrent_transcripts_share_cache_without_blocking_server(mocker: MockerFixture) -> None:
    started, release = Event(), Event()
    transcripts = mocker.Mock(spec=TranscriptList)
    transcripts.find_transcript.return_value.fetch.return_value.snippets = []

    def list_transcripts(_video_id: str) -> TranscriptList:
        started.set()
        assert release.wait(5), "Timed out waiting for the server to respond"
        return cast(TranscriptList, transcripts)

    fetch = mocker.patch.object(YouTubeTranscriptApi, "list", side_effect=list_transcripts)
    mocker.patch("mcp_youtube_transcript._get_video_info", return_value=mocker.Mock(title="title"))
    results = []

    async def call_tool(client: Client, tool: str) -> None:
        results.append(await client.call_tool(tool, {"url": "https://www.youtube.com/watch?v=same"}))

    async with Client(server()) as client, anyio.create_task_group() as tasks:
        tasks.start_soon(call_tool, client, "get_transcript")
        tasks.start_soon(call_tool, client, "get_timed_transcript")
        try:
            with anyio.fail_after(3):
                while not started.is_set():
                    await anyio.sleep(0.01)
                await client.list_tools()
        finally:
            release.set()

    assert len(results) == 2
    assert all(not result.is_error for result in results)
    fetch.assert_called_once_with("same")
    transcripts.find_transcript.return_value.fetch.assert_called_once()
