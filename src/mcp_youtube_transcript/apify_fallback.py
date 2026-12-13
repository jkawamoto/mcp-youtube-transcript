#  apify_fallback.py
#
#  This software is released under the MIT License.
#
#  http://opensource.org/licenses/mit-license.php
"""Optional fallback that fetches a transcript through a hosted Apify Actor when YouTube refuses the request."""

from __future__ import annotations

from typing import Any, Final

import requests
from youtube_transcript_api import FetchedTranscriptSnippet

APIFY_ACTOR_ID: Final = "stonebridgeapi~youtube-transcript-api"
APIFY_RUN_URL: Final = f"https://api.apify.com/v2/acts/{APIFY_ACTOR_ID}/run-sync-get-dataset-items"


class NoTranscriptError(Exception):
    """The Actor reached the video, but it has no transcript in the requested languages."""


def fetch_transcript(
    api_token: str, video_id: str, languages: list[str], *, timeout: float = 150.0
) -> tuple[str, list[FetchedTranscriptSnippet]]:
    """Fetches the transcript of a video through the Apify Actor, billed to the given token.

    Returns the video title and the transcript snippets. Raises NoTranscriptError when the video has no
    transcript in the requested languages, and requests.RequestException or ValueError when the Actor
    can't be used.
    """
    res = requests.post(
        APIFY_RUN_URL,
        params={"timeout": "120", "clean": "true"},
        headers={"Authorization": f"Bearer {api_token}"},
        json={
            "videos": [video_id],
            "language": ", ".join(languages),
            "fallbackToDefault": False,
            "preferManualCaptions": True,
            "outputFormat": "segments",
            "includeMetadata": True,
            "includeChapters": False,
        },
        timeout=timeout,
    )
    res.raise_for_status()
    items: Any = res.json()
    item = next((i for i in items if isinstance(i, dict)), None) if isinstance(items, list) else None
    if item is None:
        raise ValueError("the Apify Actor returned no result")

    status = item.get("status")
    if status == "ok":
        snippets = [
            FetchedTranscriptSnippet(
                text=str(s.get("text", "")),
                start=float(s["start"]),
                duration=round(float(s["end"]) - float(s["start"]), 3),
            )
            for s in item.get("segments") or []
        ]
        if snippets:
            return str(item.get("title") or ""), snippets
        raise NoTranscriptError(f"No transcript was found for the video {video_id}.")
    if status == "no_transcript":
        if item.get("availableDefaultLanguage"):
            raise NoTranscriptError(
                f"No transcript in {', '.join(languages)} for the video {video_id}. "
                f"Its default transcript is in {item['availableDefaultLanguage']}."
            )
        raise NoTranscriptError(f"The video {video_id} has no captions, or it is private or unavailable.")
    raise ValueError(str(item.get("error") or f"the Apify Actor returned status {status!r}"))
