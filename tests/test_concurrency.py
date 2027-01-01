#  test_concurrency.py
#
#  Copyright (c) 2026 Junpei Kawamoto
#
#  This software is released under the MIT License.
#
#  http://opensource.org/licenses/mit-license.php
import threading

import anyio
import pytest
from mcp import Client

import mcp_youtube_transcript
from mcp_youtube_transcript import server


@pytest.mark.anyio
@pytest.mark.parametrize("tool", ["get_transcript", "get_timed_transcript"])
async def test_server_answers_while_fetching_transcript(monkeypatch: pytest.MonkeyPatch, tool: str) -> None:
    started, release = threading.Event(), threading.Event()
    released = []

    def slow_fetch(*_args: object) -> tuple[str, list[object]]:
        started.set()
        # Times out if the server can't answer list_tools until this returns.
        released.append(release.wait(2))
        return "title", []

    monkeypatch.setattr(mcp_youtube_transcript, "_get_transcript_snippets", slow_fetch)

    async with Client(server()) as client, anyio.create_task_group() as tg:
        tg.start_soon(client.call_tool, tool, {"url": "https://www.youtube.com/watch?v=x"})
        while not started.is_set():
            await anyio.sleep(0.01)
        await client.list_tools()
        release.set()

    assert released == [True]
